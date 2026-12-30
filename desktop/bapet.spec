# PyInstaller spec for Blue Archive Desktop Pet (Linux + Windows).
#   pyinstaller --noconfirm bapet.spec
# The private Windows bundle includes the local character assets.
import os
import sys

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

ROOT = os.path.abspath(SPECPATH)
IS_WIN = sys.platform == "win32"
NAME = "明星日鞠EE" if IS_WIN else "DSHHimariPet"
PROJECT = os.path.dirname(ROOT)
import runpy
from pathlib import Path
version_path = Path(workpath) / "version.txt"
version_path.write_text(runpy.run_path(str(Path(ROOT) / "bapet/__init__.py"))["__version__"], encoding="utf-8")

datas = [
    (str(version_path), "."),
    (os.path.join(ROOT, "resources", "日鞠台词.txt"), "resources"),
    (os.path.join(ROOT, "resources", "日鞠问候.txt"), "resources"),
    (os.path.join(ROOT, "resources", "himari-reply.json"), "resources"),
    (os.path.join(ROOT, "resources", "himari-work.json"), "resources"),
    (os.path.join(PROJECT, "work", "himari-next", "bge", "model.onnx"), "resources/bge"),
    (os.path.join(PROJECT, "work", "himari-next", "bge", "tokenizer.json"), "resources/bge"),
    (os.path.join(PROJECT, "work", "himari-next", "bge", "LICENSE"), "resources/bge"),
    (os.path.join(ROOT, "resources", "BGE-NOTICE.txt"), "resources/bge"),
    (os.path.join(ROOT, "LICENSE"), "."),
]

# moderngl picks its GL loader (glcontext.x11 / egl / wgl) at runtime.
hiddenimports = collect_submodules("glcontext") + ["moderngl", "_moderngl"]
binaries = collect_dynamic_libs("glcontext")

excludes = [
    "tkinter", "unittest", "pydoc", "doctest", "pytest",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtPdf",
    "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtXml", "PySide6.QtConcurrent",
    "PySide6.QtDBus", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSvg",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtUiTools",
]

if IS_WIN:
    import glob

    live = Path(PROJECT) / "HimariLive"
    for file in ("index.mjs", "card.mjs", "workspace.mjs", "package.json", "cordis.patch.yml", "persona/AGENTS.md"):
        datas.append((str(Path(PROJECT) / "dsh-plugin" / file), str(Path("dsh-plugin") / Path(file).parent)))
    datas.append((str(Path(PROJECT) / "scripts/install-dsh.cjs"), "scripts"))
    for file in ("index.html", "obs.html", "models/face_landmarker.task", "assets/Himari.glb",
                 "assets/Himari.png", "assets/vision_bundle.mjs", "assets/vision_wasm_internal.wasm"):
        datas.append((str(live / file), str(Path("HimariLive") / Path(file).parent)))
    for pattern in ("*.css", "*.js"):
        for file in (live / "assets").glob(pattern):
            if file.name != "human.js":
                datas.append((str(file), "HimariLive/assets"))
    datas.append((str(live / "licenses"), "HimariLive/licenses"))
    voice = Path(PROJECT) / "voice-packs/himari-cn"
    if os.environ.get("HIMARI_DISTRIBUTION") != "1" and (voice / "日鞠语音包.json").is_file():
        datas.append((str(voice / "日鞠语音包.json"), "voice-packs/himari-cn"))
        datas.append((str(voice / "clips"), "voice-packs/himari-cn/clips"))

    build_face = runpy.run_path(os.path.join(ROOT, "scripts", "build_face.py"))["build_face"]
    datas.append((str(build_face(Path(workpath) / "face")), "."))

    import PySide6
    import onnxruntime

    datas.append((os.path.join(ROOT, "resources", "openseeface"), "resources/openseeface"))
    for notice in ("LICENSE", "ThirdPartyNotices.txt"):
        datas.append((os.path.join(os.path.dirname(onnxruntime.__file__), notice), "onnxruntime"))
    binaries += collect_dynamic_libs("onnxruntime")

    pyside_dir = os.path.dirname(PySide6.__file__)
    # Mesa software OpenGL fallback for machines without OpenGL 3.3 drivers.
    sw = os.path.join(pyside_dir, "opengl32sw.dll")
    if os.path.exists(sw):
        binaries.append((sw, "."))
    # Collect the Qt plugins explicitly. PyInstaller's PySide6 hook finds them by
    # importing QtCore at build time, which fails when cross-building under Wine
    # (no system ICU), silently producing an exe without a platform plugin.
    # The PySide6 runtime hook points QT_PLUGIN_PATH at <bundle>/PySide6/plugins.
    for sub, pattern in (
        ("platforms", "qwindows.dll"),
        ("styles", "*.dll"),
        ("imageformats", "q[gij]*.dll"),  # gif, ico, jpeg (png is built into QtGui)
    ):
        for dll in glob.glob(os.path.join(pyside_dir, "plugins", sub, pattern)):
            binaries.append((dll, os.path.join("PySide6", "plugins", sub)))

a = Analysis(
    [os.path.join(ROOT, "packaging", "launcher.py")],
    pathex=[ROOT, PROJECT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
    optimize=1,
)

# Drop Qt translations and unused plugin families to keep the binary small.
def _keep(entry):
    dest = entry[0].replace("\\", "/")
    if dest.endswith(".debug.pak") or dest == "PySide6/opengl32sw.dll":
        return False
    if "/translations/" in dest and "/qtwebengine_locales/" not in dest:
        return False
    for bad in ("/qml/", "plugins/sqldrivers", "plugins/designer",
                "plugins/printsupport", "plugins/qmltooling", "plugins/position"):
        if bad in dest:
            return False
    return True

a.datas = [d for d in a.datas if _keep(d)]
a.binaries = [b for b in a.binaries if _keep(b)]

# Refuse to produce an exe that cannot open a window.
_platform_plugin = "qwindows.dll" if IS_WIN else "libqxcb.so"
if not any(os.path.basename(b[0]) == _platform_plugin for b in a.binaries):
    raise SystemExit(f"Qt platform plugin {_platform_plugin} was not collected; aborting build.")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [] if IS_WIN else a.binaries,
    [] if IS_WIN else a.datas,
    [],
    name=NAME,
    exclude_binaries=IS_WIN,
    icon=str(live / "assets/Himari.png") if IS_WIN else None,
    debug=False,
    strip=not IS_WIN,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

if IS_WIN:
    app = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=NAME)
