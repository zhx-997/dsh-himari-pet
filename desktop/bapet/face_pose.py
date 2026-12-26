"""Local OpenSeeFace 66-point inference and neutral-relative VTuber controls.

The network, point layout and offset decoding are from Emiliana's OpenSeeFace
(BSD-2-Clause, see resources/openseeface/LICENSE). Coordinates here are (x, y).
"""
from __future__ import annotations

import math
from pathlib import Path
import sys
import time

import numpy as np
from PySide6.QtCore import Qt


class Landmarks:
    def __init__(self):
        import onnxruntime as ort
        ort.disable_telemetry_events()
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        model = base / "resources/openseeface/lm_model0_opt.onnx"
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = 2
        opt.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), opt, providers=["CPUExecutionProvider"])
        self.mean = np.array([.485, .456, .406], np.float32) * 255
        self.scale = 1 / (np.array([.229, .224, .225], np.float32) * 255)

    def infer(self, image, box):
        # RGB888 from the *same* frame as the detector, with stride 3 * 224.
        x, y, w, h = box
        x0, y0 = max(0, x - w//10), max(0, y - h//8)
        x1 = min(image.width(), x + w + w//10)
        y1 = min(image.height(), y + h + h//8)
        if min(x1-x0, y1-y0) < 16:
            return None
        rgb = image.copy(x0, y0, x1-x0, y1-y0).scaled(
            224, 224, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pixels = np.frombuffer(rgb.constBits(), dtype=np.uint8).reshape(224, 224, 3)
        x = ((pixels - self.mean) * self.scale).transpose(2, 0, 1)
        heat = self.session.run(None, {"input": np.ascontiguousarray(x[None])})[0]
        score, dy, dx = heat.reshape(3, 66, 784)
        indices = (np.arange(66), score.argmax(axis=1))
        conf = score[indices]
        if not np.isfinite(conf).all() or conf.mean() < .52:
            return None
        offsets = np.stack((dx[indices], dy[indices]), axis=1).clip(.00001, .99999)
        base = np.stack((indices[1] % 28, indices[1] // 28), axis=1)
        pos = (base / 27 + np.log(offsets / (1-offsets)) / 16) * (223/224)
        return measure(pos * [x1-x0, y1-y0] + [x0, y0])


def measure(points):
    """Normalize by interocular distance and remove in-plane tilt first."""
    if not np.isfinite(points).all():
        return None
    a = (points[36] + points[39]) * .5
    b = (points[42] + points[45]) * .5
    d = np.linalg.norm(b - a)
    if d < 8 or b[0] <= a[0]:
        return None
    u = (b-a) / d
    p = (points - (a+b)*.5) @ np.array([[u[0], -u[1]], [u[1], u[0]]]) / d

    def eye(i):
        width = max(.12, p[i+3, 0] - p[i, 0])
        return abs(p[i+4, 1]+p[i+5, 1]-p[i+1, 1]-p[i+2, 1]) / (2*width)

    # In OpenSeeFace, 58 and 62 are the inner lip corners, not 60 and 64.
    gap = abs(p[63:66, 1].mean() - p[59:62, 1].mean())
    # Mirror yaw, roll and eye indices exactly once, as in a mirror preview.
    return np.array([-p[30, 0], p[30, 1], -math.atan2(u[1], u[0]),
                     eye(42), eye(36), gap], float)


REST = np.array([0., 0., 0., 1., 1., 0.])


class Expression:
    """Input and animation clocks are independent. Drop stale frames on loss."""
    def __init__(self):
        self.current = REST.copy()
        self.recenter()

    def recenter(self):
        self.last = -math.inf
        self.neutral = None
        self.target = REST.copy()

    def observe(self, v):
        if self.neutral is None:
            self.neutral = v.copy()
            self.neutral[3:5] = np.clip(v[3:5], .19, .38)
            self.neutral[5] = min(v[5], .045)
        self.last = time.monotonic()
        # Learn open eyes and the minimum lip gap without drifting head angles.
        ref = self.neutral
        ref[3:5] = np.maximum(ref[3:5]*.999, v[3:5]).clip(.16, .41)
        ref[5] = min(ref[5], v[5])
        delta = v - ref
        self.target[:3] = np.clip(delta[:3]*[1.5, 1.65, .72], [-.29, -.17, -.20], [.29, .17, .20])
        self.target[3:5] = np.clip((v[3:5] / ref[3:5] - .45)/.46, 0, 1)
        self.target[5] = np.clip((delta[5] - .022) * 5.6, 0, 1)

    def step(self, dt):
        fresh = time.monotonic() - self.last < .35
        dst = self.target if fresh else REST
        rates = np.array([14., 14., 15., 44., 44., 31.]) if fresh else 12.
        self.current += (dst-self.current) * (1-np.exp(-dt*rates))
        return self.current


def demo_pose(t):
    """Explicit, labelled test cycle. Never connected to the camera."""
    t %= 9
    yaw = .181*(_hold(t,1.,1.91,2.2,3.19) - _hold(t,2.78,3.82,4.14,5.15))
    pitch = .121*_hold(t,5.14,5.81,6.01,6.79)
    blink = max(_hold(t,b-.092,b,b+.035,b+.169) for b in (1.,5.,7.9))
    mouth = sum(a*_hold(t,b-.125,b,b+.044,b+.223)
                for b,a in ((7.08,.68),(7.42,.28),(7.64,.67),(8.11,.32)))
    return np.array([yaw,pitch,0.,1.-blink,1.-blink,mouth])

def _glide(t, begin, end):
    u = max(0., min(1., (t-begin)/(end-begin)))
    return u*u*u*(10.+u*(6.*u-15.))


def _hold(t, begin, peak, release, end):
    return _glide(t,begin,peak) - _glide(t,release,end)


def desk_gesture(t):
    """Local idle choreography. Does not listen to mouse or keyboard input."""
    t %= 14.
    # Glance at the keys, work for a while, then look back at the monitor.
    glance = _hold(t, 1.68, 2.16, 3.31, 3.86) + _hold(t, 8.05, 8.45, 9.13, 9.57)
    scan = _hold(t, .20, .84, 1.53, 2.08) - _hold(t, 5.7, 6.47, 7.2, 7.99)
    blink = max(_hold(t, b-.083, b, b+.040, b+.17) for b in (1.64, 5.45, 9.26, 9.62, 13.08))
    return np.array([.064*scan + .078*glance, .112*glance, -.025*glance,
                     1.-blink, 1.-blink, 0.])


def desk_pressure(t):
    """Independent finger flexion for three keys and the mouse button."""
    t %= 14.
    strokes = ((2.18, 2.94, 3.35, 4.35, 8.56, 9.13, 11.1),
               (2.46, 3.13, 3.78, 8.36, 8.88, 10.87),
               (2.72, 3.99, 9.61, 10.18),
               (.91, 6.77, 7.02, 12.34))
    return tuple(max(_hold(t,b-.106,b,b+.052,b+.203) for b in finger) for finger in strokes)
