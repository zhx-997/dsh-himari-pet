"""Video-only face tracking. No network, microphone or frame files."""
from __future__ import annotations

import logging
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink

from .face_pose import Landmarks

log = logging.getLogger(__name__)


def detector_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "FaceBox.exe"
    return Path(__file__).resolve().parents[1] / "build/face/FaceBox.exe"


def _pipe(*args):
    return subprocess.Popen(
        [str(detector_path()), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _close_pipe(worker):
    if worker is not None:
        try:
            worker.wait(timeout=.22)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=1)


def _crop(image):
    if image.width() != 320 or image.height() != 240:
        image = image.scaled(320, 240, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                             Qt.TransformationMode.SmoothTransformation)
        image = image.copy((image.width()-320)//2, (image.height()-240)//2, 320, 240)
    return image.convertToFormat(QImage.Format.Format_RGB888)


class CameraTracker(QObject):
    _reply = Signal(bytes, object)
    detected = Signal(float, float)
    pose = Signal(object)
    status = Signal(str)
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.camera = None
        self.native = None
        self.session = QMediaCaptureSession(self)
        self.sink = QVideoSink(self)
        self.sink.videoFrameChanged.connect(self._frame)
        self._reply.connect(self._read, Qt.ConnectionType.QueuedConnection)
        self.worker = None
        self.frames = queue.Queue()
        self.thread = None
        self.watch = QTimer(self, singleShot=True)
        self.watch.timeout.connect(lambda: self._fail("摄像头或人脸检测无响应"))
        self.active = False
        self.busy = True
        self.last_frame = 0.0
        self.last_detection = -1.0
        self._status = ""
        self.expressions = False
        self.model_error = False

    def start(self):
        self.active = True
        self._notify("正在启动本机人脸检测")
        if not detector_path().is_file():
            self._fail("缺少 FaceBox.exe，请重新构建直播组件")
            return
        self.watch.start(10000)
        try:
            self.worker = _pipe()
        except OSError:
            self._fail("人脸检测程序无法运行")
            return
        self.thread = threading.Thread(target=self._exchange, args=(self.worker,), daemon=True)
        self.thread.start()

    def _native_frames(self, proc):
        # A separate capture process can be stopped even if a driver hangs.
        with proc.stdin, proc.stdout:
            header = proc.stdout.readline(48)
            if not header:
                code = proc.wait(timeout=1)
                self._reply.emit(b"denied" if code == 5 else b"unavailable", None)
                return
            w, h = map(int, header.split())
            if w*h > 1024*1024 or w < 320 or h < 240:
                raise ValueError("unexpected video dimensions")
            while self.active:
                before = time.monotonic()
                proc.stdin.write(b"1")
                proc.stdin.flush()
                data = proc.stdout.read(w*h*4)
                if len(data) != w*h*4:
                    raise EOFError
                yield _crop(QImage(data, w, h, w*4, QImage.Format.Format_RGB32))
                time.sleep(max(0, before + .05 - time.monotonic()))

    def _exchange(self, worker):
        # The box, landmarks and controls always refer to exactly the same frame.
        net = None
        try:
            with worker.stdin, worker.stdout:
                if worker.stdout.readline(128).strip() != b"ready":
                    raise EOFError
                self._reply.emit(b"ready", None)
                def incoming():
                    while self.active:
                        item = self.frames.get()
                        if item is None:
                            return
                        if item is self.native:
                            yield from self._native_frames(item)
                            return
                        yield item
                        del item

                images = incoming()
                if self.expressions:
                    try:
                        net = Landmarks()
                    except Exception:
                        log.exception("Landmark model unavailable")
                        self.model_error = True
                for rgb in images:
                    if not self.active:
                        return
                    gray = rgb.convertToFormat(QImage.Format.Format_Grayscale8)
                    worker.stdin.write(gray.constBits())
                    worker.stdin.flush()
                    reply = worker.stdout.readline(128).strip()
                    if not reply:
                        raise EOFError
                    pose = None
                    if net is not None and reply != b"0 0 0 0":
                        try:
                            pose = net.infer(rgb, tuple(map(int, reply.split())))
                        except Exception:
                            log.exception("Landmark inference failed")
                            net = None
                            self.model_error = True
                    del rgb, gray
                    if self.active:
                        self._reply.emit(reply, pose)
                return
        except (OSError, ValueError, EOFError, subprocess.TimeoutExpired):
            pass
        if self.active:
            self._reply.emit(b"", None)

    def _open(self):
        device = QMediaDevices.defaultVideoInput()
        if device.isNull():
            self._notify("正在检查 Windows 视频设备")
            QTimer.singleShot(400, self, self._retry)
            return
        self.camera = QCamera(device, self)
        self.camera.errorOccurred.connect(lambda *_: self._fail("摄像头不可用，请检查权限或占用"))
        self.session.setVideoSink(self.sink)
        self.session.setCamera(self.camera)
        self._notify("正在打开摄像头")
        self.busy = False
        self.camera.start()

    def _retry(self):
        if not self.active:
            return
        if not QMediaDevices.defaultVideoInput().isNull():
            self._open()
            return
        try:
            self.native = _pipe("--video")
            self.frames.put(self.native)
        except OSError:
            self._fail("未检测到可用摄像头")

    def _frame(self, frame):
        now = time.monotonic()
        if not self.active or self.busy or now - self.last_frame < .05 or not frame.isValid():
            return
        image = frame.toImage()
        if image.isNull():
            return
        self.busy = True
        self.last_frame = now
        self.frames.put(_crop(image))

    def _read(self, line, pose=None):
        if not self.active:
            return
        if line == b"ready":
            self._open()
            return
        if line == b"denied":
            self._fail("Windows 拒绝摄像头访问 (0x80070005)")
            return
        if line == b"unavailable":
            self._fail("未检测到可用摄像头，请检查连接和占用")
            return
        try:
            x, y, w, h = map(int, line.split())
        except ValueError:
            self._fail("摄像头或人脸检测程序已停止")
            return
        self.busy = False
        self.watch.start(5000)
        if w and h:
            self.last_detection = time.monotonic()
            self.detected.emit(1 - (x + w / 2) / 320, (y + h / 2) / 240)
            if pose is not None:
                self.pose.emit(pose)
                self._notify("面捕中 · 头部 / 眨眼 / 嘴形")
            elif self.model_error:
                self._notify("表情模型加载失败 · 仅位置跟随")
            else:
                self._notify("仅位置跟随" if self.expressions else "跟随中")
        elif time.monotonic() - self.last_detection > .35:
            self._notify("等待人脸")

    def _notify(self, message):
        if self._status != message:
            self._status = message
            self.status.emit(message)

    def _fail(self, message):
        if self.active:
            log.warning("Camera: %s", message)
            self.stop()
            self.failed.emit(message)

    def stop(self):
        self.active = False
        self.watch.stop()
        if self.camera is not None:
            self.camera.stop()
            self.session.setCamera(None)
            self.session.setVideoSink(None)
            self.camera.deleteLater()
            self.camera = None
        worker, self.worker = self.worker, None
        if worker is not None:
            self.frames.put(None)
            _close_pipe(self.native)
            _close_pipe(worker)
            self.thread.join(timeout=.5)
            self.native = None
