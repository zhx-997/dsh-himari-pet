from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEnginePermission, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QMenu, QMessageBox, QPushButton,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from HimariLive import start as live
from .app import Controller
from .config import APP_DISPLAY_NAME, Settings, config_dir, data_dir
from .dialogue import choose_game_dialogue
from .himari_voice import VoicePack
from .renderer import Renderer


log = logging.getLogger(__name__)
STUDIO_PORT = 19484


def configure_desktop():
    # 主窗口最小化时，面捕仍需按时向独立悬浮窗提交画面。
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
        flags + " --disable-background-timer-throttling --disable-renderer-backgrounding"
        " --disable-backgrounding-occluded-windows"
    )
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)


def socket_name(config: Path):
    return "HimariEE-" + hashlib.sha256(str(config).encode()).hexdigest()[:16]


def show_running_window(config: Path):
    socket = QLocalSocket()
    socket.connectToServer(socket_name(config))
    if not socket.waitForConnected(1000):
        return False
    socket.disconnectFromServer()
    return True


class StudioPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, is_main_frame):
        return is_main_frame and url.toString() == live.HOME + "/?app=1"

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == self.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            log.error("面捕界面 %s %s %s", source, line, message)


class StudioWindow(QWidget):
    action = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setMinimumSize(852, 540)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1100, area.width()-54), min(805, area.height()-72))
        self.move(area.center()-self.rect().center())
        self.setObjectName("studio")
        self.setStyleSheet("""
            #studio { background:#0d0e16; }
            QLabel { color:#adaec8; font:13px 'Microsoft YaHei UI'; }
            #title { color:#f5f2ff; font:bold 20px 'Microsoft YaHei UI'; }
            QPushButton { background:#242638; color:#e3e1f6; border:1px solid #403f57;
                border-radius:9px; padding:8px 16px; font:13px 'Microsoft YaHei UI'; }
            QPushButton:hover { background:#383854; }
            #pet { color:#122b2a; background:#95ead6; font-weight:bold; border-color:#95ead6; }
            #pet:hover { background:#b8faea; }
            #pet:checked { background:#1d3737; color:#98f0d8; border-color:#37625f; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QHBoxLayout()
        bar.setContentsMargins(25, 12, 25, 12)
        bar.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(40, 40))
        bar.addWidget(logo)
        title = QLabel(APP_DISPLAY_NAME)
        title.setObjectName("title")
        bar.addWidget(title)
        bar.addSpacing(10)
        bar.addWidget(QLabel("面捕仅在本机运行"))
        bar.addStretch()
        self.pet_button = QPushButton("开启桌宠")
        self.pet_button.setObjectName("pet")
        self.pet_button.setCheckable(True)
        self.pet_button.setToolTip("左键拖动桌宠，单击听台词，双击打开桃信")
        bar.addWidget(self.pet_button)
        self.chat_button = QPushButton("桃信")
        self.chat_button.setToolTip("打开桌宠和桃信对话")
        bar.addWidget(self.chat_button)
        self.model_button = QPushButton("桃信模型")
        bar.addWidget(self.model_button)
        self.voice_button = QPushButton("语音")
        bar.addWidget(self.voice_button)
        if QSystemTrayIcon.isSystemTrayAvailable():
            hide = QPushButton("收起到托盘")
            hide.clicked.connect(self.hide)
            bar.addWidget(hide)
        quit_button = QPushButton("退出应用")
        quit_button.clicked.connect(self.close)
        bar.addWidget(quit_button)
        layout.addLayout(bar)
        self.view = self.page = self.profile = None
        self.home = QWidget()
        column = QVBoxLayout(self.home)
        column.setSpacing(15)
        column.setContentsMargins(40, 36, 40, 36)
        heading = QLabel("日鞠的桌面")
        heading.setStyleSheet("font-size:25px; font-weight:bold; color:#f6eff6;")
        column.addWidget(heading)
        column.addWidget(QLabel("单击听台词，双击打开桃信。拖动可以调整桌宠的位置。"))
        self.home_settings = QPushButton("记忆与项目    ·    查看约定、更新进度、设置免打扰")
        self.launch = QPushButton("直播工作台    ·    键鼠联动、面部捕捉与 OBS 透明输出")
        for entry in (self.home_settings, self.launch):
            entry.setMinimumHeight(58)
            entry.setStyleSheet("text-align:left; padding-left:20px; font-size:15px;")
            column.addWidget(entry)
        self.launch.clicked.connect(self.load_studio)
        column.addWidget(QLabel("打开工作台后再加载直播模型。摄像头需要单独授权。"))
        layout.addWidget(self.home, 1, Qt.AlignmentFlag.AlignCenter)

    def load_studio(self):
        if self.view is not None:
            return
        self.home.hide()
        self.view = QWebEngineView(self)
        self.profile = QWebEngineProfile("HimariEE", self)
        self.profile.setPersistentStoragePath(str(data_dir() / "面捕设置"))
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        self.profile.setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.AskEveryTime)
        self.page = StudioPage(self.profile, self.view)
        self.page.setBackgroundColor(QColor("#0d0e16"))
        self.page.permissionRequested.connect(self._permission)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.layout().addWidget(self.view, 1)
        self.view.loadFinished.connect(self._loaded)
        self.view.load(QUrl(live.HOME + "/?app=1"))

    def _permission(self, permission):
        if (permission.origin().toString().rstrip("/") != live.HOME or
                permission.permissionType() != QWebEnginePermission.PermissionType.MediaVideoCapture):
            permission.deny()
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle(APP_DISPLAY_NAME)
        dialog.setText("允许本次面捕使用摄像头吗？")
        dialog.setInformativeText("图像仅用于本机表情识别。关闭面捕后会停止采集。")
        allow = dialog.addButton("允许本次", QMessageBox.ButtonRole.AcceptRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if permission.isValid():
            if dialog.clickedButton() == allow:
                permission.grant()
            else:
                permission.deny()

    def _loaded(self, ok):
        if not ok:
            QMessageBox.warning(self, APP_DISPLAY_NAME, "面捕界面加载失败，请检查程序目录内的模型和组件。")

    def bring_forward(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        event.accept()
        QApplication.quit()


class DesktopController(Controller):
    def __init__(self, app: QApplication, settings: Settings, renderer: Renderer, model: Path | None = None,
                 *, port: int = STUDIO_PORT):
        self.model = model
        self._parked_pet = None
        app.setWindowIcon(QIcon(str(live.ROOT / "assets/Himari.png")))
        self.panel = StudioWindow()
        self.listener = QLocalServer(self.panel)
        self.listener.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.listener.newConnection.connect(self._reopen)
        if not self.listener.listen(socket_name(config_dir())):
            raise RuntimeError(self.listener.errorString())
        self.server = live.LiveServer((live.HOST, port), live.Handler)
        live.ADDR = f"{live.HOST}:{self.server.server_port}"
        live.HOME = "http://" + live.ADDR
        self.panel.action.connect(self._action, Qt.ConnectionType.QueuedConnection)
        live.overlay.app_action = self.panel.action.emit
        live.overlay.title = APP_DISPLAY_NAME + " · 面捕"
        self.service = threading.Thread(target=self.server.serve_forever, args=(.1,), daemon=True)
        self.service.start()
        super().__init__(app, settings, renderer)
        bundled_voice = live.ROOT.parent / "voice-packs/himari-cn/日鞠语音包.json"
        if not settings.voice_manifest and bundled_voice.is_file():
            self.voice.set_pack(VoicePack.load(bundled_voice))
        self.timer.stop()
        self.panel.pet_button.clicked.connect(self.toggle_pet)
        self.panel.chat_button.clicked.connect(self.open_chat)
        self.panel.home_settings.clicked.connect(self.open_preferences)
        chat_menu = QMenu(self.panel.model_button)
        self._fill_assistant_menu(chat_menu)
        self.panel.model_button.setMenu(chat_menu)
        voice_menu = QMenu(self.panel.voice_button)
        self._fill_voice_menu(voice_menu)
        self.panel.voice_button.setMenu(voice_menu)
        if self.tray:
            self.tray.activated.connect(self._tray_activated)
        self.panel.show()
        if settings.studio_on_start:
            self.panel.load_studio()
        if settings.pet_enabled or self.model is not None:
            self.toggle_pet()

    def _reopen(self):
        while self.listener.hasPendingConnections():
            self.listener.nextPendingConnection().deleteLater()
        self.panel.bring_forward()

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.panel.bring_forward()

    def _action(self, name):
        if name == "panel":
            self.panel.bring_forward()
        elif name == "close":
            live.overlay.dismiss()
            if self.panel.page is not None:
                self.panel.page.runJavaScript("window.himariDesktop?.stop()")
        elif name == "quit":
            self.app.quit()

    def _sync_pet(self):
        active = self.pet is not None
        self.settings.pet_enabled = active
        self.panel.pet_button.setChecked(active)
        self.panel.pet_button.setText("关闭桌宠" if active else "开启桌宠")
        if active:
            self.timer.start()
        else:
            self.timer.stop()

    def toggle_pet(self):
        if self.pet is None:
            saved = self.settings.pets[0] if self.settings.pets else None
            path = self.model
            if path is None and saved and Path(saved.model).is_file():
                path = Path(saved.model)
            self.set_model(path or live.ROOT / "assets/Himari.glb", saved)
            self.model = None
            return
        self.voice.stop()
        # 保留桃信窗口和未发送的输入，停掉主动消息、绘制和播音。
        self.pet.suspend()
        self._parked_pet = self.pet
        self.pet = None
        self._sync_pet()
        self.schedule_save()

    def set_model(self, file, state=None, **kwargs):
        if self._parked_pet is not None:
            self.pet = self._parked_pet
            self._parked_pet = None
            self.pet.show()
        super().set_model(file, state, **kwargs)
        self._sync_pet()

    def open_chat(self):
        if self.pet is None:
            self.toggle_pet()
        self.pet.open_chat()

    def _set_pet_still(self, checked):
        self.pet.state.still = checked
        self.schedule_save()

    def _fill_menu(self, menu: QMenu):
        menu.addAction("打开主窗口", self.panel.bring_forward)
        pet = menu.addAction("开启桌宠", self.toggle_pet)
        menu.addAction("打开桃信", self.open_chat)
        self._fill_assistant_menu(menu.addMenu("桃信模型"))
        menu.addAction("关闭面捕和悬浮窗", lambda: self._action("close"))
        menu.addSeparator()
        pause = menu.addAction("暂停桌宠移动")
        pause.setCheckable(True)
        pause.triggered.connect(self._set_pet_still)
        menu.addAction("选择桌宠 GLB…", lambda: self.choose_model())
        menu.addAction("导入日鞠台词…", choose_game_dialogue)
        self._fill_voice_menu(menu.addMenu("日鞠语音"))
        menu.addSeparator()
        menu.addAction("退出应用", self.app.quit)

        def refresh():
            pet.setText("关闭桌宠" if self.pet else "开启桌宠")
            pause.setEnabled(self.pet is not None)
            pause.setChecked(self.pet is not None and self.pet.state.still)
        menu.aboutToShow.connect(refresh)

    def shutdown(self):
        if self._closed:
            return
        self.listener.close()
        if self.tray:
            self.tray.hide()
        self.panel.hide()
        if self.panel.view is not None:
            self.panel.view.stop()
            self.panel.view.deleteLater()
            self.panel.profile.deleteLater()
        self.server.shutdown()
        self.server.server_close()
        self.service.join()
        live.overlay.close()
        super().shutdown()
