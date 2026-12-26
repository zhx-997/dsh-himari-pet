import hashlib
import json
from pathlib import Path

import numpy as np
import torch
from openvoice.mel_processing import spectrogram_torch
from openvoice.models import SynthesizerTrn
from scipy.signal import resample_poly


CHECKPOINT_SHA256 = "9652c27e92b6b2a91632590ac9962ef7ae2b712e5c5b7f4c34ec55ee2b37ab9e"


def resample(samples: np.ndarray, source: int, target: int) -> np.ndarray:
    return resample_poly(samples, target, source).astype(np.float32, copy=False)


class Converter:
    def __init__(self, folder: Path):
        config = json.loads((folder / "config.json").read_text("utf-8"))
        self.data = config["data"]
        self.rate = self.data["sampling_rate"]
        path = folder / "v2.pth"
        with path.open("rb") as src:
            if hashlib.file_digest(src, "sha256").hexdigest() != CHECKPOINT_SHA256:
                raise ValueError("OpenVoice V2 模型文件校验失败")
        weights = torch.load(path, weights_only=True, map_location="cpu")["model"]
        self.net = SynthesizerTrn(0, self.data["filter_length"] // 2 + 1,
                                  n_speakers=self.data["n_speakers"], **config["model"])
        self.net.load_state_dict(weights)
        self.net.eval().requires_grad_(False)

    def spectrum(self, samples):
        data = self.data
        return spectrogram_torch(samples, data["filter_length"], self.rate,
                                 data["hop_length"], data["win_length"])

    @torch.no_grad()
    def encode(self, spec):
        return self.net.ref_enc(spec.transpose(1, 2)).unsqueeze(-1)

    @torch.inference_mode()
    def convert(self, samples, speaker):
        spec = self.spectrum(torch.from_numpy(samples).unsqueeze(0))
        source = self.encode(spec)
        audio, _, _ = self.net.voice_conversion(
            spec, torch.tensor([spec.size(2)]), source, speaker, tau=0.25
        )
        signal = audio[0, 0].numpy()
        peak = np.max(np.abs(signal))
        if not np.isfinite(peak) or peak < 0.005:
            raise ValueError("音色转换未产生有效人声")
        return signal * min(0.93 / peak, 0.105 / np.sqrt(np.mean(signal ** 2)))
