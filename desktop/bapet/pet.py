from __future__ import annotations

import logging
import math
import random
import re
import time
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QBitmap, QColor, QCursor, QFont, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

from .config import PetState
from .gestures import SeatedGestures
from . import himari_codex
from .dialogue import DesktopNotice, DialogueBubble
from .himari_chat import HimariChat
from .models import LoadedModel
from .proactive import Proactive
from .renderer import Frame

if TYPE_CHECKING:
    from .app import Controller

log = logging.getLogger(__name__)

BASE_PPU = 220.0  # logical pixels per model unit at 100% size (~240 px tall characters)
WALK_SPEED = 0.55  # model units per second at 100% speed
DRAG_THRESHOLD = 5
CROSSFADE = 0.25
GRAVITY = 2600.0  # px/s^2
TURN_SPEED = 7.0  # rad/s
MASK_INTERVAL = 0.12  # seconds between input-mask refreshes
SCREEN_EDGE_DIVISOR = 5
LEFT_EDGE, TOP_EDGE, RIGHT_EDGE = range(3)
STATUS_WIDTH = 220
STATUS_HEIGHT = 44


def _wrap_angle(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


class Pet(QWidget):
    def __init__(self, controller: "Controller", state: PetState) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if controller.settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Desktop Pet")
        self.setMouseTracking(False)

        self.controller = controller
        self.state = state
        self.lm: LoadedModel | None = None
        self.gestures: SeatedGestures | None = None
        self._acquired: str | None = None
        self.status_text = "Loading…"
        self.error: str | None = None
        self._bubble: DialogueBubble | None = None
        self._notice = DesktopNotice(self)
        self._notice.opened.connect(self.open_notice)
        self._chat: HimariChat | None = None
        self._chats: dict[str, HimariChat] = {}
        self._cue = None
        self._last_cue = ("", 0.)
        self._next_render = 0.
        self._local_notice = False
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._say_line)
        self.proactive = Proactive(self)

        # behavior
        self.mode = "loading"  # loading | idle | walk | drag | fall | react | custom
        self.anchor = QPointF(state.x, state.y)
        self.target = QPointF()
        self._edge = TOP_EDGE if controller.settings.movement == "walk" else RIGHT_EDGE
        self._patrol_direction = 1
        self._turn_at_target = False
        self.idle_left = random.uniform(1.0, 3.0)
        self.idle_time = 0.0
        self.vy = 0.0
        self.yaw = 0.0
        self.target_yaw = 0.0

        # animation
        self.anim: int | None = None
        self.anim_time = 0.0
        self.anim_loop = True
        self.anim_speed = 1.0
        self.prev_pose: tuple[np.ndarray, dict] | None = None
        self.prev_anim: int | None = None
        self.fade = 1.0
        self.current_pose: tuple[np.ndarray, dict] | None = None

        # drag
        self._press_pos: QPoint | None = None
        self._press_anchor = QPointF()
        self._dragging = False

        # output
        self._frame: Frame | None = None
        self._frame_key = None
        self._image: QImage | None = None
        self._buffer: np.ndarray | None = None
        self._mask_age = MASK_INTERVAL
        self._mask_size = None

        self._place_initial()
        self._apply_geometry()

    # ------------------------------------------------------------------ model
    def set_model(self, file: str) -> None:
        self._click_timer.stop()
        self.proactive.stop()
        if self._bubble is not None:
            self._bubble.dismiss()
        if self._chat is not None:
            self._chat.close()
        self.release_model()
        self._acquired = file
        self.state.model = file
        self.error = None
        self.mode = "loading"
        self.status_text = "Loading…"
        self.prev_pose = None
        self.current_pose = None
        self._image = None
        self._buffer = None
        self._frame = None
        self.clearMask()
        lm = self.controller.manager.acquire(file)
        if lm is not None:
            self.on_model_ready(lm)
        self.update()

    def on_model_ready(self, lm: LoadedModel) -> None:
        self.lm = lm
        self.gestures = None if self.controller.live else SeatedGestures.for_model(lm.model, lm.idle)
        self.error = None
        self._frame_key = None
        if self.mode in ("loading", "custom", "react"):
            self.mode = "idle"
        self.play(lm.idle, loop=True, crossfade=False)
        self.idle_left = random.uniform(14., 22.) if self.gestures else random.uniform(2., 5.)
        if self.controller.settings.movement == "walk" and not self.state.still:
            self.mode = "fall"
            self.vy = 0.0
        self.proactive.restart()

    def on_model_status(self, text: str) -> None:
        if self.lm is None:
            self.status_text = text
            self.update()

    def on_model_error(self, message: str) -> None:
        if self.lm is None:
            self.error = message
            self.status_text = "Failed to load — right-click to retry"
            self.update()

    def release_model(self) -> None:
        self._cue = None
        self.proactive.stop()
        self.gestures = None
        if self._acquired is not None:
            self.controller.manager.release(self._acquired)
            self._acquired = None
        self.lm = None
        self.anim = None

    @property
    def label(self) -> str:
        return "日鞠"

    # ------------------------------------------------------------------ animation
    def play(self, index: int | None, loop: bool = True, crossfade: bool = True, speed: float = 1.0) -> None:
        if self.lm is None:
            return
        if self.gestures is not None:
            self.gestures.interrupt()
        if index is None:
            index = self.lm.idle
        if crossfade and self.current_pose is not None:
            self.prev_pose = self.current_pose
            self.prev_anim = self.anim
            self.fade = 0.0
        else:
            self.prev_pose = None
            self.prev_anim = None
            self.fade = 1.0
        if index != self.anim or not loop or not self.anim_loop:
            self.anim_time = 0.0
        self.anim = index
        self.anim_loop = loop
        self.anim_speed = speed
        self._frame_key = None

    def play_named(self, index: int) -> None:
        """Play an arbitrary animation once (from the context menu)."""
        self.mode = "custom"
        self.play(index, loop=False)

    def play_gesture(self, name: str) -> None:
        if self.gestures is None or self._dragging:
            return
        if self.mode != "idle" or self.gestures.active:
            self._go_idle()
        self.target_yaw = 0.
        self.gestures.begin(name)

    def express(self, emotion, intensity):
        if not self.controller.settings.reactions or self.gestures is None or not self.isVisible():
            return
        if intensity == -1:
            cues = (("关心", "安静|陪您|别担心|辛苦"), ("发现", "发现|找到|解决|原来"),
                    ("开心", "呵呵|开心|太好|哈哈"), ("问候", "早上好|欢迎|在哦"), ("好奇", "？"))
            emotion = next((label for label, pattern in cues if re.search(pattern, emotion)), "平静")
            intensity = 1
        key = {"思考": "think", "关心": "tuck", "发现": "idea", "开心": "giggle",
               "问候": "wave", "好奇": "peek"}.get(emotion)
        now = time.monotonic()
        if (key not in self.gestures.actions or not intensity or
                (self._last_cue[0] == key and now - self._last_cue[1] < 20)):
            return
        self._cue = (key, intensity, now + (9 if intensity == 2 else 6))

    def _play_cue(self, now):
        if not self._cue:
            return
        key, level, until = self._cue
        if now > until or not self.controller.settings.reactions:
            self._cue = None
        elif (self.mode == "idle" and not self.gestures.active and self._press_pos is None
              and not self._dragging and not QApplication.activePopupWidget()
              and now - self._last_cue[1] >= (1 if level == 2 else 3)):
            self.play_gesture(key)
            self._last_cue = key, now
            self._cue = None

    def _pose(self) -> tuple[np.ndarray, dict]:
        model = self.lm.model
        if self.anim is None:
            rest = model.rest_pose()
            return rest.world[0], {n: w[0] for n, w in rest.weights.items()}
        world, weights = model.bake(self.anim).sample(self.anim_time, self.anim_loop)
        if self.prev_pose is not None and self.fade < 1.0:
            k = self.fade * self.fade * (3 - 2 * self.fade)
            pw, pweights = self.prev_pose
            world = pw + (world - pw) * np.float32(k)
            weights = dict(weights)
            for n, w in pweights.items():
                if n in weights and len(weights[n]) == len(w):
                    weights[n] = w + (weights[n] - w) * k
        return world, weights

    def _anim_finished(self) -> bool:
        if self.anim is None or self.anim_loop:
            return False
        return self.anim_time >= self.lm.model.animations[self.anim].duration

    # ------------------------------------------------------------------ geometry
    @property
    def ppu(self) -> float:
        return BASE_PPU * self.controller.settings.size * self.state.size

    def _compute_frame(self) -> Frame:
        s = self.controller.settings
        anims = {self.lm.idle, self.anim}
        if self.prev_pose is not None and self.fade < 1.0:
            anims.add(self.prev_anim)
        strip = self._edge_strip()
        key = (tuple(sorted(a for a in anims if a is not None)), self.ppu, s.pitch_deg,
               s.outline, s.outline_width, strip.width(), strip.height())
        if key != self._frame_key or self._frame is None:
            radius, y_min, y_max = 0.0, 0.0, 0.0
            for a in anims:
                r, lo, hi = self.lm.anim_bounds(a)
                radius, y_min, y_max = max(radius, r), min(y_min, lo), max(y_max, hi)
            margin = min(int(math.ceil(s.outline_width if s.outline else 0)) + 3,
                         (min(strip.width(), strip.height()) - 1) // 2)
            pitch = math.radians(s.pitch_deg)
            frame = Frame.fit(radius, y_min, y_max, self.ppu, pitch, margin)
            if frame.width > strip.width() or frame.height > strip.height():
                # 只有角色放不下时才缩小，给整个画面腾出空间。
                fit = min((strip.width() - 2 * margin - 0.5) / max(1, frame.width - 2 * margin),
                          (strip.height() - 2 * margin - 0.5) / max(1, frame.height - 2 * margin))
                frame = Frame.fit(radius, y_min, y_max, self.ppu * fit, pitch, margin)
            self._frame = frame
            self._frame_key = key
        return self._frame

    def _window_metrics(self, strip: QRect) -> tuple[int, int, float, float]:
        if self.lm is not None and self._frame is not None:
            f = self._frame
            return f.width, f.height, f.anchor_x, f.anchor_y
        width = min(STATUS_WIDTH, strip.width())
        height = min(STATUS_HEIGHT, strip.height())
        return width, height, width / 2, float(height)

    def _window_rect(self) -> QRect:
        width, height, offset_x, offset_y = self._window_metrics(self._edge_strip())
        return QRect(int(round(self.anchor.x() - offset_x)), int(round(self.anchor.y() - offset_y)),
                     width, height)

    def _apply_geometry(self) -> None:
        if not self._dragging:
            x0, x1, y0, y1 = self._bounds_for_anchor()
            self.anchor.setX(min(max(self.anchor.x(), x0), x1))
            self.anchor.setY(min(max(self.anchor.y(), y0), y1))
        rect = self._window_rect()
        if rect != self.geometry():
            if rect.size() != self.size():
                self._mask_age = MASK_INTERVAL  # refresh mask right away
            self.setGeometry(rect)
        if self._bubble is not None and self._bubble.isVisible():
            self._bubble.place_in(self._edge_strip(), self._area_above_input())
        self._place_notice()
        if self._chat is not None and self._chat.isVisible():
            self._chat.place_in(self._area_above_input())

    def _screen_rect(self) -> QRect:
        screen = QApplication.screenAt(self.anchor.toPoint()) or self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry()

    def _edge_strip(self) -> QRect:
        area = self._screen_rect()
        width, height = area.width(), area.height()
        if self._edge == TOP_EDGE:
            return QRect(area.x(), area.y(), width, max(8, height // SCREEN_EDGE_DIVISOR))
        thickness = max(8, width // SCREEN_EDGE_DIVISOR)
        x = area.x() + (width - thickness if self._edge == RIGHT_EDGE else 0)
        return QRect(x, area.y(), thickness, self._area_above_input().height())

    def _area_above_input(self) -> QRect:
        area = self._screen_rect()
        area.setHeight(area.height() * (SCREEN_EDGE_DIVISOR - 1) // SCREEN_EDGE_DIVISOR)
        return area

    def _nearest_edge(self) -> int:
        area = self._screen_rect()
        center = self._window_rect().center()
        x = (center.x() - area.x()) / area.width()
        y = (center.y() - area.y()) / area.height()
        distances = (abs(x), abs(y), abs(1 - x))
        return min(range(len(distances)), key=distances.__getitem__)

    def _place_initial(self) -> None:
        if self.anchor != QPointF(-1, -1) and QApplication.screenAt(self.anchor.toPoint()):
            if self.controller.settings.movement != "walk":
                self._edge = self._nearest_edge()
            return
        area = QApplication.primaryScreen().availableGeometry()
        self.anchor = QPointF(
            area.left() + area.width() * (1 - 0.5 / SCREEN_EDGE_DIVISOR),
            area.bottom() - (0 if self.controller.settings.movement == "walk" else area.height() * 0.1),
        )

    def _bounds_for_anchor(self) -> tuple[float, float, float, float]:
        """计算能让整个窗口留在当前边带内的位置。"""
        strip = self._edge_strip()
        width, height, offset_x, offset_y = self._window_metrics(strip)
        x0, y0 = strip.x() + offset_x, strip.y() + offset_y
        return x0, x0 + max(0, strip.width() - width), y0, y0 + max(0, strip.height() - height)

    # ------------------------------------------------------------------ behavior
    def tick(self, dt: float) -> None:
        s = self.controller.settings
        if s.movement == "walk" and not self._dragging:
            self._edge = TOP_EDGE
        if self.lm is None:
            self._apply_geometry()
            return
        chatting = self._chat is not None and self._chat.isVisible()
        reading = self._notice.isVisible() and (self._notice.expanded or self._notice.underMouse())
        movement = "still" if (self.state.still or self.controller.paused or chatting or reading) else s.movement
        ppu = self._frame.ppu if self._frame is not None else self.ppu
        speed_px = WALK_SPEED * ppu * s.speed

        if self.gestures is not None:
            self._play_cue(time.monotonic())
            can_start = (self.isVisible() and self.mode == "idle" and self.idle_time >= 1.3
                         and abs(self.yaw) < .06 and self._press_pos is None
                         and not (chatting or reading or self._click_timer.isActive())
                         and not (self._bubble and self._bubble.isVisible())
                         and QApplication.activePopupWidget() is None)
            side = 0
            if self.underMouse():
                side = 1 if self.mapFromGlobal(QCursor.pos()).x() >= self.width()/2 else -1
            self.gestures.advance(dt, can_start=can_start, hover_side=side)
            if self.gestures.active:
                self.idle_left = max(self.idle_left, 2.5)

        if self.mode == "idle":
            self.idle_time += dt
            self.idle_left -= dt
            if self.idle_time > 1.2:
                self.target_yaw = 0.0
            if movement == "walk" and self._above_ground():
                self.mode, self.vy = "fall", 0.0
            elif self.idle_left <= 0 and not (self.gestures and self.gestures.active):
                if movement != "still" and random.random() < 0.7:
                    self._start_walk(movement)
                else:
                    self.idle_left = random.uniform(10., 19.) if self.gestures else random.uniform(3., 8.)
        elif self.mode == "walk":
            if movement == "still":
                self._go_idle()
            else:
                x0, x1, y0, y1 = self._bounds_for_anchor()
                self.target.setX(min(max(self.target.x(), x0), x1))
                self.target.setY(min(max(self.target.y(), y0), y1))
                d = self.target - self.anchor
                dist = math.hypot(d.x(), d.y())
                step = speed_px * dt
                if dist <= step or dist < 1:
                    self.anchor = QPointF(self.target)
                    if movement == "float" and self._turn_at_target:
                        next_edge = self._edge + self._patrol_direction
                        if LEFT_EDGE <= next_edge <= RIGHT_EDGE:
                            self._edge = next_edge
                        else:
                            self._patrol_direction *= -1
                    self._go_idle()
                else:
                    self.anchor += d * (step / dist)
                    if movement == "walk":
                        self.target_yaw = math.copysign(math.radians(75), d.x())
                    else:
                        self.target_yaw = math.atan2(d.x(), d.y())
        elif self.mode == "fall":
            ground = self._bounds_for_anchor()[3]
            self.vy += GRAVITY * dt
            y = self.anchor.y() + self.vy * dt
            if y >= ground:
                y = ground
                self._go_idle()
            self.anchor = QPointF(self.anchor.x(), y)
        elif self.mode in ("react", "custom"):
            self.target_yaw = 0.0
            if self._anim_finished():
                self._go_idle()
        elif self.mode == "drag":
            self.target_yaw = 0.0

        # turn smoothly
        diff = _wrap_angle(self.target_yaw - self.yaw)
        max_turn = TURN_SPEED * dt
        self.yaw = _wrap_angle(self.yaw + max(-max_turn, min(max_turn, diff)))

        # advance animation
        self.anim_time += dt * self.anim_speed
        if self.fade < 1.0:
            self.fade = min(1.0, self.fade + dt / CROSSFADE)
            if self.fade >= 1.0:
                self.prev_pose = None
                self._frame_key = None

        self._compute_frame()
        self._apply_geometry()
        calm = (self.mode == "idle" and self.fade >= 1 and abs(diff) < .01 and not self._dragging
                and not self.underMouse() and not (self.gestures and self.gestures.active))
        now = time.monotonic()
        self._mask_age += dt
        if self.isVisible() and (not calm or now >= self._next_render):
            self._next_render = now + (1/12 if calm else 0)
            self._render()
            if self._mask_age >= MASK_INTERVAL and not self._dragging:
                self._update_mask()

    def _above_ground(self) -> bool:
        return self.anchor.y() < self._bounds_for_anchor()[3] - 1

    def _go_idle(self) -> None:
        self.mode = "idle"
        self.idle_time = 0.0
        self.idle_left = random.uniform(12., 21.) if self.gestures else random.uniform(2.5, 8.)
        self.play(self.lm.idle, loop=True)

    def _start_walk(self, movement: str) -> None:
        x0, x1, y0, y1 = self._bounds_for_anchor()
        ppu = self._frame.ppu if self._frame is not None else self.ppu
        if movement == "walk":
            if x1 <= x0:
                return
            tx, ty = random.uniform(x0, x1), y1
        elif self._edge == TOP_EDGE:
            tx, ty = (x1 if self._patrol_direction > 0 else x0), self.anchor.y()
        else:
            down = (self._edge == RIGHT_EDGE) == (self._patrol_direction > 0)
            tx, ty = self.anchor.x(), (y1 if down else y0)
        # 沿三条边活动，到两侧的下边界就折返。
        max_trip = ppu * random.uniform(1.0, 4.0)
        d = QPointF(tx, ty) - self.anchor
        dist = math.hypot(d.x(), d.y())
        self._turn_at_target = movement == "float" and dist <= max_trip
        if dist > max_trip:
            d *= max_trip / dist
        self.target = self.anchor + d
        self.mode = "walk"
        self.play(self.lm.walk if self.lm.walk is not None else self.lm.idle, loop=True,
                  speed=self.controller.settings.speed)

    def react(self) -> None:
        if self.lm is None or self.lm.react is None:
            return
        self.mode = "react"
        self.play(self.lm.react, loop=False)

    # ------------------------------------------------------------------ rendering
    def _render(self) -> None:
        s = self.controller.settings
        world, weights = self._pose()
        cloth = None
        if self.gestures is not None and self.anim in (self.lm.idle, self.lm.walk, self.lm.react):
            world, cloth = self.gestures.pose(world, self.fade)
        self.current_pose = (world, weights)
        dpr = self.devicePixelRatioF()
        try:
            w, h, rgba = self.controller.renderer.render(
                self.lm.gpu, world, weights, self._frame, self.yaw, scale=dpr,
                outline_px=s.outline_width if s.outline else 0.0,
                blanket=cloth,
            )
        except Exception:  # noqa: BLE001
            log.exception("render failed")
            return
        self._buffer = rgba
        img = QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888_Premultiplied)
        img.setDevicePixelRatio(dpr)
        self._image = img
        self.update()

    def _update_mask(self) -> None:
        self._mask_age = 0.0
        if self._buffer is None or self._frame is None:
            self.clearMask()
            return
        lw, lh = self.width(), self.height()
        alpha = self._buffer[:, :, 3]
        h, w = alpha.shape
        ys = np.minimum((np.arange(lh) * h / max(lh, 1)).astype(int), h - 1)
        xs = np.minimum((np.arange(lw) * w / max(lw, 1)).astype(int), w - 1)
        solid = alpha[np.ix_(ys, xs)] > 16
        # Dilate by 2 px so edges stay clickable and anti-aliasing is not clipped.
        grown = solid.copy()
        for dy, dx in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            grown |= np.roll(np.roll(solid, dy, axis=0), dx, axis=1)
        if not grown.any():
            grown[lh // 2, lw // 2] = True
        argb = np.where(grown, np.uint32(0xFF000000), np.uint32(0)).astype(np.uint32)
        img = QImage(argb.data, lw, lh, lw * 4, QImage.Format.Format_ARGB32)
        self.setMask(QBitmap.fromImage(img.createAlphaMask()))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if self.lm is not None and self._image is not None:
            p.drawImage(QPointF(0, 0), self._image)
        else:
            self._paint_status(p)
        p.end()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._click_timer.stop()
        self._notice.hide()
        if self._bubble is not None:
            self._bubble.dismiss()
        if self._chat is not None:
            self._chat.hide()
        super().hideEvent(event)

    def _say_line(self) -> None:
        self.react()
        if self._chat is not None and self._chat.isVisible():
            return
        if self._bubble is None:
            self._bubble = DialogueBubble(self)
        line = self._bubble.show_next(self._edge_strip(), self._area_above_input())
        if line is not None:
            if self._notice.message:
                self._notice.fold()
                self._notice.hide()
            self.controller.voice.say(line)

    def chat_busy(self):
        return self._chat is not None and (self._chat.busy() or self._chat.isVisible())

    def ready_for_message(self) -> bool:
        return (self.mode in ("idle", "walk") and not self.controller.paused
                and not (self.gestures and self.gestures.active)
                and not self._click_timer.isActive() and self._press_pos is None
                and not self.controller.voice.player.isPlaying()
                and not self._notice.expanded
                and (self._bubble is None or not self._bubble.isVisible())
                and not self.chat_busy())

    def _place_notice(self) -> None:
        if not self._notice.message:
            return
        if self._dragging or not self.isVisible() or (self._bubble and self._bubble.isVisible()):
            self._notice.hide()
            return
        area = self._area_above_input()
        self._notice.place_in(area, area)
        if not self._notice.isVisible():
            self._notice.show()

    def clear_notice(self) -> None:
        self._local_notice = False
        self._notice.dismiss()
        self._notice.present("", expand=False)

    def open_notice(self) -> None:
        if self._bubble is not None:
            self._bubble.take_context()
        context = "" if self._local_notice else self._notice.message
        self.clear_notice()
        self.open_chat(context)

    def announce(self, message: str, *, expand: bool = True, local: bool = False) -> None:
        self._local_notice = local
        self._notice.present(message, expand=expand)
        self._place_notice()
        if self._chat is not None and not local:
            self._chat.refresh_announcement()

    def switch_chat(self) -> None:
        opened = self._chat is not None and self._chat.isVisible()
        if self._chat is not None:
            self._chat.deactivate()
        self._chat = self._chats.get(self.controller.settings.chat_model)
        if self._bubble is not None:
            self._bubble.dismiss()
            self._bubble.take_context()
        self.controller.voice.stop()
        self.proactive.restart()
        if opened:
            self.open_chat()

    def _paint_status(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.fillPath(path, QColor(20, 30, 50, 210))
        p.setPen(QPen(QColor(110, 180, 255) if not self.error else QColor(255, 120, 120), 1.5))
        p.drawPath(path)
        p.setPen(QColor(235, 240, 250))
        f = QFont(self.font())
        f.setPointSizeF(max(8.0, f.pointSizeF() * 0.9))
        p.setFont(f)
        name = self.label
        text = f"{name}\n{self.status_text}"
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

    # ------------------------------------------------------------------ input
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._press_anchor = QPointF(self.anchor)
            self._dragging = False
        elif event.button() == Qt.MouseButton.RightButton:
            self.controller.show_pet_menu(self, event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press_pos is None:
            return
        delta = event.globalPosition().toPoint() - self._press_pos
        if not self._dragging and delta.manhattanLength() >= DRAG_THRESHOLD:
            self._dragging = True
            self._click_timer.stop()
            if self._bubble is not None:
                self._bubble.dismiss()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.clearMask()  # keep receiving events even over transparent pixels
            if self.lm is not None:
                self.mode = "drag"
                self.play(self.lm.pickup, loop=True)
        if self._dragging:
            self.anchor = self._press_anchor + QPointF(delta)
            self._apply_geometry()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._press_pos is None:
            return
        self._press_pos = None
        if self._dragging:
            self._dragging = False
            self.unsetCursor()
            self._mask_age = MASK_INTERVAL
            self._edge = TOP_EDGE if self.controller.settings.movement == "walk" else self._nearest_edge()
            if self.lm is not None:
                self._compute_frame()
            self._apply_geometry()
            self.snapshot_position()
            self.controller.schedule_save()
            if self.lm is not None:
                if self.controller.settings.movement == "walk" and self._above_ground():
                    self.mode, self.vy = "fall", 0.0
                    self.play(self.lm.pickup, loop=True)
                else:
                    self._go_idle()
        elif self.lm is not None:
            self._click_timer.start(QApplication.doubleClickInterval())
        elif self.error:
            self.controller.manager.retry(self.state.model)
            self.error = None
            self.status_text = "Retrying…"
            self.update()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.lm is not None:
            self.react()
            self.open_chat()

    def open_chat(self, quote="") -> None:
        self._click_timer.stop()
        self._press_pos = None
        if self._bubble is not None:
            self._bubble.dismiss()
        if self._chat is None:
            model = self.controller.settings.chat_model
            self._chat = HimariChat(self, model, self.controller.settings)
            self._chat.reaction.connect(self.express)
            self._chat.changed.connect(self.proactive.restart)
            self._chats[model] = self._chat
            if model == "codex":
                self._chat.answered.connect(self.clear_notice)
        context = self._bubble.take_context() if self._bubble is not None else ""
        self._chat.show_near(self._area_above_input(), quote or context)
        if self._chat.model == "codex":
            himari_codex.mark_read()
            self.clear_notice()

    def suspend(self) -> None:
        self.snapshot_position()
        self.proactive.stop()
        if self._chat is not None:
            self._chat.close()
        self.hide()
        self.release_model()

    def snapshot_position(self) -> None:
        self.state.x, self.state.y = self.anchor.x(), self.anchor.y()

    def cursor_inside(self) -> bool:
        return self.geometry().contains(QCursor.pos())
