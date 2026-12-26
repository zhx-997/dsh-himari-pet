import sqlite3
import unittest
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta

from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from bapet import himari_work
from bapet.config import Channel, Settings, Subject
from bapet.dialogue import DesktopNotice
from bapet.himari_codex import (DAILY, DISCOVERY, IDEAS, LIFE_CYCLE, MUSING, OFFER, Reply,
                               init_leisure, leisure_idea, next_subject, review_leisure)
from bapet.himari_memory import subject
from bapet.proactive import Outage


class DesktopNoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_topics(self):
        self.assertEqual(Counter(IDEAS), {MUSING: 9, DISCOVERY: 5, OFFER: 4, DAILY: 2})
        self.assertEqual(Counter(theme for theme, _ in LIFE_CYCLE), {"艺术":3, "文学":3, "电影":3, "日常":1})
        self.assertEqual(Channel.WORK.seconds, 450)
        self.assertEqual(Channel.LEISURE.seconds, 300)

    def test_unrelated_literature_advances_without_a_notice(self):
        # 用同一篇公开作品检查相关和无关的选题。
        work = Reply("《ヒマリの遺書》", "https://www.pixiv.net/novel/show.php?id=19354294")
        with closing(sqlite3.connect(":memory:")) as db:
            init_leisure(db)
            sent = 53
            self.assertEqual(LIFE_CYCLE[sent % len(LIFE_CYCLE)][0], "文学")
            self.assertEqual(leisure_idea(db, Subject.LIFE, sent), DISCOVERY)
            self.assertIsNone(review_leisure(db, work, Subject.LIFE, "文学",
                              [{"title": "桌宠动作", "messages": []}], [], searched=True))
            db.commit()
            self.assertEqual(leisure_idea(db, Subject.LIFE, sent), MUSING)
            self.assertEqual(leisure_idea(db, Subject.ANIME, sent), DISCOVERY)
            related = [{"title": "同人小说", "messages": [work.message]}]
            accepted = review_leisure(db, work, Subject.ANIME, "", related, [], searched=True)
            self.assertEqual(accepted, Reply(work.message, work.source, Subject.ANIME))
            self.assertEqual(leisure_idea(db, Subject.ANIME, sent), DISCOVERY)
            self.assertIsNone(review_leisure(db, work, Subject.ANIME, "", related,
                                             [work.message], searched=True))
            self.assertEqual(leisure_idea(db, Subject.ANIME, sent), MUSING)
            self.assertIsNone(review_leisure(db, work, Subject.ANIME, "", related, [], searched=False))
            self.assertEqual(leisure_idea(db, Subject.ANIME, sent), DAILY)

    def test_filtered_life_notices_do_not_stall_discovery(self):
        with closing(sqlite3.connect(":memory:")) as db:
            init_leisure(db)
            for idea in IDEAS * 2:
                self.assertEqual(leisure_idea(db, Subject.LIFE, 0), idea)
                self.assertIsNone(review_leisure(db, Reply("面包"), Subject.LIFE, "艺术",
                                                 [], [], searched=False))
                if idea == DISCOVERY:
                    self.assertNotEqual(leisure_idea(db, Subject.LIFE, 0), DISCOVERY)
            self.assertEqual(leisure_idea(db, Subject.LIFE, 0), MUSING)

    def test_transient_warning_recovers_per_channel(self):
        outage = Outage()
        for key in Channel:
            self.assertFalse(outage.record(key, True))
            self.assertFalse(outage.record(key, True))
        self.assertTrue(outage.record(Channel.WORK, True))
        self.assertFalse(outage.record(Channel.LEISURE, True))
        self.assertFalse(outage.record(Channel.WORK, False))
        self.assertFalse(outage.record(Channel.LEISURE, True))
        self.assertFalse(outage.record(Channel.LEISURE, False))
        self.assertFalse(outage.notified)
        self.assertEqual([outage.record(Channel.WORK, failed) for failed in
                          (True, False, True, True, True, True)], [False, False, False, False, True, False])

    def test_work_schedule_and_check_window(self):
        start = datetime.now().astimezone()
        checks = []
        with closing(sqlite3.connect(":memory:")) as db:
            himari_work.init_tables(db)
            for tick in range(54):
                now = start + timedelta(seconds=Channel.WORK.seconds * tick)
                purpose, since = himari_work.plan(db, now, "python.org")
                if tick == 1:
                    self.assertEqual(himari_work.plan(db, now)[0], himari_work.TASK)
                checks.append(purpose)
                if tick in (1, 3):
                    self.assertEqual(since, now.date() - timedelta(days=7))
                if tick in (49, 51):
                    earlier = now - timedelta(hours=6)
                    self.assertEqual(since, earlier.date() - timedelta(days=1))
                himari_work.checked(db, purpose, now)
                db.commit()
        self.assertEqual(checks[:6], ["当前任务", "站点公告", "论文", "国产模型", "当前任务", "研究团队"])
        self.assertEqual([i for i, kind in enumerate(checks) if kind == "站点公告"], [1, 49])
        self.assertEqual([i for i, kind in enumerate(checks) if kind == "国产模型"], [3, 51])

    def test_work_checks_require_relevant_searches(self):
        domain = himari_work.notice_domain("Python.org")
        query = ["site:python.org Python release notes"]
        self.assertTrue(himari_work.queried("站点公告", query, set(), domain))
        self.assertTrue(himari_work.queried("站点公告", [], {"https://docs.python.org/3/"}, domain))
        self.assertFalse(himari_work.queried("站点公告", query, set()))
        self.assertFalse(himari_work.queried("站点公告", [], {"https://pypi.org/"}, domain))
        with self.assertRaises(ValueError):
            himari_work.notice_domain("https://docs.python.org/3/")
        self.assertFalse(himari_work.queried("国产模型", query, set()))
        self.assertFalse(himari_work.queried("站点公告", [], set(), domain))

    def test_channel_subjects(self):
        for word in ("paper", "模型渲染", "科研论文", "实验", "日鞠插件的开发", "动捕的日鞠",
                     "工作流同步", "整理相册", "修复硬盘", "演讲稿", "GitHub"):
            self.assertEqual(subject(word), Subject.WORK)
        for word in ("咖啡", "看展览", "周末散步", "天气", "摄影", "旅行", "面包", "艺术", "文学", "电影", "诗集", "油画"):
            self.assertEqual(subject(word), Subject.LIFE)
        for word in ("二次元", "日鞠", "声优", "动画", "蔚蓝档案"):
            self.assertEqual(subject(word), Subject.ANIME)
        for word in ("主动消息", "思考档位", "提醒频率", "收到", "之类的", "日鞠 · 桃信"):
            self.assertIsNone(subject(word))

    def test_rotation_and_saved_choice(self):
        self.assertEqual(next_subject(Channel.LEISURE, []), Subject.LIFE)
        self.assertEqual(next_subject(Channel.LEISURE, ["二次元"]), Subject.LIFE)
        self.assertEqual(next_subject(Channel.LEISURE, ["生活", "二次元"]), Subject.LIFE)
        self.assertEqual(next_subject(Channel.LEISURE, ["生活", "生活"]), Subject.ANIME)
        self.assertEqual(next_subject(Channel.WORK, ["生活", "生活"]), Subject.WORK)
        for selected, expected in ((["二次元"], [Channel.LEISURE]), (["工作"], [Channel.WORK]), ([], [])):
            settings = Settings(proactive_channels=selected)
            settings.sanitize()
            self.assertEqual(settings.proactive_channels, expected)

    def test_read_and_reopen_at_screen_edges(self):
        line = "今天的作战计划已经算好了哦。老师，想看看日程表吗？下午那一整栏嘛，我写的是「陪日鞠」。"
        pet = QWidget()
        self.addCleanup(pet.close)
        notice = DesktopNotice(pet)
        self.addCleanup(notice.close)
        flags = notice.windowFlags()
        self.assertTrue(flags & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertFalse(flags & Qt.WindowType.WindowTransparentForInput)
        self.assertTrue(notice.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        for left in (-1024, 0):
            bounds = QRect(left, 0, 1024, 576)
            for x in (left, left + 875):
                for y in (0, 354):
                    pet.setGeometry(x, y, 149, 222)
                    notice.present(line, expand=True)
                    notice.place_in(bounds, bounds)
                    notice.show()
                    self.assertEqual(notice.text(), line)
                    self.assertTrue(bounds.contains(notice.geometry()))
                    self.assertFalse(pet.geometry().intersects(notice.geometry()))
                    self.assertGreaterEqual(notice.height(), notice.heightForWidth(notice.width()))
                    QTest.mouseClick(notice, Qt.MouseButton.RightButton)
                    notice.place_in(bounds, bounds)
                    self.assertFalse(notice.expanded)
                    self.assertFalse(notice._timer.isActive())
                    self.assertTrue(bounds.contains(notice.geometry()))
                    self.assertFalse(pet.geometry().intersects(notice.geometry()))
                    QTest.mouseClick(notice, Qt.MouseButton.LeftButton)
                    self.assertEqual(notice.text(), line)
                    self.assertEqual(notice._timer.interval(), 45000)
