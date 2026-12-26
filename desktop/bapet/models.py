from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import moderngl
from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage

from . import gltf
from .renderer import GpuModel, Renderer, decode_textures

log = logging.getLogger(__name__)

IDLE_ANIMS = ("Cafe_Idle", "Formation_Idle", "Normal_Idle", "Stand_Idle", "Idle")
WALK_ANIMS = ("Cafe_Walk", "Move_Ing", "Walk")
REACT_ANIMS = ("Cafe_Reaction", "Normal_Callsign", "Victory_Start", "Public01")
PICKUP_ANIMS = ("Formation_Pickup", "Vital_Panic", "Cafe_Reaction")


def decode_image(data: bytes, mime: str) -> tuple[int, int, bytes] | None:
    image = QImage.fromData(data)
    if image.isNull():
        return None
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = image.width(), image.height()
    return width, height, bytes(image.constBits())[:width * height * 4]


@dataclass
class LoadedModel:
    model: gltf.Model
    gpu: GpuModel
    idle: int | None
    walk: int | None
    react: int | None
    pickup: int | None
    bounds: dict[int, tuple[float, float, float]] = field(default_factory=dict)

    def anim_bounds(self, index: int | None) -> tuple[float, float, float]:
        key = -1 if index is None else index
        if key not in self.bounds:
            samples = self.model.rest_pose() if index is None else self.model.bake(index)
            self.bounds[key] = self.model.animation_bounds(samples)
        return self.bounds[key]


@dataclass
class ParsedModel:
    model: gltf.Model
    textures: list
    animations: tuple[int | None, ...]
    bounds: dict[int, tuple[float, float, float]]


def parse_model(path: Path) -> ParsedModel:
    model = gltf.load_file(str(path))
    idle = model.find_animation(*IDLE_ANIMS)
    if idle is None and model.animations:
        idle = 0
    animations = (idle, model.find_animation(*WALK_ANIMS), model.find_animation(*REACT_ANIMS),
                  model.find_animation(*PICKUP_ANIMS))
    bounds = {-1: model.animation_bounds(model.rest_pose())}
    for index in set(animations) - {None}:
        bounds[index] = model.animation_bounds(model.bake(index))
    return ParsedModel(model, decode_textures(model, decode_image), animations, bounds)


class ModelManager(QObject):
    ready = Signal(str)
    error = Signal(str, str)
    _parsed = Signal(str, object, str)

    def __init__(self, renderer: Renderer) -> None:
        super().__init__()
        self.renderer = renderer
        self._loaded: dict[str, LoadedModel] = {}
        self._wanted: set[str] = set()
        self._pending: set[str] = set()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="model")
        self._parsed.connect(self._finish, Qt.ConnectionType.QueuedConnection)

    def get(self, path: str) -> LoadedModel | None:
        return self._loaded.get(path)

    def acquire(self, path: str) -> LoadedModel | None:
        self._wanted.add(path)
        if path in self._loaded:
            return self._loaded[path]
        self.retry(path)
        return None

    def release(self, path: str) -> None:
        self._wanted.discard(path)
        loaded = self._loaded.pop(path, None)
        if loaded is not None:
            loaded.gpu.release()

    def retry(self, path: str) -> None:
        if path not in self._wanted or path in self._pending or path in self._loaded:
            return
        self._pending.add(path)

        def publish_result(finished: Future[ParsedModel]) -> None:
            if finished.cancelled():
                return
            try:
                parsed = finished.result()
            except Exception as error:
                log.exception("unable to parse local model")
                self._parsed.emit(path, None, str(error))
            else:
                self._parsed.emit(path, parsed, "")

        self._pool.submit(parse_model, Path(path)).add_done_callback(publish_result)

    @Slot(str, object, str)
    def _finish(self, path: str, parsed: ParsedModel | None, error: str) -> None:
        self._pending.discard(path)
        if path not in self._wanted:
            return
        if parsed is None:
            self.error.emit(path, error or "模型文件无法读取。")
            return
        try:
            gpu = self.renderer.upload(parsed.model, parsed.textures)
        except (moderngl.Error, OSError, ValueError, RuntimeError) as error:
            log.exception("unable to upload local model")
            self.error.emit(path, str(error))
            return
        self._loaded[path] = LoadedModel(parsed.model, gpu, *parsed.animations, parsed.bounds)
        self.ready.emit(path)

    def shutdown(self) -> None:
        for path in tuple(self._wanted):
            self.release(path)
        self._pool.shutdown(wait=False, cancel_futures=True)
