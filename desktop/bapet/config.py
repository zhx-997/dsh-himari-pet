from __future__ import annotations

import json
import logging
import logging.handlers
import os
import re
import sys
import uuid
from dataclasses import asdict, dataclass, field, fields
from enum import StrEnum
from pathlib import Path

APP_NAME = "DSHHimariPet"
APP_DISPLAY_NAME = "明星日鞠EE"
APP_SLUG = "dsh-himari-pet"

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- paths


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    return Path(value) if value and os.path.isabs(value) else Path.home() / default


def config_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return _xdg("XDG_CONFIG_HOME", ".config") / APP_SLUG


def data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return _xdg("XDG_DATA_HOME", ".local/share") / APP_SLUG


def log_dir() -> Path:
    return data_dir() / "logs"


def resource_path(*parts: str) -> Path:
    """Path to a bundled resource (works from source and from a PyInstaller bundle)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath("resources", *parts)


# --------------------------------------------------------------------------- settings

MOVEMENT_MODES = ("float", "walk", "still")


@dataclass
class PetState:
    model: str
    x: float = -1.0
    y: float = -1.0
    size: float = 1.0
    still: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


class Channel(StrEnum):
    LEISURE = "生活与二次元"
    WORK = "工作"

    @property
    def seconds(self) -> int:
        return 300 if self == Channel.LEISURE else 450

    @property
    def period(self) -> str:
        minutes, seconds = divmod(self.seconds, 60)
        return f"{minutes} 分钟" if not seconds else f"{minutes} 分 {seconds} 秒"


class Subject(StrEnum):
    LIFE = "生活"
    ANIME = "二次元"
    WORK = "工作"

    @property
    def channel(self) -> Channel:
        return Channel.WORK if self == Subject.WORK else Channel.LEISURE


@dataclass
class Settings:
    version: int = 2
    codex_history: bool = False
    dsh_history: bool = False
    share_notes: bool = True
    allow_projects: list[str] = field(default_factory=list)
    exclude_dirs: list[str] = field(default_factory=list)
    codex_model: str = "gpt-6.3-astra"
    effort: str = "medium"
    background_effort: str = "low"
    daily_limit: int = 12
    leisure_seconds: int = 300
    work_seconds: int = 450
    quiet_until: float = 0
    reactions: bool = True
    studio_on_start: bool = False
    sync_folder: str = ""
    size: float = 1.0  # global size multiplier
    movement: str = "float"
    speed: float = 1.0
    fps: int = 30
    pitch_deg: float = 12.0
    outline: bool = True
    outline_width: float = 1.5
    always_on_top: bool = True
    voice_manifest: str | None = None
    voice_volume: int = 70
    voice_muted: bool = False
    pet_enabled: bool = True
    chat_model: str = "qwen"
    proactive_channels: list[Channel] = field(default_factory=lambda: list(Channel))
    pets: list[PetState] = field(default_factory=list)
    live_model: str = ""
    live_size: float = 1.5

    def sanitize(self) -> None:
        if self.version != 2:
            raise ValueError("请使用支持当前配置版本的程序")
        for flag in (self.codex_history, self.dsh_history, self.share_notes, self.reactions,
                     self.studio_on_start):
            if type(flag) is not bool:
                raise ValueError("无效的助手开关")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", self.codex_model):
            raise ValueError("请填写有效的 Codex 模型名")
        if {self.effort, self.background_effort} - {"low", "medium", "high", "xhigh"}:
            raise ValueError("推理档位无效")
        if type(self.daily_limit) is not int or not 0 <= self.daily_limit <= 200:
            raise ValueError("每天的主动请求上限应为 0 到 200")
        for seconds in (self.leisure_seconds, self.work_seconds):
            if type(seconds) is not int or not 180 <= seconds <= 86400:
                raise ValueError("提醒间隔应为 180 到 86400 秒")
        if not isinstance(self.quiet_until, (int, float)) or not 0 <= self.quiet_until <= 253402300799:
            raise ValueError("免打扰结束时间无效")
        for values in (self.allow_projects, self.exclude_dirs):
            if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
                raise ValueError("请每行填写一个项目或目录")
        if any(not Path(v).is_absolute() for v in self.exclude_dirs):
            raise ValueError("排除目录需要使用绝对路径")
        self.size = min(max(float(self.size), 0.3), 4.0)
        if self.movement not in MOVEMENT_MODES:
            self.movement = "float"
        self.speed = min(max(float(self.speed), 0.2), 4.0)
        self.fps = int(min(max(int(self.fps), 10), 120))
        self.pitch_deg = min(max(float(self.pitch_deg), -10.0), 45.0)
        self.outline_width = min(max(float(self.outline_width), 0.0), 6.0)
        if not isinstance(self.voice_manifest, str):
            self.voice_manifest = None
        self.voice_volume = min(max(self.voice_volume, 0), 100) if type(self.voice_volume) is int else 70
        self.voice_muted = self.voice_muted is True
        self.pet_enabled = self.pet_enabled is True
        if self.chat_model not in ("codex", "qwen"):
            raise ValueError("桃信模型应为 codex 或 qwen")
        selected = set(self.proactive_channels)
        if "二次元" in selected:
            selected.add(Channel.LEISURE)
        self.proactive_channels = [key for key in Channel if key in selected]
        if not isinstance(self.live_model, str):
            self.live_model = ""
        if type(self.live_size) not in (float, int) or not .3 <= self.live_size <= 4:
            self.live_size = 1.5
        for p in self.pets:
            p.size = min(max(float(p.size), 0.3), 4.0)

    # ---- persistence -------------------------------------------------------
    @staticmethod
    def path() -> Path:
        return config_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        path = cls.path()
        if not path.exists():
            return cls()
        raw = json.loads(path.read_text("utf-8"))
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in raw.items() if k in known and k != "pets"}
        if "proactive_channels" not in raw and raw.get("proactive") is False:
            values["proactive_channels"] = []
        settings = cls(**values)
        pet_fields = {f.name for f in fields(PetState)}
        for p in raw.get("pets", []):
            if isinstance(p, dict) and isinstance(p.get("model"), str):
                settings.pets.append(PetState(**{k: v for k, v in p.items() if k in pet_fields}))
        settings.sanitize()
        return settings

    def save(self) -> None:
        path = self.path()
        self.sanitize()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(path)


# --------------------------------------------------------------------------- logging


def setup_logging(debug: bool = False) -> Path:
    directory = log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    logfile = directory / "bapet.log"
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(logfile, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    if sys.stderr is not None:
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        sh.setLevel(logging.DEBUG if debug else logging.WARNING)
        root.addHandler(sh)
    return logfile
