from dataclasses import replace
import json
import sys
import time
from pathlib import Path

import numpy as np
import psutil
import pyloudnorm as pyln
import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

from bapet.lines import read_groups, spoken_text


def lines(banks):
    result = []
    for filename in ("日鞠台词.txt", "日鞠问候.txt"):
        path = banks / filename
        if not path.is_file():
            raise FileNotFoundError(path)
        for start, follow in read_groups(path).items():
            result.append(start)
            if follow:
                result.append(follow)
    if not result or len(set(result)) != len(result):
        raise ValueError("台词库为空或有重复项")
    return result


def prepare(text):
    value = spoken_text(text).replace("「", "").replace("」", "")
    if not value:
        raise ValueError("台词缺少可朗读的文字")
    return value


def balance(wave, rate):
    if wave.ndim != 1 or len(wave) < rate or not np.isfinite(wave).all():
        raise ValueError("生成的音频无效")
    # 控制说话前后的等待时间，保留句中的换气、轻声和停顿。
    voiced = np.flatnonzero(np.abs(wave) > 0.012 * np.abs(wave).max())
    if not len(voiced):
        raise ValueError("合成结果全为静音")
    wave = wave[max(0,voiced[0] - rate//10):voiced[-1] + rate//5].copy()
    fade = np.linspace(0,1,rate//200)
    wave[:len(fade)] *= fade
    wave[-len(fade):] *= fade[::-1]
    meter = pyln.Meter(rate)
    loudness = meter.integrated_loudness(wave)
    if not np.isfinite(loudness):
        raise ValueError("生成的音频没有有效声音")
    gain = min(10 ** ((-19.5 - loudness) / 20), 0.92 / np.abs(wave).max())
    return wave * gain


class Reader:
    def __init__(self, model, references, audio_dir, guides=None):
        if sys.platform == "win32":
            psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        torch.set_num_threads(2)
        torch.cuda.set_per_process_memory_fraction(0.55, 0)
        self.model = Qwen3TTSModel.from_pretrained(
            str(model), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="eager"
        )
        if self.model.model.tts_model_type != "base":
            raise ValueError("请提供 Qwen3-TTS Base 模型")
        self.refs = json.loads(references.read_text("utf-8"))
        self.audio_dir = audio_dir
        self.prompts = {}
        self.guides = guides or {}
        self.pronunciation = {}

    def mandarin_prompt(self, name, guide):
        key = (name, guide)
        if key not in self.prompts:
            # 日语片段提供说话人向量，中文试读片段提供发音与节奏。
            original = self.prompt(name, True)
            if guide not in self.pronunciation:
                file, text = self.guides[guide]
                samples, rate = sf.read(file, dtype="float32")
                if samples.ndim != 1 or rate != 24000:
                    raise ValueError(f"示范音频需要 24 kHz 单声道音频 {file}")
                self.pronunciation[guide] = self.model.create_voice_clone_prompt(
                    ref_audio=(samples, rate), ref_text=text, x_vector_only_mode=False
                )[0]
            normalized = self.pronunciation[guide]
            self.prompts[key] = replace(normalized, ref_spk_embedding=original.ref_spk_embedding)
        return self.prompts[key]

    def prompt(self, name, only):
        key = (name, only)
        if key not in self.prompts:
            file, script = self.refs[name]
            samples, rate = sf.read(self.audio_dir / file, dtype="float32")
            if samples.ndim != 1 or rate != 24000:
                raise ValueError(f"参考录音需要 24 kHz 单声道音频 {file}")
            self.prompts[key] = self.model.create_voice_clone_prompt(
                ref_audio=(samples, rate), ref_text=None if only else script,
                x_vector_only_mode=only,
            )[0]
        return self.prompts[key]

    @torch.inference_mode()
    def generate(self, texts, moods, seed, *, only=False, temperature=0.75, guides=None):
        if not texts or len(texts) != len(moods):
            raise ValueError("每句台词需要指定一种语气")
        if guides is None:
            prompts = [self.prompt(name, only) for name in moods]
        else:
            prompts = [self.mandarin_prompt(name, guide) for name, guide in zip(moods, guides, strict=True)]
        deadline = time.monotonic() + 300
        while torch.cuda.mem_get_info()[0] < 2 * 1024**3:
            torch.cuda.empty_cache()
            if time.monotonic() > deadline:
                raise RuntimeError("显卡可用内存持续不足 2 GiB，已保留完成的音频")
            time.sleep(4)
        torch.manual_seed(seed)
        waveforms, rate = self.model.generate_voice_clone(
            text=texts, language=["Chinese"] * len(texts), voice_clone_prompt=prompts,
            non_streaming_mode=True, max_new_tokens=215, temperature=temperature,
            top_k=40, top_p=0.95, repetition_penalty=1.05,
        )
        if len(waveforms) != len(texts) or rate != 24000:
            raise ValueError("生成数量或采样率异常")
        return [balance(x, rate) for x in waveforms]
