import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QUrl
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView

from bapet import notebook
from bapet.config import Channel, Settings, config_dir
from bapet.dialogue import install_banks
from bapet.preferences import Preferences
from bapet.renderer import Renderer
from bapet.studio import DesktopController, configure_desktop, live


class BackgroundWindows(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Polish and isinstance(obj, QWidget) and obj.isWindow():
            obj.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            obj.setWindowOpacity(0)
            obj.setWindowFlag(Qt.WindowType.WindowDoesNotAcceptFocus)
        return False


def until(condition, limit=35):
    end = time.monotonic() + limit
    while not condition():
        if time.monotonic() > end:
            raise TimeoutError(condition.__code__.co_firstlineno)
        QApplication.processEvents()
        time.sleep(.02)


def verify(controller):
    panel, pet = controller.panel, controller.pet
    assert panel.view is None
    until(lambda: pet.lm is not None and pet._image is not None)
    assert pet._buffer[:, :, 3].any()
    print("GLB 已渲染，工作台未加载", flush=True)
    pref = Preferences(controller)
    pref.fields["daily_limit"].setValue(0)
    pref.fields["work_seconds"].setValue(900)
    pref.apply()
    pref.deleteLater()
    assert Settings.load().daily_limit == 0
    controller._select_chat("codex")
    assert pet.proactive.feeds[Channel.WORK].interval == 900
    pet.open_chat()
    chat = pet._chat
    until(lambda: not chat._pending)
    chat._input.setText("记住 偏好 称呼=老师")
    chat._send()
    assert notebook.notes()[0].body == "老师"
    chat._input.setText("我想安静一会")
    chat._send()
    assert controller.settings.quiet_until > time.time()
    for feed in pet.proactive.feeds.values():
        feed.prepare()
        assert feed.timer.isActive() and feed.results.empty()
    until(lambda: pet.gestures.action == "tuck")
    pet._render()
    assert pet._buffer[:, :, 3].any()
    assert not notebook.stats()
    chat._input.setText("保存草稿")
    chat.close()
    controller.toggle_pet()
    assert controller.pet is None and not pet.proactive.local.isActive()
    controller.toggle_pet()
    until(lambda: pet.lm is not None)
    assert pet._chat._input.text() == "保存草稿" and pet.proactive.local.isActive()
    print("设置、保存记忆、免打扰、裹毯动作和停用恢复均通过", flush=True)
    panel.launch.click()
    assert panel.view is not None
    until(lambda: panel.page.title().startswith("日鞠"))

    def ready():
        result = []
        panel.page.runJavaScript(
            "document.getElementById('test')?.disabled === false && document.getElementById('camera').srcObject === null",
            0, result.append)
        until(lambda: result)
        return result[0]
    until(ready)
    panel.hide()
    obs = QWebEngineView()
    obs.setPage(QWebEnginePage(panel.profile, obs))
    obs.resize(900, 900)
    obs.show()
    obs.load(QUrl(live.HOME + "/obs"))
    try:
        until(lambda: live.clients > 0)
        until(lambda: live.current and time.monotonic() - live.updated < 1)
        until(lambda: "FPS" in obs.title() and "· 0 FPS" not in obs.title())
        initial = live.sequence
        until(lambda: live.sequence > initial + 40, limit=20)
        assert live.clients == 1 and time.monotonic() - live.updated < 1
    finally:
        print("工作台与 OBS 透明输出", obs.title(), live.clients, live.sequence, flush=True)
        obs.close()
        obs.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def main():
    with TemporaryDirectory(dir=os.environ["HIMARI_TEST_SCRATCH"]) as folder:
        for name in ("APPDATA", "LOCALAPPDATA", "CODEX_HOME", "DSH_HOME"):
            os.environ[name] = str(Path(folder) / name)
        configure_desktop()
        app = QApplication([])
        background = BackgroundWindows(app)
        app.installEventFilter(background)
        app.setQuitOnLastWindowClosed(False)
        config_dir().mkdir(parents=True)
        install_banks(config_dir())
        controller = DesktopController(app, Settings(), Renderer(), port=0)
        try:
            verify(controller)
        finally:
            controller.shutdown()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not controller.service.is_alive()


if __name__ == "__main__":
    main()
