import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, sleep

import numpy as np
import soundfile as sf

from clone import Reader, balance, lines, prepare


def fingerprint(file):
    return sha256(file.read_bytes()).hexdigest()


def render(args):
    start = monotonic()
    bank = lines(args.banks)
    plan = json.loads(args.profile.read_text("utf-8"))
    refs = json.loads(args.references.read_text("utf-8"))
    delivery = {}
    for mood, indices in plan["groups"].items():
        if mood not in refs:
            raise ValueError(f"没有提供参考音频 {mood}")
        for i in indices:
            if i in delivery:
                raise ValueError(f"第 {i} 句已指定语气")
            delivery[i] = mood
    if set(delivery) != set(range(1,len(bank)+1)):
        raise ValueError("请检查台词数量与语气分组")
    key = sha256("\n".join(bank).encode("utf-8")).hexdigest()
    if key != plan["bank_sha256"]:
        raise ValueError("台词或顺序已有变化，请核对语气分组")
    if not 1 <= args.batch <= 2:
        raise ValueError("每批请生成一至两句，以控制显存占用")
    directory = args.out / "clips"
    directory.mkdir(exist_ok=True, parents=True)
    indices = args.only or list(delivery)
    if len(set(indices)) != len(indices) or set(indices) - set(delivery):
        raise ValueError("选句编号重复或超出范围")
    retakes = {int(index): seed for index, seed in plan.get("retakes", {}).items()}
    if set(retakes) - set(delivery):
        raise ValueError("补录编号超出台词范围")
    guides = {k:(args.guides / file, prepare(bank[n-1])) for k,(file,n) in plan["guides"].items()}
    modes = {i:plan["guide_by_line"].get(str(i), plan["mode"][delivery[i]]) for i in indices}
    if set(modes.values()) - set(guides) - {"speaker", "context"}:
        raise ValueError("语气分组里指定了无效的示范音频")
    text = {i: plan["reading"].get(str(i), prepare(bank[i-1])) for i in indices}
    selected = {i: plan["overrides"].get(str(i),delivery[i]) for i in indices}
    source = {k:fingerprint(args.audio_dir / refs[k][0]) for k in set(selected.values())}
    meta = {"model":args.model.name, "seed":args.seed, "temperature":args.temperature,
            "batch":args.batch, "rate":24000, "generator":fingerprint(Path(__file__).with_name("clone.py"))}
    guide_ids = {name:(fingerprint(f), script) for name,(f,script) in guides.items()}
    files = {}
    for i in indices:
        mood = selected[i]
        settings = {**meta, "batch":1, "seed":retakes[i]} if i in retakes else meta
        signature = [settings, bank[i-1], text[i], mood, modes[i], source[mood], refs[mood][1],
                     guide_ids.get(modes[i])]
        tag = sha256(json.dumps(signature,ensure_ascii=False).encode("utf-8")).hexdigest()[:18]
        files[i] = directory / f"{i:03d}-{tag}.flac"
    finished = set()
    for i in indices:
        guide = modes[i]
        if guide in guides and plan["guides"][guide][1] == i:
            waveform, rate = sf.read(guides[guide][0], dtype="float32")
            if rate != 24000 or guides[guide][1] != text[i]:
                raise ValueError("中文示范音频与台词不一致")
            tmp = files[i].with_suffix(".partial")
            sf.write(tmp, balance(waveform,rate),rate,format="FLAC",subtype="PCM_16")
            tmp.replace(files[i])
            finished.add(i)
    reader = None
    completed = len(finished)
    for kind in ("guided", "speaker", "context"):
        order = [i for i in indices if i not in finished and ("guided" if modes[i] in guides else modes[i]) == kind]
        order.sort(key=lambda i:(len(text[i]),i))
        # 补录单独合成，保持其余台词的分组和随机种子不变。
        batches = [order[begin:begin+args.batch] for begin in range(0, len(order), args.batch)]
        jobs = [(ids, args.seed + ids[0], set(ids) - retakes.keys()) for ids in batches]
        jobs.extend(([i], retakes[i] + i, {i}) for i in order if i in retakes)
        for ids, seed, save in jobs:
            if not save:
                continue
            if any(not files[i].is_file() for i in save):
                if reader is None:
                    reader = Reader(args.model, args.references, args.audio_dir, guides)
                voices = reader.generate([text[i] for i in ids], [selected[i] for i in ids],
                                         seed, only=kind == "speaker", temperature=args.temperature,
                                         guides=[modes[i] for i in ids] if kind == "guided" else None)
                for i, voice in zip(ids, voices, strict=True):
                    if i not in save or files[i].exists():
                        continue
                    tmp = files[i].with_suffix(".partial")
                    sf.write(tmp, voice, 24000, format="FLAC", subtype="PCM_16")
                    tmp.replace(files[i])
                sleep(2)
            completed += len(save)
            print(completed, "/", len(indices), sorted(save), "累计秒数", round(monotonic()-start,1), flush=True)
    clips = {}
    for i in sorted(indices):
        path = files[i]
        wave, rate = sf.read(path,dtype="float32")
        if rate != 24000 or wave.ndim != 1 or not 1 < len(wave)/rate < 18 or np.abs(wave).max() > 0.999:
            raise ValueError(f"语音格式异常 {path}")
        clips[bank[i-1]] = path.relative_to(args.out).as_posix()
    if len(clips) != len(indices):
        raise ValueError("语音与台词数量不符")
    manifest = args.out / ("日鞠语音包.json" if len(indices)==len(bank) else "选句.json")
    staged = manifest.with_suffix(".writing")
    staged.write_text(json.dumps({"clips":clips},ensure_ascii=False,indent=2),"utf-8")
    staged.replace(manifest)
    print(manifest,len(clips),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="依据日语参考录音，生成日鞠的普通话台词")
    parser.add_argument("--model",type=Path,required=True)
    parser.add_argument("--banks",type=Path,default=Path("desktop/resources"))
    parser.add_argument("--profile",type=Path,default=Path("speech/delivery.json"))
    parser.add_argument("--references",type=Path,default=Path("work/references.json"))
    parser.add_argument("--audio-dir",type=Path,default=Path("work/jp-references"))
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--guides",type=Path,default=Path("work/new-trial"))
    parser.add_argument("--batch",type=int,default=2)
    parser.add_argument("--seed",type=int,default=7411)
    parser.add_argument("--only",type=int,nargs="+")
    parser.add_argument("--temperature",type=float,default=0.75)
    render(parser.parse_args())
