from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from pathlib import Path

from PySide6.QtCore import QLockFile, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import QActionGroup, QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMenu, QMessageBox, QStyle, QSystemTrayIcon

from . import __version__
from .config import APP_DISPLAY_NAME, APP_NAME, APP_SLUG, Channel, PetState, Settings, config_dir, setup_logging
from .dialogue import choose_game_dialogue, install_banks
from .himari_voice import VoicePack, VoicePlayer
from .models import ModelManager
from .gestures import CLIP_GROUPS, GESTURES
from .live import LivePet
from .pet import Pet
from .portrait import PortraitPet, choose_preview, load_portrait
from .renderer import Renderer, RendererError


log = logging.getLogger(__name__)


class Controller:
    def __init__(self, app: QApplication, settings: Settings, renderer: Renderer) -> None:
        self.app = app
        self.settings = settings
        self.renderer = renderer
        self.manager = ModelManager(renderer)
        self.manager.ready.connect(self._model_ready)
        self.manager.error.connect(self._model_failed)
        self.pet: Pet | None = None
        self.live = False
        self.paused = False
        self._last_tick = time.monotonic()
        self._closed = False
        self.timer = QTimer(interval=int(1000 / settings.fps))
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._save_timer = QTimer(interval=400, singleShot=True)
        self._save_timer.timeout.connect(self.save)
        self.tray: QSystemTrayIcon | None = None
        self.voice = VoicePlayer(settings.voice_volume, settings.voice_muted, app)
        self.voice.failed.connect(self._report_voice_error)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app.windowIcon(), app)
            self.tray.setToolTip(APP_DISPLAY_NAME)
            self.tray_menu = QMenu()
            self._fill_menu(self.tray_menu)
            self.tray.setContextMenu(self.tray_menu)
            self.tray.show()
        if settings.voice_manifest:
            try:
                self.voice.set_pack(VoicePack.load(Path(settings.voice_manifest)))
            except (OSError, ValueError) as error:
                self._report_voice_error(str(error))
        app.aboutToQuit.connect(self.shutdown)

    def preview(self, requested_model: Path | None = None) -> None:
        folder = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
        path = requested_model or choose_preview(self.pet, folder, self.settings.live_model)
        if path is not None:
            self.set_model(path, live=True, preview=True)
        elif self.pet is None:
            QTimer.singleShot(0, self.app.quit)

    def restore(self, requested_model: Path | None, live: bool = False) -> None:
        state = self.settings.pets[0] if self.settings.pets else None
        if live:
            path = requested_model or (Path(self.settings.live_model) if self.settings.live_model else None)
            if path is not None and path.is_file():
                self.set_model(path, live=True)
            elif path is None and state and Path(state.model).is_file():
                self.set_model(Path(state.model), live=True)
            else:
                self.choose_model(live=True)
            return
        if isinstance(self.pet, LivePet):
            self.pet.camera_enabled = False
            self.pet.stop_camera()
        if requested_model is not None:
            self.set_model(requested_model, state)
        elif state is not None and Path(state.model).is_file():
            self.set_model(Path(state.model), state)
        else:
            if self.pet is None:
                QTimer.singleShot(0, self.choose_model)
            else:
                self.choose_model()

    def choose_model(self, *, live: bool = False) -> None:
        state = self.settings.pets[0] if self.settings.pets else None
        directory = str(Path(state.model).parent) if state else ""
        if live and self.settings.live_model:
            directory = str(Path(self.settings.live_model).parent)
        title = "选择直播立绘或模型" if live else "选择桌宠 GLB"
        types = "立绘或模型 (*.png *.glb)" if live else "GLB 模型 (*.glb)"
        selected, _ = QFileDialog.getOpenFileName(None, title, directory, types)
        if selected:
            self.set_model(Path(selected), state, live=live)
        elif self.pet is None and self.tray is None:
            QTimer.singleShot(0, self.app.quit)

    def set_model(self, file: Path, state: PetState | None = None, *, live: bool = False,
                  preview: bool = False) -> None:
        file = file.expanduser().resolve(strict=True)
        is_png = live and file.suffix.lower() == ".png"
        if not file.is_file() or (file.suffix.lower() != ".glb" and not is_png):
            raise ValueError("请选择一个本地 GLB 文件。")
        if is_png:
            try:
                source = load_portrait(file)
            except ValueError as error:
                QMessageBox.warning(self.pet, "无法加载立绘", str(error))
                if self.pet is None and self.tray is None:
                    QTimer.singleShot(0, self.app.quit)
                return
        enable_camera = not preview and (not isinstance(self.pet, LivePet) or self.pet.camera_enabled)
        path = str(file)
        if self.pet is not None and (self.live != live or is_png or isinstance(self.pet, PortraitPet)):
            self.pet.snapshot_position()
            self.pet.release_model()
            self.pet.close()
            self.pet = None
        self.live = live
        if live:
            self.settings.live_model = path
            self.voice.stop()
        if self.tray:
            self.tray.setToolTip("直播模式 · 等待模型" if live else APP_DISPLAY_NAME)
        if self.pet is None:
            if live:
                state = PetState(model=path, size=self.settings.live_size, still=True)
                self.pet = PortraitPet(self, state, source) if is_png else LivePet(self, state)
                self.pet.camera_enabled = enable_camera
            else:
                state = state or PetState(model=path, size=0.75)
                self.settings.pets = [state]
                self.pet = Pet(self, state)
            self.pet.show()
        if is_png:
            if enable_camera:
                self.pet.start_camera()
            else:
                self.pet.stop_camera()
        else:
            self.pet.set_model(path)
        self.schedule_save()

    def _model_ready(self, file: str) -> None:
        model = self.manager.get(file)
        if model is not None and self.pet is not None and self.pet.state.model == file:
            self.pet.on_model_ready(model)

    def _model_failed(self, file: str, reason: str) -> None:
        if self.pet is not None and self.pet.state.model == file:
            self.pet.on_model_error(reason)
        if self.tray is not None:
            self.tray.showMessage(APP_DISPLAY_NAME, reason, QSystemTrayIcon.MessageIcon.Warning)

    def _tick(self) -> None:
        now = time.monotonic()
        delta = min(now - self._last_tick, 0.1)
        self._last_tick = now
        if self.pet is not None and self.pet.isVisible():
            if QApplication.screenAt(self.pet.anchor.toPoint()) is None:
                area = QApplication.primaryScreen().availableGeometry()
                self.pet.anchor = QPointF(area.center())
            self.pet.tick(delta)

    def _fill_menu(self, menu: QMenu) -> None:
        modes = QActionGroup(menu)
        desktop = menu.addAction("桌宠模式")
        live = menu.addAction("直播模式（开启摄像头）")
        for action in (desktop, live):
            action.setCheckable(True)
            modes.addAction(action)
        desktop.triggered.connect(lambda: self.restore(None) if self.live or self.pet is None else None)
        live.triggered.connect(self._activate_live)
        menu.addAction("预览立绘（不开摄像头）", lambda: self.preview())
        status = menu.addAction("")
        status.setEnabled(False)
        camera = menu.addAction("")
        camera.triggered.connect(self._toggle_camera)
        privacy = menu.addAction("查看 Windows 相机权限…")
        privacy.triggered.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:privacy-webcam")))
        calibrate = menu.addAction("重新校准正面")
        calibrate.triggered.connect(self._calibrate)
        demo = menu.addAction("动作演示（关闭摄像头）")
        demo.setCheckable(True)
        demo.triggered.connect(self._demo)
        menu.addSeparator()
        model = menu.addAction("选择桌宠 GLB…", lambda: self.choose_model(live=self.live))
        lines = menu.addAction("导入日鞠台词…", choose_game_dialogue)
        voice = menu.addMenu("日鞠语音")
        self._fill_voice_menu(voice)
        self._fill_assistant_menu(menu.addMenu("桃信模型"))
        pause = menu.addAction("暂停移动")
        pause.setCheckable(True)
        pause.setChecked(self.paused)
        pause.toggled.connect(self._pause)

        def refresh():
            active = isinstance(self.pet, LivePet)
            desktop.setChecked(not active)
            live.setChecked(active and self.pet.tracker is not None)
            pause.setChecked(self.paused)
            for action in (lines, voice.menuAction(), pause):
                action.setVisible(not active)
            model.setText("选择直播立绘或模型…" if active else "选择桌宠 GLB…")
            status.setVisible(active)
            camera.setVisible(active)
            privacy.setVisible(active and sys.platform == "win32" and self.pet.tracker is None)
            calibrate.setVisible(active and self.pet.tracker is not None)
            demo.setVisible(bool(getattr(self.pet, "rig", None)))
            demo.setChecked(bool(getattr(self.pet, "demo", False)))
            if active:
                status.setText(self.pet.camera_status)
                camera.setEnabled(self.pet.can_track)
                camera.setText("关闭摄像头" if self.pet.tracker else "开启摄像头")
        menu.aboutToShow.connect(refresh)
        refresh()
        menu.addSeparator()
        menu.addAction("退出", self.app.quit)

    def _activate_live(self) -> None:
        if isinstance(self.pet, LivePet):
            self.pet.start_camera()
        else:
            self.restore(None, live=True)

    def _toggle_camera(self) -> None:
        if isinstance(self.pet, LivePet):
            if self.pet.tracker:
                self.pet.camera_enabled = False
                self.pet.stop_camera()
            else:
                self.pet.start_camera()

    def _calibrate(self) -> None:
        if isinstance(self.pet, LivePet):
            self.pet.follow.neutral = None
            self.pet.follow.angles.fill(0.)
            if getattr(self.pet, "rig", None) is not None:
                self.pet.expression.recenter()

    def _demo(self) -> None:
        if isinstance(self.pet, PortraitPet) and self.pet.rig:
            self.pet.set_demo(not self.pet.demo)

    def _fill_assistant_menu(self, menu: QMenu) -> None:
        group = QActionGroup(menu)
        codex = menu.addAction("Codex")
        codex.setToolTip("使用本机 Codex 账号和额度。跨会话读取可在记忆与设置中授权。")
        qwen = menu.addAction("千问 · DSH")
        for action, model in ((codex, "codex"), (qwen, "qwen")):
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda checked, key=model: self._select_chat(key))
        menu.addSeparator()
        menu.setToolTipsVisible(True)
        channels = {}
        for channel in Channel:
            action = menu.addAction(str(channel))
            description = ("分享艺术、文学、电影和二次元话题" if channel == Channel.LEISURE else
                           "结合近期任务查资料、给建议，留意自选站点公告和国产模型更新。有新发现才提醒")
            action.setToolTip(f"仅 Codex 档启用，{description}")
            action.setCheckable(True)
            action.triggered.connect(lambda checked, key=channel: self._set_proactive(key, checked))
            channels[channel] = action
        menu.addSeparator()
        menu.addAction("记忆与设置…", self.open_preferences)

        def refresh():
            active = self.settings.chat_model == "codex"
            codex.setText(f"Codex · {self.settings.codex_model}（{self.settings.effort}）")
            codex.setChecked(active)
            qwen.setChecked(not active)
            for channel, action in channels.items():
                seconds = self.settings.work_seconds if channel == Channel.WORK else self.settings.leisure_seconds
                action.setText(f"{channel} · 常规间隔 {seconds//60} 分 {seconds%60:02} 秒")
                action.setEnabled(active)
                action.setChecked(active and channel in self.settings.proactive_channels)
        menu.aboutToShow.connect(refresh)
        refresh()

    def open_preferences(self):
        from .preferences import Preferences
        panel = getattr(self, "panel", None)
        dialog = Preferences(self, panel if panel and panel.isVisible() else None)
        dialog.exec()
        dialog.deleteLater()

    def _select_chat(self, model: str) -> None:
        if model == self.settings.chat_model:
            return
        self.settings.chat_model = model
        pet = self.pet or getattr(self, "_parked_pet", None)
        if isinstance(pet, Pet):
            pet.switch_chat()
        self.schedule_save()

    def _set_proactive(self, channel: Channel, enabled: bool) -> None:
        selected = set(self.settings.proactive_channels)
        if enabled:
            selected.add(channel)
        else:
            selected.discard(channel)
        self.settings.proactive_channels = [key for key in Channel if key in selected]
        if isinstance(self.pet, Pet):
            self.pet.proactive.sync()
        self.schedule_save()

    def report_assistant_error(self, message: str) -> None:
        if self.tray is not None:
            self.tray.showMessage("日鞠 · 主动消息", message, QSystemTrayIcon.MessageIcon.Warning)

    def _fill_voice_menu(self, menu: QMenu) -> None:
        menu.addAction("选择语音包…", self._choose_voice_pack)
        mute = menu.addAction("静音")
        mute.setCheckable(True)
        mute.triggered.connect(self._set_voice_muted)
        volume = menu.addAction("调整音量…", self._choose_voice_volume)

        def update() -> None:
            configured = self.voice.pack is not None
            mute.setEnabled(configured)
            mute.setChecked(self.settings.voice_muted)
            volume.setEnabled(configured)

        menu.aboutToShow.connect(update)

    def _choose_voice_pack(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(self.pet, "选择日鞠语音包", "", "语音包 (*.json)")
        if not selected:
            return
        try:
            path = Path(selected).resolve(strict=True)
            pack = VoicePack.load(path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.pet, "语音包无法加载", str(error))
            return
        self.voice.set_pack(pack)
        self.settings.voice_manifest = str(path)
        self.schedule_save()

    def _set_voice_muted(self, muted: bool) -> None:
        self.voice.set_muted(muted)
        self.settings.voice_muted = muted
        self.schedule_save()

    def _choose_voice_volume(self) -> None:
        volume, accepted = QInputDialog.getInt(self.pet, "日鞠语音音量", "音量（0–100）",
                                               self.settings.voice_volume, 0, 100, 5)
        if accepted:
            self.voice.set_volume(volume)
            self.settings.voice_volume = volume
            self.schedule_save()

    def _report_voice_error(self, message: str) -> None:
        log.warning("语音播放失败 %s", message)
        if self.tray is not None:
            self.tray.showMessage("日鞠语音", message, QSystemTrayIcon.MessageIcon.Warning)

    def _pause(self, paused: bool) -> None:
        self.paused = paused

    @staticmethod
    def _animation_menu(menu: QMenu, pet: Pet) -> None:
        names = pet.lm.model.animation_names
        grouped = set()
        if pet.gestures is not None:
            for key in pet.gestures.actions:
                action = menu.addAction(GESTURES[key][0])
                action.triggered.connect(lambda _checked=False, k=key: pet.play_gesture(k))
            menu.addSeparator()
            for title, labels in CLIP_GROUPS.items():
                clips = [(i, name) for i, name in enumerate(names) if name in labels]
                if clips:
                    group = menu.addMenu(title)
                    group.setToolTipsVisible(True)
                    for index, name in clips:
                        action = group.addAction(labels[name])
                        action.setToolTip(name)
                        action.triggered.connect(lambda _checked=False, i=index: pet.play_named(i))
                        grouped.add(index)
        for index, name in enumerate(names):
            if index not in grouped:
                action = menu.addAction(name.replace("_", " "))
                action.triggered.connect(lambda _checked=False, i=index: pet.play_named(i))

    def show_pet_menu(self, pet: Pet, position: QPoint) -> None:
        menu = QMenu()
        if pet.error:
            menu.addAction("重试载入", lambda: self.manager.retry(pet.state.model))
        if not self.live and pet.lm is not None and pet.lm.model.animations:
            self._animation_menu(menu.addMenu("播放动作"), pet)
        sizes = menu.addMenu("大小")
        group = QActionGroup(sizes)
        for size in ((.75, 1., 1.25, 1.5, 2., 2.5, 3.) if self.live else (.5, .6, .75, .9, 1., 1.25, 1.5)):
            action = sizes.addAction(f"{size:.0%}")
            action.setCheckable(True)
            action.setChecked(abs(pet.state.size - size) < 0.001)
            action.triggered.connect(lambda _checked, value=size: self._set_size(pet, value))
            group.addAction(action)
        menu.addSeparator()
        self._fill_menu(menu)
        menu.exec(position)

    def _set_size(self, pet: Pet, size: float) -> None:
        pet.state.size = size
        if self.live:
            self.settings.live_size = size
        self.schedule_save()

    def schedule_save(self) -> None:
        self._save_timer.start()

    def save(self) -> None:
        if self.pet is not None:
            self.pet.snapshot_position()
        self.settings.save()

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._save_timer.stop()
        self.timer.stop()
        self.voice.stop()
        self.save()
        for pet in (self.pet, getattr(self, "_parked_pet", None)):
            if pet is not None:
                for chat in pet._chats.values():
                    chat.deactivate()
        if self.pet is not None:
            self.pet.release_model()
            self.pet.close()
        self.manager.shutdown()
        self.renderer.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_DISPLAY_NAME)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--model", type=Path, help="GLB 模型或直播 PNG 立绘")
    parser.add_argument("--mode", choices=("app", "pet", "live", "preview", "demo"),
                        help="主窗口、桌宠、直播、立绘预览或动作演示")
    parser.add_argument("--check-live", action="store_true", help="离线自检面捕和渲染，不打开摄像头")
    parser.add_argument("--check-assistant", action="store_true", help="离线检查桃信、记忆索引和语义模型")
    parser.add_argument("--debug", action="store_true", help="记录详细日志")
    args = parser.parse_args(argv)
    if args.check_assistant:
        import json
        import numpy as np
        from . import notebook
        from .config import resource_path
        from .himari_codex import history
        Settings.load()
        for filename in ("himari-reply.json", "himari-work.json"):
            if json.loads(resource_path(filename).read_text("utf-8"))["type"] != "object":
                raise ValueError(filename)
        history(conversation=True)
        notebook.notes()
        vectors = notebook.encode(["桃信", "项目进度"])
        if vectors.shape != (2, 512) or not np.isfinite(vectors).all():
            raise ValueError("检索模型输出异常")
        return 0
    if args.mode is None:
        args.mode = "app" if sys.platform == "win32" and not args.model and not args.check_live else "pet"
    if args.model:
        args.model = args.model.expanduser().resolve()
        formats = {"app": (".glb",), "pet": (".glb",), "live": (".glb", ".png"),
                   "preview": (".png",), "demo": (".png",)}
        if args.model.suffix.lower() not in formats[args.mode] or not args.model.is_file():
            parser.error("请指定当前模式支持的本地文件 " + " / ".join(formats[args.mode]))

    if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("QT_QPA_PLATFORM"):
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    config = config_dir()
    config.mkdir(parents=True, exist_ok=True)
    logfile = setup_logging(args.debug)
    if args.mode == "app":
        if not getattr(sys, "frozen", False):
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from .studio import DesktopController, configure_desktop, show_running_window
        configure_desktop()
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_DISPLAY_NAME if args.mode == "app" else APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_SLUG)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon))

    if args.check_live:
        from .live_camera import detector_path
        from .face_pose import Landmarks, REST
        from .himari_rig import HimariRig, matches
        from PySide6.QtGui import QImage
        import subprocess
        try:
            result = subprocess.run([str(detector_path())], input=bytes(320*240),
                                    capture_output=True, timeout=8, check=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.stdout.splitlines() != [b"ready", b"0 0 0 0"]:
                raise RuntimeError("FaceBox protocol")
            blank = QImage(320, 240, QImage.Format.Format_RGB888)
            blank.fill(0)
            Landmarks().infer(blank, (40, 40, 160, 160))
            if args.model:
                if not matches(args.model):
                    raise ValueError("unrecognized portrait")
                renderer = Renderer()
                rig = HimariRig(renderer.ctx, load_portrait(args.model))
                out = rig.draw((320, 380), REST)
                if out.pixelColor(160, 160).alpha() < 150:
                    raise RuntimeError("empty portrait")
                rig.close()
                renderer.release()
            log.info("Offline live check passed")
            return 0
        except Exception:
            log.exception("Offline live check failed")
            return 3

    lock = QLockFile(str(config / "instance.lock"))
    if not lock.tryLock(0):
        if args.mode == "app" and show_running_window(config):
            return 0
        QMessageBox.information(None, APP_DISPLAY_NAME, "日鞠已在运行，请从托盘打开。")
        return 1
    install_banks(config)

    try:
        renderer = Renderer()
    except RendererError as error:
        QMessageBox.critical(None, APP_DISPLAY_NAME, f"桌宠需要 OpenGL 3.3。\n{error}\n\n日志 {logfile}")
        return 2
    if args.mode == "app":
        controller = DesktopController(app, Settings.load(), renderer, args.model)
    else:
        controller = Controller(app, Settings.load(), renderer)
        if args.mode in ("preview", "demo"):
            controller.preview(args.model)
            if args.mode == "demo":
                controller._demo()
        else:
            controller.restore(args.model, live=args.mode == "live")
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: app.quit())
    wake = QTimer(interval=250)
    wake.timeout.connect(lambda: None)
    wake.start()
    return app.exec()
