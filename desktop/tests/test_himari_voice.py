import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import SimpleQueue
from threading import Thread

from PySide6.QtMultimedia import QAudioBufferOutput, QMediaPlayer
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from bapet.config import Settings
from bapet.himari_chat import HimariChat
from bapet.himari_voice import VoicePack, VoicePlayer


LINE = "设备自检已完成。"
SPEECH_TEST = "The local speech service is ready."


class VoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="himari-voice-", dir=os.environ["HIMARI_TEST_SCRATCH"])
        self.addCleanup(directory.cleanup)
        self.scratch = Path(directory.name)
        self.voice = VoicePlayer(70, False)
        self.addCleanup(self.voice.stop)
        self.errors = []
        self.voice.failed.connect(self.errors.append)
        # 采集实际解码的音频帧，测试过程不占用系统扬声器。
        self.tap = QAudioBufferOutput(self.voice)
        self.voice.player.setAudioOutput(None)
        self.voice.player.setAudioBufferOutput(self.tap)
        self.frames = []
        self.tap.audioBufferReceived.connect(lambda buffer: self.frames.append(buffer.frameCount()))

    def pack(self, *, clips=None, endpoint=None):
        manifest = self.scratch / "语音包.json"
        manifest.write_text(json.dumps({"clips": clips or {}, "endpoint": endpoint}, ensure_ascii=False),
                            encoding="utf-8")
        return VoicePack.load(manifest)

    def recorded_pack(self):
        clip = self.scratch / "片段.wav"
        with wave.open(str(clip), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(b"\0\0" * 32000)
        return self.pack(clips={LINE: clip.name})

    def wait_for_frames(self):
        deadline = time.monotonic() + 16
        while not any(self.frames) and not self.errors and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.015)
        self.assertEqual(self.errors, [])
        self.assertTrue(any(self.frames), "未收到已解码的音频帧")

    def test_local_clip_volume_and_mute(self):
        pack = self.recorded_pack()
        self.voice.set_pack(pack)
        self.assertFalse(self.voice.can_say("没有录音的句子"))
        self.voice.say("没有录音的句子")
        self.assertTrue(self.voice.player.source().isEmpty())
        self.voice.say(LINE)
        self.wait_for_frames()
        self.assertEqual(Path(self.voice.player.source().toLocalFile()), pack.clips[LINE])
        self.voice.set_volume(37)
        self.assertAlmostEqual(self.voice.output.volume(), 0.37, places=2)
        self.voice.set_muted(True)
        self.assertTrue(self.voice.output.isMuted())
        self.assertEqual(self.voice.player.playbackState(), QMediaPlayer.PlaybackState.StoppedState)
        self.voice.say(LINE)
        self.assertTrue(self.voice.player.source().isEmpty())
        self.voice.set_muted(False)
        self.assertAlmostEqual(self.voice.output.volume(), 0.37, places=2)

    def test_no_remote_endpoint_and_no_external_recording_path(self):
        with self.assertRaises(ValueError):
            self.pack(endpoint="http://192.0.2.10:5000/")
        with self.assertRaises(ValueError):
            self.pack(clips={LINE: "..\\escape.wav"})

    def test_saved_output_settings_round_trip(self):
        original = os.environ.get("APPDATA")
        os.environ["APPDATA"] = str(self.scratch)
        try:
            settings = Settings(voice_manifest=str(self.scratch / "语音包.json"), voice_volume=37, voice_muted=True)
            settings.save()
            restored = Settings.load()
        finally:
            if original is None:
                os.environ.pop("APPDATA")
            else:
                os.environ["APPDATA"] = original
        self.assertEqual(restored.voice_manifest, settings.voice_manifest)
        self.assertEqual(restored.voice_volume, 37)
        self.assertTrue(restored.voice_muted)

    def test_chat_is_text_only(self):
        parent = QWidget()
        self.addCleanup(parent.close)
        for model in ("qwen", "codex"):
            chat = HimariChat(parent, model)
            self.addCleanup(chat.close)
            self.assertNotIn("朗读", [button.text() for button in chat.findChildren(QPushButton)])

    def test_local_http_synthesizes_text_and_decodes_wav(self):
        sentences = SimpleQueue()
        synthesize = Path(__file__).with_name("synthesize_test_text.ps1")

        class SpeechEndpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"]
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(synthesize)],
                    input=message.encode("utf-8"),
                    capture_output=True,
                    timeout=12,
                    check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                with wave.open(io.BytesIO(result.stdout), "rb") as speech:
                    sentences.put((message, speech.getnframes()))
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(result.stdout)))
                self.end_headers()
                self.wfile.write(result.stdout)

        with ThreadingHTTPServer(("127.0.0.1", 0), SpeechEndpoint) as service:
            worker = Thread(target=service.serve_forever, daemon=True)
            worker.start()
            try:
                self.voice.set_pack(self.pack(endpoint=f"http://127.0.0.1:{service.server_port}/"))
                self.voice.say(SPEECH_TEST)
                self.wait_for_frames()
                text, frame_count = sentences.get_nowait()
                self.assertEqual(text, SPEECH_TEST)
                self.assertGreater(frame_count, 1000)
            finally:
                service.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
