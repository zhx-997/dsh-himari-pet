import os
import tempfile
from pathlib import Path
import unittest

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QWidget

from bapet.config import config_dir, resource_path
from bapet.dialogue import DIALOGUE_FILE, GREETING_FILE, DialogueBubble, install_banks
from bapet.himari_chat import message_body, visible_message
from bapet.lines import read_groups, spoken_text


class DialogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=os.environ["HIMARI_TEST_SCRATCH"])
        self.addCleanup(self.directory.cleanup)
        old = os.environ.get("APPDATA")
        if old is None:
            self.addCleanup(os.environ.pop, "APPDATA")
        else:
            self.addCleanup(os.environ.__setitem__, "APPDATA", old)
        os.environ["APPDATA"] = self.directory.name
        config_dir().mkdir()
        install_banks(config_dir())
        self.parent = QWidget()
        self.addCleanup(self.parent.close)
        self.bubble = DialogueBubble(self.parent)
        self.addCleanup(self.bubble.close)

    def draw(self, filename=DIALOGUE_FILE):
        area = QRect(0, 0, 1280, 700)
        return self.bubble.show_next(area, area, filename=filename)

    def test_every_line_and_follow_up_once(self):
        groups = read_groups(resource_path(DIALOGUE_FILE)) | read_groups(resource_path(GREETING_FILE))
        seen = set()
        for _ in groups:
            first = self.draw()
            self.assertIn(first, groups)
            self.assertNotIn(first, seen)
            seen.add(first)
            expected = first
            if groups[first]:
                self.assertEqual(self.draw(), groups[first])
                expected += " " + groups[first]
            self.assertEqual(self.bubble.take_context(), expected)
            self.assertFalse(self.bubble.take_context())
        self.assertEqual(seen, set(groups))
        self.assertNotEqual(self.draw(), first)
        greetings = read_groups(resource_path(GREETING_FILE))
        self.assertEqual({self.draw(GREETING_FILE) for _ in greetings}, set(greetings))

    def test_dismiss_cancels_follow_up(self):
        groups = read_groups(resource_path(DIALOGUE_FILE)) | read_groups(resource_path(GREETING_FILE))
        for _ in groups:
            self.assertIn(self.draw(), groups)
            self.bubble.dismiss()

    def test_reply_can_quote_an_opening_with_punctuation(self):
        line = "老师，是「全知」哦。（＾▽＾）"
        raw = message_body("真的吗？", line)
        self.assertIn(line, raw)
        self.assertEqual(visible_message(raw), "真的吗？")
        self.assertEqual(message_body("晚安。", ""), "晚安。")

    def test_preserve_local_edits_and_keep_them_local(self):
        path = config_dir() / DIALOGUE_FILE
        path.write_text("老师，这是您给我写的便条。\n", "utf-8")
        (config_dir() / GREETING_FILE).write_text("", "utf-8")
        install_banks(config_dir())
        self.assertEqual(self.draw(), "老师，这是您给我写的便条。")
        self.assertEqual(self.bubble.take_context(), "")

    def test_speech_excludes_faces_only(self):
        for name in (DIALOGUE_FILE, GREETING_FILE):
            for pair in read_groups(resource_path(name)).items():
                for line in filter(bool, pair):
                    self.assertTrue(spoken_text(line).endswith(("。", "？", "！", "…")), line)
        self.assertEqual(spoken_text("三张（含老师的）和（12）。（＾▽＾）"), "三张（含老师的）和（12）。")
        self.assertEqual(spoken_text("保存到(test_dir)"), "保存到(test_dir)")
