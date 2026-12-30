import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtMultimedia import QAudioBufferOutput
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QPushButton

from bapet.config import Channel, Settings, Subject, config_dir
from bapet.dialogue import install_banks
from bapet.gestures import GESTURES
from bapet.himari_codex import REQUEST_SECONDS, history, notice_text, unread
from bapet.proactive import PREPARE_SECONDS
from bapet.renderer import Renderer
from bapet.studio import DesktopController, configure_desktop


def until(condition, timeout=40):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            raise TimeoutError(condition.__code__.co_firstlineno)
        QApplication.processEvents()
        time.sleep(.025)


def check_animations(controller, pet):
    animations = QMenu()
    controller._animation_menu(animations, pet)
    labels = {action.text(): action for action in animations.actions()}
    for key, (label, duration) in GESTURES.items():
        labels[label].trigger()
        assert pet.gestures.action == key
        pet.gestures.elapsed = duration / 2
        pet._render()
        assert pet.current_pose is not None
    clips = [action for group in animations.actions() if group.menu() for action in group.menu().actions()]
    assert sorted(a.toolTip() for a in clips) == sorted(pet.lm.model.animation_names)
    for action in clips:
        action.trigger()
        assert pet.lm.model.animations[pet.anim].name == action.toolTip()
    pet._go_idle()
    print(f"动作菜单通过，{len(GESTURES)} 个待机动作和 {len(clips)} 个原始片段", flush=True)


def check(controller):
    panel = controller.panel
    pet = controller.pet
    until(lambda: pet.lm and pet._image is not None)
    check_animations(controller, pet)
    menu = panel.model_button.menu()
    codex, qwen, _, leisure_item, work_item, _, preferences = menu.actions()
    assert preferences.text() == "记忆与设置…"
    task = pet.proactive
    leisure, work = task.feeds[Channel.LEISURE], task.feeds[Channel.WORK]
    assert not task.delivery.isActive() and not leisure_item.isEnabled() and not work_item.isEnabled()
    codex.trigger()
    menu.popup(panel.model_button.mapToGlobal(panel.model_button.rect().bottomLeft()))
    menu.hide()
    assert leisure_item.isChecked() and work_item.isChecked()
    assert leisure.interval == 300 and work.interval == 450
    assert work.deadline - leisure.deadline == 150
    for feed in (leisure, work):
        assert feed.timer.isActive()
        assert abs(feed.timer.interval() - (feed.interval - PREPARE_SECONDS[feed.channel]) * 1000) < 1000
    assert 299000 <= task.delivery.interval() <= 300000
    hold = work.deadline
    leisure_item.trigger()
    assert not leisure.timer.isActive() and work.deadline == hold
    controller.save()
    assert Settings.load().proactive_channels == [Channel.WORK]
    leisure_item.trigger()
    assert leisure.timer.isActive() and work.deadline == hold
    qwen.trigger()
    assert not any(f.timer.isActive() for f in task.feeds.values()) and not task.delivery.isActive()
    codex.trigger()
    controller.save()
    assert Settings.load().chat_model == "codex"
    assert Settings.load().proactive_channels == list(Channel)
    print("生活与二次元 5 分钟、工作 7 分 30 秒、独立开关、切换千问和设置保存通过", flush=True)

    output = QAudioBufferOutput(controller.voice)
    frames = []
    controller.voice.player.setAudioOutput(None)
    controller.voice.player.setAudioBufferOutput(output)
    output.audioBufferReceived.connect(lambda frame: frames.append(frame.frameCount()))
    QTest.mouseClick(pet, Qt.MouseButton.LeftButton)
    until(lambda: any(frames))
    assert Path(controller.voice.player.source().toLocalFile()).samefile(controller.voice.pack.clips[pet._bubble.text()])
    until(lambda: not pet._bubble.isVisible() and not controller.voice.player.isPlaying())
    controller.voice.stop()
    frames.clear()
    print("单击台词的真实音频解码通过", flush=True)

    # 提前请求真实内容，让两个计时器在同一时刻到期，等待第一条气泡自行收起。
    for feed in (work, leisure):
        feed.prepare()
        until(lambda: not feed.results.empty(), REQUEST_SECONDS[feed.channel] + 30)
    until(pet.ready_for_message)
    first = time.monotonic()
    work.deadline = leisure.deadline = first
    task.deliver()
    notice = pet._notice
    assert len(history()) == 1 and history()[0]["channel"] == Channel.WORK
    assert work.deadline == first + 450 and leisure.deadline == first
    assert notice.isVisible() and notice.expanded and notice.text() == unread()
    assert notice.text().startswith("【工作】")
    summary = notice.text().removeprefix("【工作】")
    assert history()[0]["text"].startswith(summary + "\n\n")
    assert history()[0]["text"].count("\n\n") >= 2
    print("工作摘要、桃信依据和下一步均已保存，有原文链接", bool(history()[0]["source"]), flush=True)
    assert notice._timer.interval() == 45_000
    assert not notice.geometry().intersects(pet.geometry()) and not pet._bubble.isVisible()
    assert notice.height() >= notice.heightForWidth(notice.width())
    assert not notice.isActiveWindow() and pet._chat is None
    start = time.monotonic()
    until(lambda: notice.text().startswith("【生活】"), 65)
    assert time.monotonic() - start >= 44.8
    assert leisure.deadline == first + 300
    assert history()[-1]["channel"] == Subject.LIFE and not history()[-1]["source"]
    line = notice_text(history()[-1]["text"], Subject.LIFE)
    assert line == notice.text() == unread() and notice.expanded
    QTest.mouseClick(notice, Qt.MouseButton.RightButton)
    until(lambda: not notice.expanded and notice.width() == 40)
    assert notice.isVisible() and not notice.text()
    print("同一时刻到期的工作和生活消息依次展示，间隔至少 45 秒，下一轮按原定时刻计时", flush=True)
    qwen.trigger()
    assert not notice.isVisible() and not task.delivery.isActive()
    codex.trigger()
    assert notice.isVisible() and not notice.expanded and unread() == line
    QTest.mouseClick(notice, Qt.MouseButton.LeftButton)
    until(lambda: notice.expanded and notice.width() > 40)
    assert notice.text() == line and unread() == line
    assert not frames and controller.voice.player.source().isEmpty()
    QTest.mouseClick(notice, Qt.MouseButton.LeftButton)
    chat = pet._chat
    until(lambda: not chat._pending)
    assert chat.model == "codex" and not chat._bubble and chat._messages == history()
    assert not notice.isVisible() and not unread()
    assert any(b.text().startswith("查看来源") for b in chat.findChildren(QPushButton)) == bool(history()[0]["source"])
    chat._input.setText("你刚刚怎么会想到这个的？")
    chat._send_button.click()
    until(lambda: not chat._pending, REQUEST_SECONDS[None] + 30)
    assert len(chat._messages) == 4, chat._status.text()
    assert chat._messages[-1]["role"] == "assistant" and not chat._input.text()
    assert not frames and controller.voice.player.source().isEmpty()
    print("信封恢复、展开、打开桃信、中等推理接话、全程静音通过", flush=True)
    chat._input.setText(summary)
    chat.close()
    qwen.trigger()
    assert pet._chat is None and not any(f.timer.isActive() for f in task.feeds.values()) and not task.delivery.isActive()
    codex.trigger()
    panel.chat_button.click()
    until(lambda: not chat._pending)
    assert pet._chat is chat and chat._input.text() == summary
    panel.pet_button.click()
    assert controller.pet is None and not any(f.timer.isActive() for f in task.feeds.values()) and not task.delivery.isActive()
    print("模型切换保留独立草稿，关闭桌宠停止定时器", flush=True)


def run_window():
    logging.getLogger("bapet.himari_codex").setLevel(logging.INFO)
    logging.getLogger("bapet.himari_codex").addHandler(logging.StreamHandler())
    configure_desktop()
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    config_dir().mkdir(parents=True)
    install_banks(config_dir())
    controller = DesktopController(app, Settings(), Renderer(), port=0)
    try:
        check(controller)
    finally:
        controller.shutdown()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        scratch = Path(sys.argv[1]).resolve(strict=True)
        if scratch.parent != Path(os.environ["HIMARI_TEST_SCRATCH"]).resolve() or any(scratch.iterdir()):
            raise ValueError("请使用独立的空测试目录")
        os.environ.update(APPDATA=str(scratch), LOCALAPPDATA=str(scratch))
        run_window()
    else:
        # 等整个 Qt WebEngine 进程退出，结束对面捕设置的写入，再清理临时目录。
        with TemporaryDirectory(dir=os.environ["HIMARI_TEST_SCRATCH"]) as scratch:
            subprocess.run([sys.executable, "-B", __file__, scratch], check=True)
