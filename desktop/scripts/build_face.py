"""Build the local Windows face detector using system .NET and WinRT metadata."""
import os
from pathlib import Path
import subprocess


def build_face(output: Path) -> Path:
    windows = Path(os.environ["SystemRoot"])
    net = windows / "Microsoft.NET/Framework64/v4.0.30319"
    metadata = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits/10/UnionMetadata"
    refs = [net / (name + ".dll") for name in
            ("System.Runtime", "System.Runtime.WindowsRuntime", "System.Runtime.InteropServices.WindowsRuntime")]
    versions = sorted(metadata.glob("10.*/Windows.winmd"), key=lambda p: tuple(map(int, p.parent.name.split("."))))
    if not versions:
        raise FileNotFoundError("Windows SDK 10 or 11 is needed to build the face detector")
    refs.append(versions[-1])
    source = Path(__file__).resolve().parents[1] / "packaging/FaceBox.cs"
    output.mkdir(parents=True, exist_ok=True)
    exe = output / "FaceBox.exe"
    subprocess.run([str(net / "csc.exe"), "/nologo", "/platform:x64", "/optimize+",
                    "/out:" + str(exe), *("/r:" + str(ref) for ref in refs), str(source)], check=True)
    return exe


if __name__ == "__main__":
    print(build_face(Path(__file__).resolve().parents[1] / "build/face"))
