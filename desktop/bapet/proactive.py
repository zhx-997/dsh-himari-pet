from __future__ import annotations

import ctypes
import logging
import re
import sys
import time
from collections import deque
from dataclasses import replace
from math import ceil
from queue import Empty, SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, QTimer

from . import himari_codex, notebook
from .config import Channel, Settings


log = logging.getLogger(__name__)
PREPARE_SECONDS = {Channel.LEISURE: 90, Channel.WORK: 165}


def quiet_command(text):
    match = re.fullmatch(r"(?:日鞠[，, ]*)?(?:我想|让我|请|先)?(?:安静|别打扰我|别打扰|免打扰|暂停提醒)\s*"
                         r"(?:一下|一会儿?|半小时|一小时|(\d{1,3})\s*(分钟|小时))?[吧啦。！! ]*", text)
    if match:
        if match[1]:
            return max(1, int(match[1])) * (3600 if match[2] == "小时" else 60)
        return 3600 if "一小时" in text else 1800
    if text.rstrip("。！! ") in ("恢复提醒", "取消免打扰", "可以打扰了"):
        return 0
    return None


class LastInput(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("tick", ctypes.c_uint32)]


def occupied():
    if sys.platform != "win32":
        return False
    state = ctypes.c_int()
    ctypes.oledll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    return state.value in (1, 2, 3, 4, 7)


class Activity:
    def __init__(self):
        self.recent = deque(maxlen=10)
        self.busy_until = 0.
        self.away = False

    def sample(self, idle, now):
        self.recent.append(idle < 1.)
        if sum(self.recent) >= 8:
            self.busy_until = now + 15
        returned = self.away and idle < 2
        self.away = idle >= 600
        return returned

    def poll(self, now):
        if sys.platform != "win32":
            return False
        row = LastInput(ctypes.sizeof(LastInput), 0)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(row)):
            raise ctypes.WinError()
        return self.sample(((ctypes.windll.kernel32.GetTickCount() - row.tick) & 0xffffffff) / 1000, now)


def interval(settings, channel, unread):
    seconds = settings.work_seconds if channel == Channel.WORK else settings.leisure_seconds
    return seconds * (1 if unread < 2 else 2 if unread < 4 else 4)


class Outage:
    def __init__(self):
        self.failed = {key: 0 for key in Channel}
        self.notified = False

    def record(self, channel: Channel, failed: bool) -> bool:
        if not failed:
            self.failed[channel] = 0
            if not any(self.failed.values()):
                self.notified = False
            return False
        self.failed[channel] += 1
        if self.notified or self.failed[channel] < 3:
            return False
        self.notified = True
        return True


def _prepare(channel: Channel, results: SimpleQueue, cancel: Event, settings: Settings, project: str) -> None:
    try:
        results.put(himari_codex.answer("", "", cancel, channel=channel, settings=settings, priority=project))
    except himari_codex.BudgetReached:
        results.put(None)
    except InterruptedError:
        if not cancel.is_set():
            raise
    except himari_codex.TemporaryFailure as error:
        results.put(error)
    except Exception as error:
        results.put(himari_codex.describe_error(error))


class Feed(QObject):
    def __init__(self, owner: Proactive, channel: Channel):
        super().__init__(owner)
        self.owner = owner
        self.channel = channel
        self.interval = channel.seconds
        self.project = ""
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.prepare)
        self.cancel = Event()
        self.results = SimpleQueue()
        self.deadline = 0.0

    def stop(self):
        self.project = ""
        self.cancel.set()
        self.timer.stop()
        self.results = SimpleQueue()
        self.deadline = 0.0

    def schedule(self, start: float):
        self.stop()
        self.interval = interval(self.owner.pet.controller.settings, self.channel, himari_codex.unread_count())
        self.deadline = start + self.interval
        delay = self.deadline - time.monotonic() - PREPARE_SECONDS[self.channel]
        self.timer.start(max(0, ceil(delay * 1000)))

    def prepare(self):
        if not self.owner.pet.isVisible():
            self.owner.stop()
            return
        if self.channel not in self.owner.enabled():
            self.stop()
            return
        if not self.deadline or time.monotonic() >= self.deadline + 300:
            return
        self.timer.stop()
        settings = self.owner.pet.controller.settings
        if self.owner.blocked() or self.owner.pet.chat_busy():
            self.deadline = time.monotonic() + PREPARE_SECONDS[self.channel] + 30
            self.timer.start(30000)
            self.owner._wake()
            return
        used = sum(count for category, count, *_ in notebook.stats() if category in list(Channel))
        if used >= settings.daily_limit:
            self.schedule(time.monotonic())
            self.owner._wake()
            return
        self.cancel = Event()
        Thread(target=_prepare, args=(self.channel, self.results, self.cancel, replace(settings), self.project),
               daemon=True).start()


class Proactive(QObject):
    def __init__(self, pet):
        super().__init__(pet)
        self.pet = pet
        self.outage = Outage()
        self.feeds = {key: Feed(self, key) for key in Channel}
        self.delivery = QTimer(self)
        self.delivery.setSingleShot(True)
        self.delivery.setTimerType(Qt.TimerType.PreciseTimer)
        self.delivery.timeout.connect(self.deliver)
        self.activity = Activity()
        self.local = QTimer(self)
        self.local.setInterval(1000)
        self.local.timeout.connect(self.check_local)
        self.next_check = 0.

    def blocked(self):
        return (self.pet.controller.settings.quiet_until > time.time() or self.activity.away
                or self.activity.busy_until > time.monotonic() or self.pet.controller.paused or occupied())

    def check_local(self):
        if self.pet.lm is None or not self.pet.isVisible() or self.pet.controller.live:
            self.local.stop()
            return
        now = time.monotonic()
        if self.activity.poll(now) and not self.blocked():
            self.pet.express("问候", 1)
        if now < self.next_check or self.blocked() or not self.pet.ready_for_message():
            return
        self.next_check = now + 15
        event = notebook.next_alert(int(time.time()))
        if event:
            note, message, stamp = event
            self.pet.announce(message, local=True)
            notebook.delivered(note, stamp)
            settings = self.pet.controller.settings
            if (stamp != note.stamp and Channel.WORK in self.enabled()
                    and settings.share_notes and notebook.allowed(note.title, settings)):
                feed = self.feeds[Channel.WORK]
                if feed.timer.isActive() and feed.deadline > now + 60:
                    feed.deadline = now + 60
                    feed.project = note.uid
                    feed.prepare()
                    self._wake()

    def enabled(self):
        settings = self.pet.controller.settings
        if self.pet.lm is None or self.pet.controller.live or settings.chat_model != "codex":
            return []
        return settings.proactive_channels

    def stop(self):
        self.local.stop()
        for feed in self.feeds.values():
            feed.stop()
        self.outage = Outage()
        self.delivery.stop()
        self.pet.clear_notice()

    def restart(self):
        self.stop()
        self.sync()

    def sync(self):
        selected = self.enabled()
        if not selected:
            self.stop()
        if self.pet.lm is not None and not self.pet.controller.live and self.pet.isVisible():
            self.local.start()
        if not selected:
            return
        now = time.monotonic()
        for channel, feed in self.feeds.items():
            if channel not in selected:
                feed.stop()
                self.outage.record(channel, False)
            elif not feed.deadline:
                feed.schedule(now)
        pending = himari_codex.unread(selected)
        if not pending:
            self.pet.clear_notice()
        elif pending != self.pet._notice.message:
            self.pet.announce(pending, expand=False)
        self._wake()

    def _wake(self, retry_ms=0):
        deadline = min(feed.deadline for feed in self.feeds.values() if feed.deadline)
        self.delivery.start(max(retry_ms, ceil((deadline - time.monotonic()) * 1000)))

    def deliver(self):
        selected = self.enabled()
        if not selected or not self.pet.isVisible():
            self.stop()
            return
        now = time.monotonic()
        # 同时到点先展示已备好的工作消息，另一个气泡等前一个收起。
        due = [feed for key, feed in self.feeds.items() if key in selected and 0 < feed.deadline <= now]
        for feed in sorted(due, key=lambda f: (f.deadline, f.channel != Channel.WORK)):
            if now - feed.deadline >= 300:
                feed.schedule(now)
                continue
            if self.blocked() or not self.pet.ready_for_message():
                self._wake(1000)
                return
            try:
                result = feed.results.get_nowait()
            except Empty:
                continue
            feed.schedule(feed.deadline if now - feed.deadline < 10 else now)
            temporary = isinstance(result, himari_codex.TemporaryFailure)
            warn = self.outage.record(feed.channel, temporary)
            if temporary:
                log.warning("跳过本轮主动消息 类别=%s 连续失败=%d 原因=%s",
                            feed.channel, self.outage.failed[feed.channel], result)
                if warn:
                    self.pet.controller.report_assistant_error(
                        f"{feed.channel}消息连续三次未收到完整回复。日鞠会按原定时间继续尝试。")
                continue
            if result is None:
                continue
            if isinstance(result, str):
                self.pet.controller.report_assistant_error(result)
                continue
            try:
                himari_codex.remember(result, channel=feed.channel)
            except Exception as error:
                self.pet.controller.report_assistant_error(himari_codex.describe_error(error))
                self.stop()
                return
            self.pet.announce(himari_codex.notice_text(result.message, result.subject))
            self.pet.express(result.emotion, result.intensity)
            if himari_codex.unread_count() >= 2:
                feed.schedule(now)
            break
        self._wake(500)
