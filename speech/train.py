import argparse
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from faster_whisper.audio import decode_audio
from faster_whisper.vad import get_speech_timestamps
from safetensors.torch import save_file

from voice import Converter, resample


def examples(source, rate):
    raw = decode_audio(str(source), sampling_rate=16000)
    spans = get_speech_timestamps(raw, threshold=0.65, min_speech_duration_ms=600,
                                  min_silence_duration_ms=420, max_speech_duration_s=9,
                                  speech_pad_ms=60)
    # 固定长度便于批量训练，避开台词前后的长停顿、碰麦和低声呼吸。
    width = 16000 * 3
    candidates = []
    for item in spans:
        start, end = item["start"], item["end"]
        if end - start < width:
            continue
        left = (start + end - width) // 2
        chunk = raw[left:left + width]
        rms = np.sqrt(np.mean(chunk.reshape(-1, 320) ** 2, axis=1))
        peak = np.max(np.abs(chunk))
        if peak >= 0.995 or peak < 0.015 or np.mean(rms > peak * 0.02) < 0.60:
            continue
        candidates.append((left / 16000, resample(chunk * (0.8 / peak), 16000, rate)))
    if len(candidates) < 12:
        raise ValueError(f"只找到 {len(candidates)} 段连续对白，训练至少需要 12 段三秒的清晰人声")
    chosen = np.linspace(0, len(candidates) - 1, min(96, len(candidates)), dtype=int)
    times, clips = zip(*(candidates[i] for i in chosen))
    return np.array(times), torch.from_numpy(np.stack(clips))


@torch.no_grad()
def encode(converter, clips):
    features = []
    for batch in clips.split(4):
        spec = converter.spectrum(batch)
        speaker = converter.encode(spec)
        lens = torch.full((len(batch),), spec.size(2))
        z, _, _, mask = converter.net.enc_q(spec, lens, g=torch.zeros_like(speaker), tau=0)
        content = converter.net.flow(z, mask, g=speaker)
        features.append((speaker, z, content, mask))
    return [torch.cat(items) for items in zip(*features)]


def train(converter, source, directory, epochs):
    torch.manual_seed(20261212)
    times, samples = examples(source, converter.rate)
    print(f"筛选出 {len(times)} 段对白，正在提取音色", flush=True)
    voices, z, content, mask = encode(converter, samples)
    valid = torch.arange(0, len(times), 5)
    train_ids = torch.arange(len(times))
    train_ids = train_ids[train_ids % 5 != 0]
    # 只用训练集估计中心，剔除与主要说话人差异最大的少量音效片段。
    center = voices[train_ids].median(dim=0, keepdim=True).values
    similarity = F.cosine_similarity(voices[train_ids].flatten(1), center.flatten(1))
    train_ids = train_ids[similarity >= torch.quantile(similarity, 0.10)]
    initial = voices[train_ids].mean(dim=0, keepdim=True)
    voice = torch.nn.Parameter(initial.clone())
    optimizer = torch.optim.Adam([voice], lr=0.003)

    # 冻结转换网络，反向传播穿过逆变换，训练一个能够重建多段真实对白的音色向量。
    def loss(ids):
        reconstructed = converter.net.flow(content[ids], mask[ids],
                                           g=voice.expand(len(ids), -1, -1), reverse=True)
        return F.smooth_l1_loss(reconstructed, z[ids])

    @torch.no_grad()
    def validate():
        return sum(loss(ids).item() * len(ids) for ids in valid.split(4)) / len(valid)

    history = [validate()]
    best = None
    for epoch in range(1, epochs + 1):
        for ids in train_ids[torch.randperm(len(train_ids))].split(4):
            optimizer.zero_grad()
            objective = loss(ids) + 0.01 * (voice - initial).square().mean()
            if not torch.isfinite(objective):
                raise ArithmeticError("训练损失出现非有限数值")
            objective.backward()
            optimizer.step()
        score = validate()
        history.append(score)
        if best is None or score < best[0]:
            best = (score, epoch, voice.detach().clone())
        print(f"第 {epoch} 轮，验证集重建误差 {score:.7f}，初值 {history[0]:.7f}", flush=True)
    directory.mkdir(parents=True, exist_ok=True)
    save_file({"speaker": best[2]}, directory / "himari.safetensors")
    report = {"seconds_per_clip": 3, "train_starts": times[train_ids.numpy()].tolist(),
              "validation_starts": times[valid.numpy()].tolist(), "validation_loss": history,
              "selected_epoch": best[1], "parameters": voice.numel()}
    (directory / "training.json").write_text(json.dumps(report, indent=2), "utf-8")
    print(f"已保存第 {best[1]} 轮音色，训练 {len(train_ids)} 段，验证 {len(valid)} 段", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从单人对白训练日鞠的 OpenVoice V2 音色向量")
    parser.add_argument("audio", type=Path)
    parser.add_argument("--converter", type=Path, default=Path("work/converter"))
    parser.add_argument("--out", type=Path, default=Path("voice-packs/himari"))
    parser.add_argument("--epochs", type=int, default=8)
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("训练轮数必须为正数")
    torch.set_num_threads(4)
    train(Converter(args.converter), args.audio, args.out, args.epochs)
