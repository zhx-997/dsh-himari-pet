from __future__ import annotations

import logging
import time
from math import ceil
from queue import Empty, SimpleQueue
from threading import Event, Thread

from PySide6.QtCore import QObject, Qt, QTimer

from . import himari_codex
from .config import Channel


log = logging.getLogger(__name__)
PREPARE_SECONDS = {Channel.LEISURE: 90, Channel.WORK: 165}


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


def _prepare(channel: Channel, results: SimpleQueue, cancel: Event) -> None:
    try:
        results.put(himari_codex.answer("", "", cancel, channel=channel))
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
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.prepare)
        self.cancel = Event()
        self.results = SimpleQueue()
        self.deadline = 0.0

    def stop(self):
        self.cancel.set()
        self.timer.stop()
        self.results = SimpleQueue()
        self.deadline = 0.0

    def schedule(self, start: float):
        self.stop()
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
        self.cancel = Event()
        Thread(target=_prepare, args=(self.channel, self.results, self.cancel), daemon=True).start()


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

    def enabled(self):
        settings = self.pet.controller.settings
        if self.pet.lm is None or self.pet.controller.live or settings.chat_model != "codex":
            return []
        return settings.proactive_channels

    def stop(self):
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
            if not self.pet.ready_for_message():
                self._wake(1000)
                return
            try:
                result = feed.results.get_nowait()
            except Empty:
                continue
            # 从计划时间计下一轮，排队等待不会使两个周期逐渐错开。
            feed.schedule(feed.deadline)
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
            break
        self._wake(500)
