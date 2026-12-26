"""No live camera is used in these tests. Inputs are coordinates or mock pipes."""
import io
import math
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QApplication

from bapet.app import Controller
from bapet.config import Settings
from bapet.face_pose import Expression, REST, demo_pose, measure, Landmarks
from bapet.himari_rig import LEVEL
from bapet.live_camera import CameraTracker, detector_path
from bapet.renderer import Renderer


def face():
    p = np.zeros((66, 2))
    for i, x in ((36, 70), (42, 150)):
        p[i:i+6] = np.array([[-14,0],[-6,-4],[6,-4],[14,0],[6,4],[-6,4]]) + [x,80]
    p[30] = 110, 119
    p[59:62, 1] = 141
    p[63:66, 1] = 143
    return p


class Controls(unittest.TestCase):
    def test_level_and_demo(self):
        self.assertAlmostEqual(163*math.sin(LEVEL)-28*math.cos(LEVEL), 0.)
        np.testing.assert_allclose(demo_pose(0), REST)
        self.assertGreater(demo_pose(2)[0], .1)
        self.assertLess(demo_pose(4)[0], -.1)
        self.assertLess(demo_pose(1)[3], .1)
        self.assertGreater(demo_pose(7.1)[5], .6)

    def test_scale_and_roll(self):
        p = face()
        ref = measure(p)
        np.testing.assert_allclose(ref, measure(p*1.8+55), atol=1.e-6)
        a = .16
        rotated = measure(p @ np.array([[math.cos(a),math.sin(a)],[-math.sin(a),math.cos(a)]]))
        ref[2] -= a
        np.testing.assert_allclose(rotated, ref, atol=1.e-6)
        self.assertIsNone(measure(p*0))

    def test_mirror_eyes_and_lips(self):
        e = Expression()
        p = face()
        e.observe(measure(p))
        np.testing.assert_allclose(e.step(.1), REST)
        p[30] += (12, 9)
        p[36:42, 1] = 80
        p[63:66, 1] += 16
        e.observe(measure(p))
        yaw, pitch, roll, l, r, jaw = e.step(.1)
        self.assertLess(yaw, -.1)
        self.assertGreater(pitch, .1)
        self.assertAlmostEqual(roll, 0)
        self.assertGreater(l, .95)
        self.assertLess(r, .05)
        self.assertGreater(jaw, .85)
        e.last -= 1.
        np.testing.assert_allclose(e.step(1.), REST, atol=1.e-4)
        e.recenter()
        self.assertIsNone(e.neutral)

    def test_native_status_and_pixel_format(self):
        class Camera:
            def __init__(self, stream):
                self.stdin = io.BytesIO()
                self.stdout = io.BytesIO(stream)
            def wait(self, timeout):
                return 5
        t = CameraTracker(None)
        t.active = True
        frames = t._native_frames(Camera(b"320 240\n" + bytes([7, 30, 250, 255])*320*240))
        img = next(frames)
        self.assertEqual(img.pixelColor(9, 8).getRgb(), (250,30,7,255))
        frames.close()
        errors = []
        t.failed.connect(errors.append)
        self.assertEqual(list(t._native_frames(Camera(b""))), [])
        self.app.processEvents()
        self.assertIn("0x80070005", errors[0])
        self.assertFalse(t.active)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @unittest.skipUnless(os.name == "nt", "Windows live build")
    def test_model_inference(self):
        blank = QImage(320,240,QImage.Format.Format_RGB888)
        blank.fill(0)
        self.assertIsNone(Landmarks().infer(blank, (60,20,150,190)))

    @unittest.skipUnless(os.getenv("HIMARI_PORTRAIT") and detector_path().is_file(),
                         "optional private art for integration testing")
    def test_rig_and_tracker(self):
        with tempfile.TemporaryDirectory(dir=os.getenv("HIMARI_TEST_SCRATCH")) as folder, \
                patch.object(Settings, "path", return_value=Path(folder)/"settings.json"), \
                patch.object(CameraTracker, "_open", lambda t: setattr(t, "busy", False)):
            c = Controller(self.app, Settings(), Renderer())
            try:
                c.preview(Path(os.environ["HIMARI_PORTRAIT"]))
                pet = c.pet
                self.assertIsNotNone(pet.rig)
                self.assertIsNone(pet.tracker)
                origin = pet.geometry()
                rest = pet._image.copy()
                c._demo()
                pet.tick(.1)
                self.assertTrue(pet.demo)
                c._activate_live()
                self.assertFalse(pet.demo)
                tracker = pet.tracker
                self.assertTrue(tracker.expressions)
                deadline = time.monotonic()+10
                while tracker.busy:
                    self.app.processEvents()
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.005)
                input_path = os.getenv("HIMARI_TRACKER_FIXTURE")
                if input_path:
                    # Public detector fixture only. No physical device is opened.
                    import base64
                    q = QImage.fromData(base64.b64decode(Path(input_path).read_bytes()))
                    image = q.copy(150,0,614,460).scaled(320,240)
                    tracker._frame(QVideoFrame(image))
                    while pet.expression.neutral is None:
                        self.app.processEvents()
                        self.assertLess(time.monotonic(), deadline, pet.camera_status)
                        time.sleep(.005)
                    self.assertIn("面捕中", pet.camera_status)
                    c._calibrate()
                tracker.pose.emit(measure(face()))
                tracker.detected.emit(.5, .5)
                p = face()
                p[30, 0] += 18
                p[63:66, 1] += 18
                tracker.pose.emit(measure(p))
                tracker.detected.emit(.65,.5)
                pet.tick(.1)
                self.assertNotEqual(rest, pet._image)
                self.assertGreater(pet.expression.current[5], .85)
                self.assertEqual(origin, pet.geometry())
                c._calibrate()
                self.assertIsNone(pet.expression.neutral)
                c._demo()
                self.assertFalse(tracker.active)
                self.assertIsNone(pet.tracker)
            finally:
                c.shutdown()
