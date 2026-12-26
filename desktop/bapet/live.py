"""Fixed desktop overlay for user-supplied GLB avatars."""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRect, Qt

from .live_camera import CameraTracker
from .pet import Pet, MASK_INTERVAL
from .renderer import rot_x, rot_y


class Follow:
    def __init__(self):
        self.neutral = None
        self.last = -math.inf
        self.position = (0., 0.)
        self.angles = np.zeros(2)

    def observe(self, x, y):
        if self.neutral is None:
            self.neutral = (x, y)
        self.position = (x, y)
        self.last = time.monotonic()

    def step(self, dt):
        target = np.zeros(2)
        if self.neutral is not None and time.monotonic() - self.last < .45:
            offset = np.subtract(self.position, self.neutral)
            offset = np.sign(offset) * np.maximum(0., np.abs(offset) - .018)
            target = np.clip(offset * [2., 1.35], [-.50, -.28], [.50, .28])
        self.angles += (target - self.angles) * (1 - math.exp(-dt * 10))
        return self.angles


def head_nodes(model):
    # Only drive a named head joint, never guess based on the mesh index.
    for i, node in enumerate(model.nodes):
        name = node.name.lower().split(":")[-1].replace(" ", "").replace("_", "")
        if name not in ("head", "bip001head", "bip01head", "jbipchead", "頭", "mixamorighead"):
            continue
        group = [i]
        seen = {i}
        for joint in group:
            for child in model.nodes[joint].children:
                if child not in seen:
                    seen.add(child)
                    group.append(child)
        return group
    return []


class LivePet(Pet):
    def __init__(self, controller, state):
        self.tracker = None
        self.camera_enabled = True
        self.camera_status = "等待模型"
        self.follow = Follow()
        self.head = []
        super().__init__(controller, state)
        self.setWindowTitle("直播模式 · 本地跟随")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

    def on_model_ready(self, lm):
        super().on_model_ready(lm)
        self.proactive.stop()
        self.mode = "idle"
        self.head = head_nodes(lm.model)
        self.yaw = 0.
        if self.camera_enabled and self.isVisible():
            self.start_camera()

    @property
    def can_track(self):
        return self.lm is not None

    def start_camera(self):
        if not self.can_track or self.tracker is not None:
            return
        self.camera_enabled = True
        self.follow = Follow()
        self.tracker = CameraTracker(self)
        self.tracker.detected.connect(self.follow.observe)
        if getattr(self, "rig", None) is not None:
            self.demo = False
            self.expression.recenter()
            if hasattr(self.tracker, "pose"):
                self.tracker.expressions = True
                self.tracker.pose.connect(self.expression.observe)
        self.tracker.status.connect(self._status)
        self.tracker.failed.connect(self._failed)
        self.tracker.start()

    def _status(self, message):
        self.camera_status = message
        if self.controller.tray:
            self.controller.tray.setToolTip("直播模式 · " + message)

    def _failed(self, message):
        self.camera_enabled = False
        self.stop_camera()
        self._status(message)
        if self.controller.tray:
            self.controller.tray.showMessage("直播模式 · 已切换到待机", message + "。右键可重试。")

    def stop_camera(self):
        tracker, self.tracker = self.tracker, None
        if tracker is not None:
            tracker.stop()
            tracker.deleteLater()
        self.follow.neutral = None
        if getattr(self, "rig", None) is not None:
            self.expression.recenter()
        self._status("摄像头已关闭")

    def release_model(self):
        self.stop_camera()
        super().release_model()

    def hideEvent(self, event):
        self.camera_enabled = False
        if self.tracker is not None:
            self.stop_camera()
        super().hideEvent(event)

    def _edge_strip(self):
        area = self._screen_rect()
        return QRect(area.x(), area.y(), max(8, int(area.width() * .4)), max(8, int(area.height() * .7)))

    def _apply_geometry(self):
        area = self._screen_rect()
        width, height, _, _ = self._window_metrics(self._edge_strip())
        rect = QRect(0, 0, width, height)
        rect.moveBottomRight(area.bottomRight())
        self.anchor = QPointF(rect.center())
        if rect != self.geometry():
            self._mask_age = MASK_INTERVAL
            self.setGeometry(rect)

    def tick(self, dt):
        if self.lm is None:
            self._apply_geometry()
            return
        self.anim_time += dt
        self.follow.step(dt)
        self._compute_frame()
        self._apply_geometry()
        self._render()
        self._mask_age += dt
        if self._mask_age >= MASK_INTERVAL:
            self._update_mask()

    def _pose(self):
        world, weights = super()._pose()
        yaw, pitch = self.follow.angles
        if not self.head:
            self.yaw = yaw
            # For unrigged assets tilt the entire avatar around its centre.
            _, low, high = self.lm.anim_bounds(self.anim)
            pivot = np.array([0, (high + low) / 2, 0], np.float32)
            transform = rot_x(pitch * .55)
            indices = slice(None)
        else:
            pivot = world[self.head[0], :3, 3]
            transform = rot_y(yaw) @ rot_x(pitch)
            indices = self.head
        transform[:3, 3] = pivot - transform[:3, :3] @ pivot
        result = world.copy()
        result[indices] = transform @ world[indices]
        return result, weights

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.controller.show_pet_menu(self, event.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, event):
        event.ignore()

    def snapshot_position(self):
        # The overlay must never replace the desktop pet's last position.
        pass
