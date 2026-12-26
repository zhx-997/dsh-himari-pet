from __future__ import annotations

import hashlib
import random
import time
from pathlib import Path

from PySide6.QtCore import QIODevice, QRect, QRectF, QSaveFile, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPaintEvent, QPainter, QPalette, QPen
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox, QWidget

from .config import config_dir, resource_path
from .lines import DialogueDeck, read_groups

DIALOGUE_FILE = "日鞠台词.txt"
GAME_DIALOGUE_FILE = "日鞠游戏台词.txt"
GREETING_FILE = "日鞠问候.txt"
DISPLAY_MS = 5500
MAX_DISPLAY_MS = 12000
OLD_BANKS = {
    DIALOGUE_FILE: "589b6d1e584320ade2b4e9af87c465f94de4f9a259f41b5386eb67701ea9fa68",
    GREETING_FILE: "eaa42b6aa530bb3ae64a3a347f5e91a607de294d3f940204e92e543462158f69",
}


def install_banks(directory: Path) -> None:
    for name, old_digest in OLD_BANKS.items():
        path = directory / name
        if path.exists():
            content = path.read_text("utf-8-sig").rstrip("\n")
            if hashlib.sha256(content.encode()).hexdigest() != old_digest:
                continue
        _write_file(path, resource_path(name).read_bytes())


def _read_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return list(dict.fromkeys(
        line for line in map(str.strip, path.read_text("utf-8-sig").splitlines()) if line
    ))


def _import_game_dialogue(path: Path) -> int:
    if path.suffix.lower() != ".txt" or not path.is_file():
        raise ValueError("请选择一个 UTF-8 编码的 .txt 文件。")
    incoming = _read_lines(path)
    if not incoming:
        raise ValueError("文件里没有可导入的台词。")
    target = config_dir() / GAME_DIALOGUE_FILE
    current = _read_lines(target)
    known = set(current)
    added = [line for line in incoming if line not in known]
    if not added:
        return 0

    data = ("\n".join([*current, *added]) + "\n").encode("utf-8")
    _write_file(target, data)
    return len(added)


def _write_file(target: Path, data: bytes) -> None:
    destination = QSaveFile(str(target))
    if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(destination.errorString())
    if destination.write(data) != len(data):
        destination.cancelWriting()
        raise OSError(destination.errorString())
    if not destination.commit():
        raise OSError(destination.errorString())


def choose_game_dialogue() -> None:
    title = "导入日鞠台词"
    filename, _ = QFileDialog.getOpenFileName(None, title, str(config_dir()), "文本文件 (*.txt)")
    if not filename:
        return
    try:
        count = _import_game_dialogue(Path(filename))
    except UnicodeError:
        QMessageBox.warning(None, title, "请选择以 UTF-8 编码保存的 .txt 文件。")
        return
    except (OSError, ValueError) as error:
        QMessageBox.warning(None, title, str(error))
        return
    message = f"已导入 {count} 句。下次单击日鞠时即可参与随机选取。" if count else "这些台词已在导入的台词库中。"
    QMessageBox.information(None, title, message)


class FloatingBubble(QLabel):
    def __init__(self, pet: QWidget, *, interactive: bool = False) -> None:
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.NoDropShadowWindowHint)
        flags |= Qt.WindowType.WindowStaysOnTopHint if interactive else Qt.WindowType.WindowTransparentForInput
        super().__init__(pet, flags)
        self.setWindowTitle("Himari Dialogue")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setContentsMargins(13, 9, 13, 9)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#382238"))
        self.setPalette(palette)
        font = self.font()
        font.setPixelSize(16)
        font.setWeight(QFont.Weight.Medium)
        self.setFont(font)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)

    def paintEvent(self, event: QPaintEvent) -> None:
        # 透明顶层窗口的圆角外保留透明，气泡内部明确绘制为不透明。
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#a4527c"), 2))
        painter.setBrush(QColor("#fff4fb"))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 10, 10)
        painter.end()
        super().paintEvent(event)

    def place_in(self, strip: QRect, available_area: QRect) -> None:
        rect = self._position_in(strip)
        if rect.height() < self.heightForWidth(rect.width()) or rect.intersects(self.parentWidget().geometry()):
            rect = self._position_in(available_area)
        if rect != self.geometry():
            self.setGeometry(rect)

    def _size_in(self, bounds: QRect) -> tuple[int, int]:
        width = min(bounds.width(), 238, max(128, self.sizeHint().width()))
        return width, min(bounds.height(), max(1, self.heightForWidth(width)))

    def _position_in(self, area: QRect) -> QRect:
        inset = min(6, (min(area.width(), area.height()) - 1) // 2)
        bounds = area.adjusted(inset, inset, -inset, -inset)
        width, height = self._size_in(bounds)
        pet = self.parentWidget().geometry()
        center_x = pet.center().x() - width // 2
        center_y = pet.center().y() - height // 2
        gap = 7
        # 贴近角色摆放，在角落里优先选不会挡住角色的位置。
        positions = ((center_x, pet.top() - gap - height), (pet.right() + 1 + gap, center_y),
                     (pet.left() - gap - width, center_y), (center_x, pet.bottom() + 1 + gap))
        best_overlap = width * height + 1
        for x, y in positions:
            left = min(max(x, bounds.left()), bounds.right() + 1 - width)
            top = min(max(y, bounds.top()), bounds.bottom() + 1 - height)
            rect = QRect(left, top, width, height)
            overlap = rect.intersected(pet)
            overlap_area = overlap.width() * overlap.height()
            if overlap_area < best_overlap:
                best, best_overlap = rect, overlap_area
                if not overlap_area:
                    break
        return best

    def dismiss(self) -> None:
        self._timer.stop()
        self.hide()


class DesktopNotice(FloatingBubble):
    opened = Signal()

    def __init__(self, pet: QWidget) -> None:
        super().__init__(pet, interactive=True)
        self.setWindowTitle("日鞠 · 新桃信")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._timer.timeout.connect(self.fold)
        self.message = ""
        self.expanded = False

    def present(self, message: str, *, expand: bool) -> None:
        self.message = message
        self.expanded = expand
        self.setText(message if expand else "")
        self.setToolTip("单击回复，右键收起" if expand else "查看日鞠的未读桃信")
        if expand:
            self._timer.start(45_000)
        else:
            self._timer.stop()
        self.update()

    def fold(self) -> None:
        self.present(self.message, expand=False)

    def _size_in(self, bounds: QRect) -> tuple[int, int]:
        if not self.expanded:
            return min(bounds.width(), 40), min(bounds.height(), 34)
        width = min(bounds.width(), 290, max(170, self.sizeHint().width()))
        return width, min(bounds.height(), max(1, self.heightForWidth(width)) + 2)

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.expanded:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#994267"), 1.6))
        painter.setBrush(QColor("#ffd9eb"))
        painter.drawRoundedRect(QRectF(2, 6, 34, 24), 5, 5)
        painter.drawLine(4, 9, 19, 20)
        painter.drawLine(19, 20, 34, 9)
        painter.setPen(QPen(QColor("#fff4fb"), 1.5))
        painter.setBrush(QColor("#e33770"))
        painter.drawEllipse(QRectF(27, 1, 12, 12))
        painter.end()

    def mouseReleaseEvent(self, event) -> None:
        if not self.rect().contains(event.position().toPoint()):
            return
        if event.button() == Qt.MouseButton.RightButton:
            self.fold()
        elif event.button() == Qt.MouseButton.LeftButton:
            if self.expanded:
                self.opened.emit()
            else:
                self.present(self.message, expand=True)


class DialogueBubble(FloatingBubble):
    def __init__(self, pet: QWidget) -> None:
        super().__init__(pet)
        self._decks = {name: DialogueDeck() for name in (DIALOGUE_FILE, GREETING_FILE, GAME_DIALOGUE_FILE)}
        self._builtin = {name: read_groups(resource_path(name)) for name in OLD_BANKS}
        self._follow = ""
        self._context = ""
        self._shown_at = 0.0
        self._timer.timeout.connect(self.hide)

    def take_context(self) -> str:
        context, self._context = self._context, ""
        return context if time.monotonic() - self._shown_at < 60 else ""

    def _draw(self, filename: str) -> str:
        if filename == DIALOGUE_FILE and self.isVisible() and self._follow:
            line, self._follow = self._follow, ""
            if self._context:
                self._context += " " + line
            return line
        self._follow = self._context = ""
        directory = config_dir()
        lines = read_groups(directory / filename)
        if filename == DIALOGUE_FILE:
            for greeting, follow in read_groups(directory / GREETING_FILE).items():
                lines.setdefault(greeting, follow)
            game = {line: "" for line in _read_lines(directory / GAME_DIALOGUE_FILE) if line not in lines}
            if game and (not lines or random.randrange(4) == 0):
                filename, lines = GAME_DIALOGUE_FILE, game
        if not lines:
            return ""
        line = self._decks[filename].draw(lines)
        self._follow = lines[line]
        # 导入和自行编辑的内容仅在本机显示。
        if filename != GAME_DIALOGUE_FILE and any(bank.get(line) == self._follow for bank in self._builtin.values()):
            self._context = line
        return line

    def show_next(self, strip: QRect, available_area: QRect, *, filename: str = DIALOGUE_FILE) -> str | None:
        line = self._draw(filename)
        if not line:
            self.dismiss()
            return
        self._show_text(line, strip, available_area)
        return line

    def _show_text(self, line: str, strip: QRect, available_area: QRect) -> None:
        self._shown_at = time.monotonic()
        self.setText(line)
        self.place_in(strip, available_area)
        self.show()
        reading_time_ms = 1600 + 210 * len(line)
        self._timer.start(min(MAX_DISPLAY_MS, max(DISPLAY_MS, reading_time_ms)))
