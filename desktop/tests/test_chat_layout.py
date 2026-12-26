import unittest

from PySide6.QtCore import QEventLoop, QRect
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from bapet.config import resource_path
from bapet.dialogue import DIALOGUE_FILE
from bapet.himari_chat import HimariChat, MessageBubble
from bapet.lines import read_groups


class ChatLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.lines = list(read_groups(resource_path(DIALOGUE_FILE)))

    def open_window(self, model):
        pet = QWidget()
        self.addCleanup(pet.close)
        pet.setGeometry(920, 300, 150, 222)
        chat = HimariChat(pet, model)
        self.addCleanup(chat.close)
        chat.place_in(QRect(0, 0, 1280, 720))
        chat.show()
        return chat

    def check_layout(self, chat, messages):
        # 让 Qt 处理本轮新增的布局和滚动条事件，包括布局过程中继续排队的事件。
        self.app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 5000)
        scroll = chat._timeline
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        bar = scroll.verticalScrollBar()
        self.assertEqual(bar.value(), bar.maximum())
        widgets = [chat._rows.itemAt(i).widget() for i in range(chat._rows.count() - 1)]
        bubbles = [widget for widget in widgets if isinstance(widget, MessageBubble)]
        self.assertEqual([b.toPlainText() for b in bubbles], [m["text"] for m in messages])
        for first, second in zip(widgets, widgets[1:]):
            self.assertLess(first.geometry().bottom(), second.geometry().top())
        for bubble in bubbles:
            self.assertLess(bubble.geometry().right(), scroll.viewport().width())
            self.assertEqual(bubble.horizontalScrollBar().maximum(), 0)
            self.assertEqual(bubble.verticalScrollBar().maximum(), 0)
            self.assertLessEqual(bubble.document().size().height(), bubble.viewport().height())
            cursor = bubble.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.assertTrue(bubble.viewport().rect().contains(bubble.cursorRect(cursor)))
        self.assertLess(widgets[-1].geometry().bottom() - bar.maximum(), scroll.viewport().height())
        return bubbles

    def test_wrap_both_roles_and_source_on_resize(self):
        url = "https://www.zotero.org/support/attaching_files"
        messages = [
            {"role": "assistant", "text": self.lines[0] + self.lines[1], "source": url},
            {"role": "user", "text": url},
            {"role": "assistant", "text": "\n\n".join(self.lines[2:6])},
        ]
        for model in ("codex", "qwen"):
            with self.subTest(model=model):
                chat = self.open_window(model)
                chat._show_messages(messages)
                small = self.check_layout(chat, messages)[0].width()
                buttons = chat._timeline.findChildren(QPushButton)
                self.assertEqual(len(buttons), int(model == "codex"))
                chat._expand_button.click()
                self.assertGreater(self.check_layout(chat, messages)[0].width(), small)
                chat._expand_button.click()
                self.assertEqual(self.check_layout(chat, messages)[0].width(), small)

    def test_long_reply_history_and_replacement(self):
        chat = self.open_window("codex")
        messages = [{"role": "assistant", "text": line} for line in self.lines[:47]]
        messages.append({"role": "assistant", "text": "\n".join(self.lines)})
        chat._show_messages(messages)
        self.check_layout(chat, messages)
        self.assertGreater(chat._timeline.verticalScrollBar().maximum(), 0)
        chat._expand_button.click()
        self.check_layout(chat, messages)
        chat._show_messages(messages[:1])
        self.check_layout(chat, messages[:1])
        self.assertEqual(chat._timeline.verticalScrollBar().maximum(), 0)
