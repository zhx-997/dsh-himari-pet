"""Local PNGs. The calibrated first Himari portrait has its own face rig."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImageReader, QPainter
from PySide6.QtWidgets import QFileDialog

from .config import PetState
from .live import LivePet
from .face_pose import Expression, demo_pose
from .himari_rig import HimariRig, matches


def load_portrait(path: Path):
    reader = QImageReader(str(path), b"png")
    size = reader.size()
    if size.isEmpty() or size.width() * size.height() > 32_000_000:
        raise ValueError("请选择有效的 PNG 立绘，最多 3200 万像素。")
    image = reader.read()
    if image.isNull():
        raise ValueError("无法读取 PNG 文件，请检查原图。")
    image.setDevicePixelRatio(1.)
    return image


def choose_preview(parent, folder: Path, saved: str):
    # An explicit local copy next to the app wins over a previously selected image.
    for name in ("临战日鞠与白色花环.png", "Himari.png"):
        local = folder / name
        if local.is_file():
            return local
    if saved and Path(saved).suffix.lower() == ".png" and Path(saved).is_file():
        return Path(saved)
    selected, _ = QFileDialog.getOpenFileName(parent, "预览第一版立绘（不打开摄像头）",
                                               "", "PNG 立绘 (*.png)")
    return Path(selected) if selected else None


class PortraitPet(LivePet):
    def __init__(self, controller, state: PetState, source):
        super().__init__(controller, state)
        self.source = source
        self.rig = None
        self.demo = False
        self.expression = Expression()
        if source.size() == QSize(1122, 1402) and matches(state.model):
            self.rig = HimariRig(controller.renderer.ctx, source)
        self.mode = "idle"
        self._scaled_key = None
        self.setWindowTitle("直播模式 · 立绘")
        self.tick(0.)

    @property
    def can_track(self):
        return True

    def set_demo(self, enabled):
        self.camera_enabled = False
        self.stop_camera()
        self.demo = enabled
        self.anim_time = 0.
        if enabled:
            self._status("动作演示 · 摄像头已关闭")

    def release_model(self):
        super().release_model()
        if self.rig is not None:
            self.rig.close()
            self.rig = None

    def _draw_rig(self, dt, area, limit):
        self.anim_time += dt
        size = QSize(1206, 1431).scaled(limit, Qt.AspectRatioMode.KeepAspectRatio)
        rect = QRect(0, 0, size.width(), size.height())
        rect.moveBottomRight(area.bottomRight())
        self.anchor = QPointF(rect.center())
        if self.geometry() != rect:
            self.setGeometry(rect)
        dpi = self.devicePixelRatioF()
        offset = self.follow.step(dt)
        values = demo_pose(self.anim_time) if self.demo else self.expression.step(dt)
        self._image = self.rig.draw((size * dpi).toTuple(), values, offset, self.anim_time, dt)
        self._image.setDevicePixelRatio(dpi)
        self.update()

    def tick(self, dt):
        area = self._screen_rect()
        limit = self._edge_strip().size()
        limit.setHeight(min(limit.height(), max(1, round(255 * self.state.size))))
        if self.rig is not None:
            self._draw_rig(dt, area, limit)
            return
        size = self.source.size().scaled(limit, Qt.AspectRatioMode.KeepAspectRatio)
        ratio = self.devicePixelRatioF()
        key = (size.width(), size.height(), ratio)
        if key != self._scaled_key:
            self._scaled_key = key
            self._image = self.source.scaled(size * ratio, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation)
            self._image.setDevicePixelRatio(ratio)
            self.update()
        horizontal, vertical = self.follow.step(dt)
        # Translate the window only. Keep the waist below the work-area edge.
        dx = round(size.width() * (.065 - horizontal * .12))
        dy = round(size.height() * (.035 + vertical * .12))
        rect = QRect(0, 0, size.width(), size.height() - dy)
        rect.moveBottomRight(area.bottomRight())
        rect.translate(-dx, 0)
        self.anchor = QPointF(rect.center())
        if self.geometry() != rect:
            self.setGeometry(rect)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(self.rect(), Qt.GlobalColor.transparent)
        painter.drawImage(QPointF(), self._image)
        # No labels over successfully tracked broadcasts. Do flag failed input.
        status = self.camera_status
        if self.demo or (self.rig is not None and status not in (
                "等待模型", "摄像头已关闭", "面捕中 · 头部 / 眨眼 / 嘴形")):
            if "拒绝" in status:
                status = "摄像头权限被拒绝 · 右键重试"
            elif self.tracker is None and not self.demo:
                status = "摄像头不可用 · 右键重试"
            elif status == "等待人脸":
                status = "摄像头已开启 · 等待人脸"
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(max(9, min(13, self.width()//20)))
            painter.setFont(font)
            width = min(self.width(), painter.fontMetrics().horizontalAdvance(status)+26)
            bar = QRect((self.width()-width)//2, self.height()-36, width, 28)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(30, 34, 60, 224))
            painter.drawRoundedRect(bar, 13, 13)
            painter.setPen(QColor("#fcfaff"))
            painter.drawText(bar, Qt.AlignmentFlag.AlignCenter, status)
        painter.end()
