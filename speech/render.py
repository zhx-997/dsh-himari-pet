import argparse
import hashlib
import json
import os
from pathlib import Path
from time import monotonic

import numpy as np
import onnxruntime as ort
import soundfile as sf
import torch
from misaki.zh import ZHG2P
from safetensors.torch import load_file

from bapet.lines import read_groups, spoken_text
from voice import Converter, resample


class Mandarin:
    def __init__(self, folder: Path, style: str):
        self.phonemes = ZHG2P(version="1.1")
        self.vocab = json.loads((folder / "tokenizer.json").read_text("utf-8"))["model"]["vocab"]
        self.styles = np.fromfile(folder / f"{style}.bin", dtype="<f4").reshape(510, 256)
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(folder / "model_int8.onnx"), options,
                                           providers=["CPUExecutionProvider"])

    def read(self, line):
        text = spoken_text(line).replace("卡拉OK", "卡拉欧凯").replace("……", "…")
        phones, _ = self.phonemes(text)
        if not phones or "❓" in phones or len(phones) > len(self.styles):
            raise ValueError(f"无法完整标注读音，请检查这句台词 {text}")
        ids = [0, *(self.vocab[p] for p in phones), 0]
        feed = {"input_ids": np.array([ids], np.int64),
                "style": self.styles[len(phones) - 1:len(phones)],
                "speed": np.array([1.0], np.float32)}
        result = self.session.run(None, feed)[0].reshape(-1)
        if not np.isfinite(result).all() or result.size < 12000:
            raise ValueError(f"中文发音异常 {text}")
        return result


def lines_from(banks):
    for name in ["日鞠台词.txt", "日鞠问候.txt"]:
        for opening, follow in read_groups(banks / name).items():
            yield opening
            if follow:
                yield follow


def render(args):
    start = monotonic()
    converter = Converter(args.converter)
    speaker_file = args.out / "himari.safetensors"
    speaker = load_file(speaker_file)["speaker"]
    reader = Mandarin(args.mandarin, args.style)
    revision = hashlib.sha256(speaker_file.read_bytes() + args.style.encode()).hexdigest()[:10]
    paths = {}
    sentences = list(lines_from(args.banks))
    directory = args.out / "clips"
    directory.mkdir(exist_ok=True)
    for number, line in enumerate(sentences, start=1):
        if number < args.first:
            continue
        key = hashlib.sha256(line.encode()).hexdigest()[:12]
        path = directory / f"{revision}-{key}.flac"
        if not path.exists():
            source = resample(reader.read(line), 24000, converter.rate)
            torch.manual_seed(int(key, 16))
            signal = converter.convert(source, speaker)
            temporary = path.with_suffix(f".{os.getpid()}.partial")
            sf.write(temporary, signal, converter.rate, format="FLAC", subtype="PCM_16")
            temporary.replace(path)
        info = sf.info(path)
        if info.samplerate != converter.rate or info.channels != 1 or info.duration < 0.5:
            raise ValueError(f"音频格式或时长异常 {path}")
        paths[line] = path.relative_to(args.out).as_posix()
        if number <= 3 or number % 10 == 0:
            print(f"{number}/{len(sentences)}，{info.duration:.1f} 秒，{path.name}，已用 {monotonic()-start:.1f} 秒",
                  flush=True)
        if args.last and number == args.last:
            return
    if args.first > 1:
        return
    if len(paths) != len(sentences):
        raise ValueError("请检查台词库中的重复语句")
    output = args.out / "日鞠语音包.json"
    temporary = output.with_suffix(".partial")
    temporary.write_text(json.dumps({"clips": paths}, ensure_ascii=False, indent=2), "utf-8")
    temporary.replace(output)
    print(f"语音包已生成，共 {len(paths)} 句，耗时 {monotonic()-start:.1f} 秒")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="把台词、续话和问候合成为日鞠语音包")
    parser.add_argument("--banks", type=Path, default=Path("desktop/resources"))
    parser.add_argument("--converter", type=Path, default=Path("work/converter"))
    parser.add_argument("--mandarin", type=Path, default=Path("work/mandarin"))
    parser.add_argument("--style", default="zf_001")
    parser.add_argument("--out", type=Path, default=Path("voice-packs/himari"))
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int)
    torch.set_num_threads(4)
    render(parser.parse_args())
