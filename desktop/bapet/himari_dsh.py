from __future__ import annotations

import ctypes
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from time import monotonic, sleep


_STARTUP_LIMIT = 85
_startup_lock = Lock()
_background_process: subprocess.Popen[bytes] | None = None


class DshUnavailable(Exception):
    pass


def _connect_bridge(bridge_file: Path) -> tuple[http.client.HTTPConnection, str] | None:
    try:
        metadata = bridge_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    bridge = json.loads(metadata)
    if not isinstance(bridge, dict):
        raise ValueError("invalid bridge metadata")
    port, token = bridge["port"], bridge["token"]
    if type(port) is not int or not 0 < port < 65536 or not isinstance(token, str) or not token:
        raise ValueError("invalid bridge metadata")

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.connect()
    except (ConnectionRefusedError, TimeoutError):
        connection.close()
        return None
    connection.sock.settimeout(112)
    return connection, token


def _start_background(dsh_home: Path) -> None:
    global _background_process

    profile = dsh_home / "profiles" / "himari"
    installed_plugin = profile / "node_modules" / "@dsh-local" / "himari-pet-bridge" / "index.mjs"
    if not (profile / "cordis.patch.yml").is_file() or not installed_plugin.is_file():
        raise DshUnavailable("这台电脑还没有配置日鞠的 DSH 后台连接")
    registered = dsh_home / "himari-pet" / "executable.json"
    if registered.is_file():
        executable = Path(json.loads(registered.read_text("utf-8"))["executable"])
    else:
        executable = dsh_home / "desktop-app" / "0.2.2-rc.1" / "DeepSeek Harness.exe"
    if not executable.is_absolute() or executable.name.lower() != "deepseek harness.exe":
        raise DshUnavailable("请重新登记 DSH 程序位置")
    archive = executable.parent / "resources" / "app.asar"
    if not executable.is_file() or not archive.is_file():
        raise DshUnavailable("找不到已配置的 DSH 版本，无法启动日鞠的后台连接")
    entry = archive / "dsh" / "node_modules" / "@deepseek-ai" / "dsh-desktop-host" / "lib" / "cli.js"

    environment = os.environ.copy()
    if environment.pop("_BAPET_DSH_PORTABLE", None) == "1":
        # 桌面启动器将便携数据写在桌宠旁边，DSH 仍使用原来的用户配置。
        for key in ("APPDATA", "LOCALAPPDATA", "TEMP", "TMP"):
            original = environment.pop("_BAPET_DSH_ORIGINAL_" + key, None)
            if original is None:
                environment.pop(key, None)
            else:
                environment[key] = original
    environment["ELECTRON_RUN_AS_NODE"] = "1"
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE

    # 打包后的桌宠与系统安装的 DSH 各自使用自己的 DLL 搜索路径。
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        for name in ("PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            if name in environment:
                paths = environment[name].split(os.pathsep)
                environment[name] = os.pathsep.join(
                    path for path in paths if not Path(path.strip('"')).is_relative_to(bundle)
                )
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        set_dll_directory = kernel32.SetDllDirectoryW
        set_dll_directory.argtypes = [ctypes.c_wchar_p]
        if not set_dll_directory(None):
            raise ctypes.WinError(ctypes.get_last_error())
    try:
        _background_process = subprocess.Popen(
            [str(executable), "--expose-internals", str(entry), "--profile", "himari",
             "--host", "127.0.0.1", "--port", "0", "--no-open"],
            cwd=profile, env=environment, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    finally:
        if bundle and not set_dll_directory(bundle):
            raise ctypes.WinError(ctypes.get_last_error())


def connect_dsh() -> tuple[http.client.HTTPConnection, str]:
    dsh_home = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh")
    bridge_file = dsh_home / "himari-pet" / "bridge.json"
    with _startup_lock:
        connected = _connect_bridge(bridge_file)
        if connected is not None:
            return connected
        if sys.platform != "win32":
            raise DshUnavailable("请启动已配置的日鞠 DSH 后台连接")
        if _background_process is None or _background_process.poll() is not None:
            _start_background(dsh_home)
        process = _background_process
        assert process is not None

        deadline = monotonic() + _STARTUP_LIMIT
        while monotonic() < deadline:
            connected = _connect_bridge(bridge_file)
            if connected is not None:
                return connected
            if process.poll() is not None:
                raise DshUnavailable("日鞠的 DSH 后台连接没有启动，请检查已配置的日鞠工作区")
            sleep(0.35)
        raise DshUnavailable("DSH 后台连接启动超时，消息还在输入框里")
