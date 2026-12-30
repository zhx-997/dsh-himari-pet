import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QRect
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from bapet import himari_codex as codex
from bapet import notebook as book
from bapet.config import Channel, Settings, Subject
from bapet.himari_chat import Draft, HimariChat, dsh_payload
from bapet.himari_memory import Topic, accessible, memories, relevant
from bapet.preferences import NoteEditor
from bapet.proactive import Activity, interval, quiet_command


class MemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = tempfile.TemporaryDirectory(dir=os.environ["HIMARI_TEST_SCRATCH"])
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        for name in ("APPDATA", "LOCALAPPDATA", "CODEX_HOME", "DSH_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
            if name in os.environ:
                self.addCleanup(os.environ.__setitem__, name, os.environ[name])
            else:
                self.addCleanup(os.environ.pop, name, None)
            os.environ[name] = str(self.folder / name)

    def test_real_semantic_search_and_deletion(self):
        n = book.save(book.Note("经历", "出行", "乘坐高铁去北京"))
        book.save(book.Note("经历", "渲染", "桌宠的屏幕刷新频率"))
        self.assertEqual(book.recall("我们坐什么火车到首都", Settings())[0]["标题"], "出行")
        self.assertFalse(book.recall("明天看什么电影", Settings()))
        self.assertEqual(book.recall("高铁", Settings())[0]["标题"], "出行")
        self.assertEqual(book.recall("高铁", Settings(share_notes=False)), [])
        book.remove(n.uid)
        self.assertFalse(book.recall("高铁", Settings()))
        with book.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM terms WHERE terms MATCH '高铁'").fetchone()[0], 0)

    def test_user_memory_not_implicit(self):
        self.assertFalse(book.command("你还记住约定了吗？", "codex"))
        self.assertFalse(book.notes())
        book.command("记住 偏好 称呼=老师", "qwen")
        book.command("记住 偏好 称呼=老师先生", "codex")
        self.assertEqual(len(book.notes()), 1)
        self.assertEqual(book.recall("你好", Settings())[0]["记录"], "老师先生")
        with self.assertRaises(ValueError):
            book.command("记住我的密码", "qwen")

    def test_active_project_file_and_state(self):
        watched = self.folder / "progress.txt"
        watched.write_text("模型已载入", "utf-8")
        note = book.save(book.Note("项目", "桌宠", "等待键鼠测试", watch=str(watched),
                                   stamp=watched.stat().st_mtime_ns, state="等待中"))
        now = int(time.time())
        self.assertIsNone(book.next_alert(now))
        watched.write_text("键鼠测试", "utf-8")
        os.utime(watched, (now+2, now+2))
        n, summary, stamp = book.next_alert(now)
        self.assertEqual(note.uid, n.uid)
        self.assertNotIn("progress", summary)
        book.delivered(n, stamp)
        self.assertIsNone(book.next_alert(now))
        active, _ = book.projects(Settings())
        self.assertNotIn("progress", json.dumps(active))
        self.assertIn("文件事件", book.projects(Settings(), n.uid)[0][0])
        book.command("项目 桌宠：已完成", "codex")
        self.assertEqual(book.projects(Settings()), ([], {"桌宠"}))
        self.assertFalse(book.recall("桌宠", Settings()))
        with self.assertRaises(ValueError):
            book.save(note)

    def test_both_backends_apply_memory_permissions(self):
        book.command("记住 偏好 称呼=老师", "qwen")
        draft = Draft("称呼怎么写", str(uuid4()), "一起去看展览吗？")
        for enabled in (True, False):
            settings = Settings(share_notes=enabled)
            qwen = dsh_payload(draft, settings)
            context = codex.conversation_context(draft.text, draft.bubble, [], settings)
            self.assertEqual(qwen["notes"], context["老师保存的记忆，仅作参考"])
            self.assertEqual(bool(qwen["notes"]), enabled)
            self.assertIn(draft.bubble, qwen["message"])
            self.assertEqual(context["日鞠刚说的内容"], draft.bubble)
        self.assertFalse(book.stats())

    def test_old_settings_keep_choices(self):
        path = Settings.path()
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(chat_model="codex", proactive=False, voice_volume=36)), "utf-8")
        saved = Settings.load()
        self.assertEqual(saved.proactive_channels, [])
        self.assertFalse(saved.codex_history or saved.dsh_history)
        saved.save()
        self.assertEqual(Settings.load().voice_volume, 36)
        self.assertEqual(Settings.load().chat_model, "codex")

    def test_due_once_expiration_and_edit(self):
        now = int(time.time())
        note = book.save(book.Note("约定", "晚间", "看展览", due=now+20, expires=now+60))
        self.assertIsNone(book.next_alert(now))
        self.assertIsNone(book.next_alert(now+60))
        actual, _, stamp = book.next_alert(now+20)
        self.assertEqual(note, actual)
        book.delivered(actual, stamp)
        self.assertIsNone(book.next_alert(now+30))

    def test_edit_dialog_saves(self):
        editor = NoteEditor(None, book.Note("项目", "桌宠", "调整坐姿"))
        editor.body.setPlainText("调整键鼠联动")
        editor.store()
        self.assertEqual(book.notes()[0].body, "调整键鼠联动")

    def test_sync_two_local_profiles(self):
        home = os.environ["LOCALAPPDATA"]
        first = Settings(codex_history=True, daily_limit=5)
        book.mark_settings()
        book.save(book.Note("项目", "项目管理", "修改提醒", watch=str(self.folder / "private-path")))
        book.sync(self.folder, first)
        shared = (self.folder / "Himari-notes.json").read_text("utf-8")
        self.assertNotIn("private-path", shared)
        self.assertNotIn("codex_history", shared)
        os.environ["LOCALAPPDATA"] = str(self.folder / "second")
        second = Settings()
        book.sync(self.folder, second)
        self.assertEqual(second.daily_limit, 5)
        self.assertFalse(second.codex_history)
        self.assertFalse(book.notes()[0].watch)
        book.remove(book.notes()[0].uid)
        book.sync(self.folder, second)
        os.environ["LOCALAPPDATA"] = home
        book.sync(self.folder, first)
        self.assertFalse(book.notes())

    def test_context_retains_dialogue_after_notices(self):
        codex.remember(codex.Reply("下午陪您。"), "那上午呢？", str(uuid4()), quote="今天的作战计划已经算好了。")
        for _ in range(50):
            codex.remember(codex.Reply("展览", subject=Subject.LIFE), channel=Channel.LEISURE)
        self.assertEqual(codex.unread_count(), 50)
        self.assertEqual(len(codex.history()), 48)
        dialog = codex.context_rows(codex.history(conversation=True))
        self.assertEqual(len(dialog), 2)
        self.assertIn("作战计划", dialog[0]["引用"])
        codex.mark_read()
        self.assertEqual(codex.unread_count(), 0)

    def test_scope_and_relevance(self):
        a = Topic("Codex", date.today().isoformat(), "调整渲染", ["读取模型"])
        b = replace(a, date=(date.today()-timedelta(days=31)).isoformat())
        self.assertEqual(len(relevant("渲染", [[a, b]])), 1)
        self.assertFalse(relevant("天气", [[a]]))
        settings = Settings(exclude_dirs=[str(self.folder / "private")], allow_projects=["桌宠"])
        self.assertFalse(accessible(settings, "桌宠", None))
        self.assertFalse(accessible(settings, "桌宠", str(self.folder / "private" / "nested")))
        self.assertFalse(accessible(settings, "电影", str(self.folder)))
        self.assertTrue(accessible(settings, "我的桌宠", str(self.folder)))
        self.assertEqual(memories("渲染", settings=settings), [])

    def test_quiet_and_load(self):
        self.assertEqual(quiet_command("我想安静一会儿"), 1800)
        self.assertEqual(quiet_command("暂停提醒15分钟"), 900)
        self.assertEqual(quiet_command("恢复提醒"), 0)
        self.assertIsNone(quiet_command("安静的地方在哪儿？"))
        activity = Activity()
        for i in range(10):
            activity.sample(.1, i)
        self.assertGreater(activity.busy_until, 10)
        activity.sample(620, 630)
        self.assertTrue(activity.sample(.5, 631))
        self.assertEqual(interval(Settings(), Channel.WORK, 4), 1800)

    def test_budget_atomic(self):
        start = time.monotonic()
        with ThreadPoolExecutor(4) as executor:
            requests = list(executor.map(lambda c: book.begin_request(c, 2), list(Channel)*4))
        keys = [key for key in requests if key is not None]
        self.assertEqual(len(keys), 2)
        self.assertIsNone(book.begin_request("工作", 0))
        self.assertIsNotNone(book.begin_request("Codex", None))
        for key in keys:
            book.finish_request(key, time.monotonic() - start, "成功")
        self.assertEqual(sum(count for _, _, count, _, _ in book.stats()), 2)

    def test_restore_draft_and_quiet(self):
        parent = QWidget()
        chat = HimariChat(parent, "codex", Settings())
        chat._input.setText("我想安静一会")
        chat._send()
        self.assertGreater(Settings.load().quiet_until, time.time())
        self.assertFalse(book.stats())
        chat._input.setText("还没有发出的消息")
        chat.close()
        other = HimariChat(parent, "qwen", Settings())
        self.assertFalse(other._input.text())
        restored = HimariChat(parent, "codex", Settings())
        self.assertEqual(restored._input.text(), "还没有发出的消息")
        parent.close()

    def test_offline_dsh_preserves_request_across_reopen(self):
        self.assertFalse(Path(os.environ["DSH_HOME"]).exists())
        parent = QWidget()
        chat = HimariChat(parent, "qwen", Settings())
        chat._input.setText("桃信草稿恢复检查")
        chat._send()
        first = chat._draft
        deadline = time.monotonic() + 8
        while chat._pending:
            self.assertLess(time.monotonic(), deadline)
            QTest.qWait(30)
        self.assertIn("DSH", chat._status.text())
        self.assertFalse(chat._input.isReadOnly())
        self.assertEqual(chat._input.text(), first.text)
        chat.close()
        restored = HimariChat(parent, "qwen", Settings())
        self.assertEqual(restored._draft, first)
        self.assertFalse(book.stats())
        restored.close()
        parent.close()

    def test_chat_at_negative_coordinates(self):
        parent = QWidget()
        chat = HimariChat(parent, "codex")
        for area in (QRect(-1536, -108, 1536, 790), QRect(0, 0, 1024, 575), QRect(1600, 0, 800, 398)):
            for corner in (area.topLeft(), area.bottomRight()):
                parent.move(corner)
                for expanded in (False, True):
                    chat._expanded = expanded
                    chat.place_in(area)
                    self.assertTrue(area.contains(chat.geometry()))
        chat.close()
        parent.close()
