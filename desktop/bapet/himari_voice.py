from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QBuffer, QIODevice, QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from .lines import spoken_text

_AUDIO_SUFFIXES = {".wav", ".mp3", ".ogg", ".flac"}
_WAV_TYPES = {b"audio/wav", b"audio/wave", b"audio/x-wav"}


@dataclass(frozen=True)
class VoicePack:
    clips: dict[str, Path]
    endpoint: str | None

    @classmethod
    def load(cls, path: Path) -> VoicePack:
        content = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(content, dict) or content.keys() - {"clips", "endpoint"}:
            raise ValueError("语音包应为包含 clips 或 endpoint 的 JSON 对象。")
        clips = content.get("clips", {})
        if not isinstance(clips, dict):
            raise ValueError("语音包的 clips 应按台词列出音频文件。")
        directory = path.resolve().parent
        files: dict[str, Path] = {}
        for line, filename in clips.items():
            if not line.strip() or not isinstance(filename, str) or not filename.strip():
                raise ValueError("语音包的台词和音频文件名不能为空。")
            relative = Path(filename)
            audio = (directory / relative).resolve()
            if (relative.is_absolute() or not audio.is_relative_to(directory)
                    or audio.suffix.lower() not in _AUDIO_SUFFIXES):
                raise ValueError("音频必须是语音包文件夹内的 WAV、MP3、OGG 或 FLAC 文件。")
            if not audio.is_file():
                raise ValueError(f"找不到语音包内的音频文件 {filename}。")
            if line.strip() in files:
                raise ValueError("语音包包含重复的台词。")
            files[line.strip()] = audio
        endpoint = content.get("endpoint")
        if endpoint is not None:
            if not isinstance(endpoint, str):
                raise ValueError("语音包的 endpoint 应为本机 HTTP 地址。")
            address = urlsplit(endpoint)
            if (address.scheme != "http" or address.hostname not in {"127.0.0.1", "::1"}
                    or address.username is not None or address.query or address.fragment or address.port is None):
                raise ValueError("语音模型地址只接受带端口的 127.0.0.1 或 ::1 HTTP 地址。")
        if not files and endpoint is None:
            raise ValueError("语音包中至少需要一条录音或一个本地语音模型地址。")
        return cls(files, endpoint)

    def covers(self, line: str) -> bool:
        spoken = spoken_text(line)
        return line.strip() in self.clips or (bool(spoken) and (spoken in self.clips or self.endpoint is not None))


class VoicePlayer(QObject):
    failed = Signal(str)
    pack_changed = Signal()

    def __init__(self, volume: int, muted: bool, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pack: VoicePack | None = None
        self.output = QAudioOutput(self)
        self.output.setVolume(volume / 100)
        self.output.setMuted(muted)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.output)
        self.player.errorOccurred.connect(lambda error, message: self.failed.emit(message))
        self._network = QNetworkAccessManager(self)
        self._network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self._network.setTransferTimeout(20000)
        self._pending: QNetworkReply | None = None
        self._buffer: QBuffer | None = None

    def set_pack(self, pack: VoicePack) -> None:
        self.stop()
        self.pack = pack
        self.pack_changed.emit()

    def can_say(self, line: str) -> bool:
        return self.pack is not None and self.pack.covers(line)

    def set_muted(self, muted: bool) -> None:
        self.output.setMuted(muted)
        if muted:
            self.stop()

    def set_volume(self, volume: int) -> None:
        self.output.setVolume(volume / 100)
        if volume == 0:
            self.stop()

    def stop(self) -> None:
        pending, self._pending = self._pending, None
        if pending is not None:
            pending.abort()
        self.player.stop()
        self.player.setSource(QUrl())
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None

    def say(self, line: str) -> None:
        line = line.strip()
        pack = self.pack
        if pack is None or not pack.covers(line) or self.output.isMuted() or self.output.volume() <= 0:
            return
        self.stop()
        spoken = spoken_text(line)
        clip = pack.clips.get(line) or pack.clips.get(spoken)
        if clip is not None:
            self.player.setSource(QUrl.fromLocalFile(str(clip)))
            self.player.play()
            return

        request = QNetworkRequest(QUrl(pack.endpoint))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        payload = json.dumps({"text": spoken}, ensure_ascii=False).encode("utf-8")
        reply = self._network.post(request, payload)
        self._pending = reply
        reply.finished.connect(lambda: self._finish(reply))

    def _finish(self, reply: QNetworkReply) -> None:
        reply.deleteLater()
        if reply is not self._pending:
            return
        self._pending = None
        if (reply.error() != QNetworkReply.NetworkError.NoError
                or reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute) != 200):
            self.failed.emit("本地语音服务没有返回可播放的音频。")
            return
        payload = reply.readAll()
        content_type = bytes(reply.rawHeader("Content-Type")).partition(b";")[0].strip().lower()
        if not payload or content_type not in _WAV_TYPES:
            self.failed.emit("本地语音服务应返回 WAV 音频。")
            return
        self._buffer = QBuffer(self)
        self._buffer.setData(payload)
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.player.setSourceDevice(self._buffer, QUrl("speech.wav"))
        self.player.play()
