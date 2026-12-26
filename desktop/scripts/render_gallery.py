import argparse
import math
import os
from pathlib import Path
import subprocess

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QGuiApplication, QImage,
                           QLinearGradient, QPainter, QRawFont)

from bapet.config import Settings
from bapet.face_pose import desk_gesture
from bapet.gestures import GESTURES, SeatedGestures
from bapet.himari_rig import DESK_DIGEST, HimariRig, matches
from bapet.models import parse_model
from bapet.portrait import load_portrait
from bapet.renderer import Frame, Renderer


ROOT = Path(__file__).resolve().parents[2]
GROUPS = {
    "seated": ("wave", "peek", "think", "feet", "tuck", "doze"),
    "expressions": ("giggle", "glance", "idea", "warm", "stretch", "hide"),
}
FPS = 15
WIDTH, HEIGHT = 300, 360


def grid(renderer, gpu, parsed, actions):
    idle = parsed.animations[0]
    baked = parsed.model.bake(idle)
    settings = Settings()
    camera = Frame.fit(*parsed.bounds[idle], 238, math.radians(settings.pitch_deg), 4)
    duration = max(GESTURES[key][1] for key in actions)
    poses = []
    for key in actions:
        rig = SeatedGestures.for_model(parsed.model, idle)
        rig.begin(key, side=1)
        poses.append(rig)

    image = QImage(3 * WIDTH, 2 * HEIGHT, QImage.Format.Format_RGBA8888)
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(21)
    font.setWeight(QFont.Weight.Bold)
    face = QRawFont.fromFont(font)
    if not all(face.supportsCharacter(ord(c)) for key in actions for c in GESTURES[key][0]):
        raise ValueError("字体无法显示动作名称")
    for frame in range(round(duration * FPS)):
        t = frame / FPS
        world, weights = baked.sample(t)
        image.fill(QColor("#f4f6ff"))
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setFont(font)
            painter.setPen(QColor("#353854"))
            for i, (key, rig) in enumerate(zip(actions, poses, strict=True)):
                label, length = GESTURES[key]
                # 短动作在首尾留出待机时间，每个动作都按原速度播放。
                rig.elapsed = min(length, max(0., t - (duration - length) / 2))
                pose, cloth = rig.pose(world, 1.)
                w, h, pixels = renderer.render(gpu, pose, weights, camera, 0., scale=2.,
                                              outline_px=settings.outline_width, blanket=cloth)
                pet = QImage(pixels.data, w, h, 4 * w, QImage.Format.Format_RGBA8888_Premultiplied)
                x, y = (i % 3) * WIDTH, (i // 3) * HEIGHT
                if i % 2:
                    painter.fillRect(x, y, WIDTH, HEIGHT, QColor("#e8edfc"))
                target = QRect(x + (WIDTH - camera.width) // 2, y + (HEIGHT - camera.height - 36) // 2,
                               camera.width, camera.height)
                painter.drawImage(target, pet)
                painter.drawText(QRect(x, y + HEIGHT - 50, WIDTH, 38), Qt.AlignmentFlag.AlignCenter, label)
        yield image


def desktop_scene(renderer):
    path = ROOT / "desktop/artwork/Himari-Desk.png"
    if not matches(path, DESK_DIGEST):
        raise ValueError("桌面场景图与手指控制点不匹配")
    rig = HimariRig(renderer.ctx, load_portrait(path))
    image = QImage(700, 560, QImage.Format.Format_RGBA8888)
    bg = QLinearGradient(0, 0, 700, 560)
    bg.setColorAt(0, QColor("#191e35"))
    bg.setColorAt(1, QColor("#3b415c"))
    try:
        for frame in range(14 * FPS):
            t = frame / FPS
            scene = rig.draw((700, 560), desk_gesture(t), t=t, dt=1 / FPS)
            with QPainter(image) as painter:
                painter.fillRect(image.rect(), bg)
                painter.drawImage(0, 0, scene)
            yield image
    finally:
        rig.close()


def encode(ffmpeg, path, size, frames):
    args = [ffmpeg, "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgba",
            "-s", size, "-framerate", str(FPS), "-i", "pipe:0", "-an",
            "-c:v", "libwebp_anim", "-quality", "83", "-loop", "0", str(path)]
    first = next(frames)
    with subprocess.Popen(args, stdin=subprocess.PIPE) as encoder:
        encoder.stdin.write(first.constBits())
        for image in frames:
            encoder.stdin.write(image.constBits())
        encoder.stdin.close()
        code = encoder.wait()
        if code:
            raise subprocess.CalledProcessError(code, args)
    print(path.name, path.stat().st_size, flush=True)


def main():
    parser = argparse.ArgumentParser(description="从桌宠与立绘渲染器导出无声动图")
    parser.add_argument("output", type=Path)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = QGuiApplication([])
    font_path = Path(os.environ["WINDIR"]) / "Fonts/msyhbd.ttc"
    if QFontDatabase.addApplicationFont(str(font_path)) < 0:
        raise RuntimeError(f"无法载入字体 {font_path.name}")
    parsed = parse_model(ROOT / "HimariLive/assets/Himari.glb")
    renderer = Renderer()
    try:
        gpu = renderer.upload(parsed.model, parsed.textures)
        try:
            for name, actions in GROUPS.items():
                encode(args.ffmpeg, args.output / f"{name}.webp", f"{3 * WIDTH}x{2 * HEIGHT}",
                       grid(renderer, gpu, parsed, actions))
        finally:
            gpu.release()
        encode(args.ffmpeg, args.output / "desk.webp", "700x560", desktop_scene(renderer))
    finally:
        renderer.release()
        app.quit()


if __name__ == "__main__":
    main()
