"""Offline camera lifecycle and overlay tests. Never open the user's camera."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QObject, Signal, QPointF
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QVideoFrame
from PySide6.QtWidgets import QApplication, QMenu

from bapet.app import Controller
from bapet.config import Settings, PetState
from bapet.live import Follow, LivePet
from bapet.live_camera import CameraTracker, detector_path
from bapet.portrait import PortraitPet, choose_preview, load_portrait
from bapet.renderer import Renderer


class FakeCamera(QObject):
    detected = Signal(float, float)
    status = Signal(str)
    failed = Signal(str)
    running = False

    def start(self):
        self.running = True

    def stop(self):
        self.running = False


def triangle(path):
    # Simple non-character geometry with a pivot to exercise the head joint code.
    vertices = np.array([[-.25, 0, 0], [.25, 0, 0], [0, .8, 0]], dtype='<f4')
    uri = 'data:application/octet-stream;base64,' + base64.b64encode(vertices).decode()
    path.write_text(json.dumps({
        'asset': {'version': '2.0'}, 'buffers': [{'uri': uri, 'byteLength': 36}],
        'bufferViews': [{'buffer': 0, 'byteLength': 36}],
        'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3'}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
        'nodes': [{'name': 'head', 'children': [1]}, {'mesh': 0}],
        'scenes': [{'nodes': [0]}], 'scene': 0,
    }))


class LiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_lost_face_centers(self):
        follow = Follow()
        follow.observe(.4, .4)
        np.testing.assert_allclose(follow.step(.05), 0)
        follow.observe(.9, .8)
        y, p = follow.step(.05)
        self.assertTrue(0 < y < .51 and 0 < p < .29)
        follow.last -= 2
        self.assertTrue(np.all(follow.step(.1) < [y, p]))

    @patch("bapet.live.CameraTracker", FakeCamera)
    def test_portrait_preview_follow_and_restore(self):
        with tempfile.TemporaryDirectory(dir=os.getenv("HIMARI_TEST_SCRATCH")) as folder, \
                patch.object(Settings, "path", return_value=Path(folder)/"settings.json"):
            png = Path(folder) / "临战日鞠与白色花环.png"
            image = QImage(1122, 1402, QImage.Format.Format_ARGB32)
            image.fill(0x7F75B8DA)
            self.assertTrue(image.save(str(png)))
            self.assertEqual(choose_preview(None, Path(folder), ""), png)
            glb = Path(folder) / "desktop.glb"
            triangle(glb)
            c = Controller(self.app, Settings(pets=[PetState(str(glb), size=.75)]), Renderer())
            try:
                c.preview(png)
                self.assertIsInstance(c.pet, PortraitPet)
                self.assertIsNone(c.pet.tracker)
                self.assertFalse(c.pet.camera_enabled)
                self.assertTrue(c.pet._image.hasAlphaChannel())
                self.assertEqual(c.pet._image.pixelColor(10, 10).alpha(), 127)
                self.assertTrue(c.pet._screen_rect().contains(c.pet.geometry()))
                self.assertFalse(c.pet.proactive.delivery.isActive())
                c._set_size(c.pet, 1.)
                c.pet.tick(.03)
                origin = c.pet.geometry()
                c._toggle_camera()
                tracker = c.pet.tracker
                tracker.detected.emit(.50, .50)
                tracker.detected.emit(.72, .66)
                c.pet.tick(.1)
                self.assertGreater(c.pet.x(), origin.x())
                self.assertGreater(c.pet.y(), origin.y())
                self.assertEqual(c.pet.geometry().bottom(), origin.bottom())
                c._toggle_camera()
                self.assertFalse(tracker.running)
                c.set_model(png, live=True)
                self.assertIsNone(c.pet.tracker)
                c._activate_live()
                camera = c.pet.tracker
                c.set_model(glb, live=True)
                self.until(lambda: c.pet.lm is not None)
                self.assertFalse(camera.running)
                self.assertFalse(isinstance(c.pet, PortraitPet))
                c.preview(png)
                self.assertIsNone(c.pet.tracker)
                c.restore(None)
                self.until(lambda: c.pet.lm is not None)
                c.save()
                self.assertEqual(Settings.load().pets[0].model, str(glb))
                self.assertEqual(Settings.load().live_model, str(png))
            finally:
                c.shutdown()

    def test_invalid_portrait(self):
        with self.assertRaises(ValueError):
            load_portrait(Path(__file__))

    @unittest.skipUnless(detector_path().is_file(), "build FaceBox first")
    def test_native_empty_frames(self):
        result = subprocess.run([str(detector_path())], input=bytes(320*240*2),
                                capture_output=True, timeout=10, check=True)
        self.assertEqual(result.stdout.splitlines(), [b'ready', b'0 0 0 0', b'0 0 0 0'])

    @unittest.skipUnless(detector_path().is_file(), "build FaceBox first")
    def test_qt_frame_to_native_worker(self):
        tracker = CameraTracker(None)
        messages = []
        tracker.status.connect(messages.append)
        image = QImage(640, 360, QImage.Format.Format_RGB32)
        image.fill(0)
        try:
            with patch.object(tracker, "_open", lambda: setattr(tracker, "busy", False)):
                tracker.start()
                self.until(lambda: not tracker.busy)
                tracker._frame(QVideoFrame(image))
                self.until(lambda: "等待人脸" in messages)
        finally:
            tracker.stop()
        self.assertFalse(tracker.active)

    @unittest.skipUnless(detector_path().is_file(), "build FaceBox first")
    def test_missing_camera(self):
        tracker = CameraTracker(None)
        errors = []
        tracker.failed.connect(errors.append)
        # Keep this test hardware-free, including Windows' video-only fallback.
        with patch("bapet.live_camera.QMediaDevices") as devices, \
                patch.object(tracker, "_retry", lambda: tracker._fail("未检测到可用摄像头")):
            devices.defaultVideoInput.return_value.isNull.return_value = True
            tracker.start()
            self.until(lambda: bool(errors))
        self.assertFalse(tracker.active)
        self.assertIn("未检测到", errors[0])
        tracker.stop()

    def until(self, condition):
        deadline = time.monotonic() + 8
        while not condition():
            self.app.processEvents()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.005)

    @patch("bapet.live.CameraTracker", FakeCamera)
    def test_switch_and_restore(self):
        with tempfile.TemporaryDirectory(dir=os.getenv("HIMARI_TEST_SCRATCH")) as folder, \
                patch.object(Settings, "path", return_value=Path(folder)/"settings.json"):
            desktop = Path(folder) / "small.glb"
            live = Path(folder) / "large.glb"
            for path in (desktop, live):
                triangle(path)
            settings = Settings(pets=[PetState(str(desktop), size=.75, still=True)], live_model=str(live))
            c = Controller(self.app, settings, Renderer())
            try:
                c.restore(None)
                self.until(lambda: c.pet.lm is not None or c.pet.error)
                self.assertIsNone(c.pet.error)
                c.pet.tick(.03)
                anchor = QPointF(c.pet.anchor)
                menu = QMenu()
                c._fill_menu(menu)
                actions = menu.actions()
                actions[1].trigger()
                self.until(lambda: c.pet.lm is not None or c.pet.error)
                self.assertIsNone(c.pet.error)
                self.assertIsInstance(c.pet, LivePet)
                self.assertFalse(c.pet.proactive.delivery.isActive())
                self.assertEqual(c.pet.state.model, str(live))
                tracker = c.pet.tracker
                self.assertTrue(tracker.running)
                tracker.detected.emit(.5, .5)
                tracker.detected.emit(.7, .55)
                c.pet.tick(.05)
                self.assertTrue(c.pet._buffer[:, :, 3].any())
                self.assertGreater(c.pet.follow.angles[0], 0)
                self.assertEqual(c.pet.geometry().bottomRight(), c.pet._screen_rect().bottomRight())
                c._set_size(c.pet, 2.)
                c.save()
                saved = Settings.load()
                self.assertEqual(saved.pets[0].model, str(desktop))
                self.assertEqual(saved.pets[0].size, .75)
                self.assertEqual(saved.live_size, 2.)
                self.assertEqual(saved.live_model, str(live))
                self.assertEqual((saved.pets[0].x, saved.pets[0].y), anchor.toTuple())
                c._toggle_camera()
                self.assertFalse(tracker.running)
                c.set_model(live, live=True)
                self.until(lambda: c.pet.lm is not None)
                self.assertIsNone(c.pet.tracker)
                c._toggle_camera()
                tracker = c.pet.tracker
                tracker.failed.emit("模拟断开")
                self.assertIsNone(c.pet.tracker)
                self.assertFalse(tracker.running)
                c._toggle_camera()
                tracker = c.pet.tracker
                menu.aboutToShow.emit()
                actions[0].trigger()
                self.assertFalse(tracker.running)
                self.assertFalse(c.live)
                self.until(lambda: c.pet.lm is not None)
                self.assertEqual(c.pet.state.model, str(desktop))
                c.restore(None, live=True)
                self.until(lambda: c.pet.lm is not None)
                tracker = c.pet.tracker
            finally:
                c.shutdown()
            self.assertFalse(tracker.running)
