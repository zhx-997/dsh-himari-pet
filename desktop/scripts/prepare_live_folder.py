from pathlib import Path
import argparse
import hashlib
import shutil


def prepare(folder: Path, portrait: Path):
    if not (folder / "明星日鞠EE.exe").is_file():
        raise FileNotFoundError("Build the Windows application first")
    target = folder / "Himari.png"
    if target.exists() and not target.samefile(portrait):
        if hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(portrait.read_bytes()).digest():
            raise FileExistsError("Keep the existing portrait or select a new build folder")
    elif not target.exists():
        shutil.copyfile(portrait, target)
    for title, mode in (("直播面捕", "live"), ("动作演示", "demo"), ("桌宠模式", "pet")):
        args = "" if mode == "pet" else ' --model "%~dp0Himari.png"'
        cmd = '@echo off\nchcp 65001 >nul\nstart "" "%~dp0明星日鞠EE.exe" --mode ' + mode + args + '\n'
        (folder/(title+".cmd")).write_text(cmd, encoding="utf-8", newline="\r\n")
    root = Path(__file__).resolve().parents[2]
    shutil.copyfile(root/"docs/直播模式.md", folder/"直播模式.md")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="在程序目录添加独立的本地模式入口")
    p.add_argument("folder", type=Path)
    p.add_argument("portrait", type=Path)
    args = p.parse_args()
    prepare(args.folder, args.portrait)
