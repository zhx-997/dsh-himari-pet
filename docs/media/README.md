# 角色资源与动作实现

轮椅桌宠与 3D 键鼠联动共用 `Himari.glb`。桌宠保留轮椅和全身骨骼，直播工作台使用上半身骨骼，另行生成桌面和键鼠。2.5D 模式使用独立立绘，每张图的面部和手部控制点按原始尺寸标定。

## 模型、立绘与渲染器

| 资源 | 规格与用途 | 实现 |
|---|---|---|
| [Himari.glb](../../HimariLive/assets/Himari.glb) | 16 个网格、18 张内嵌图像、29 个动画片段 | [模型加载](../../desktop/bapet/models.py)、[ModernGL 渲染](../../desktop/bapet/renderer.py)、[Three.js 角色](../../HimariLive/assets/chibi.js) |
| [方版立绘](../../HimariLive/assets/Himari.png) | 1254 × 1254，用于工作台、OBS 的「大日鞠」和应用图标 | [面部网格](../../HimariLive/assets/rig.js)、[眼口控制](../../HimariLive/assets/expressions.js) |
| [竖版立绘](../../desktop/artwork/Himari.png) | 1122 × 1402，用于 Qt 独立演示和立绘面捕 | [立绘加载](../../desktop/bapet/portrait.py)、[姿态控制](../../desktop/bapet/face_pose.py) |
| [横版立绘](../../desktop/artwork/Himari-Desk.png) | 1402 × 1122，含显示器、键盘和鼠标，用于桌面场景演示 | [面部和手指控制](../../desktop/bapet/himari_rig.py) |
| [3D 键盘、鼠标与桌垫](../../HimariLive/assets/desk.js) | Three.js 在运行时生成几何体和材质，手指接触键帽时同步调整键帽高度 | [动作与姿态](../../HimariLive/assets/motion.js) |

方图和竖图都使用文件名 `Himari.png`，加载时应保留各自的目录。替换图片、裁切或改变分辨率后，需要重新标定控制点。

## 桌宠待机动作

右键选择「播放动作」可逐项检查 12 个待机动作。下列两组动图各展示六个动作。导出时保持原始动作速度，较短动作的首尾以待机姿态补齐。

### 骨骼与毯子联动

![挥手打招呼、好奇地歪头、托腮思考、晃晃小脚、裹紧小毯子、打个盹](seated.webp)

第二排左侧为「晃晃小脚」，中间为「裹紧小毯子」。[动作模块](../../desktop/bapet/gestures.py)分别计算毯子上沿的抬升量和左右脚对下摆的位移。左右脚使用同一条运动曲线，起始时间相差 0.72 秒。双手拉起毯子时，上沿与手臂使用相同的抬升曲线。

[针织毯顶点着色器](../../desktop/bapet/knit.py)根据三个控制量更新网格，分别调整下摆、上沿卷边和膝前褶皱。[第一组连续演示视频](Himari-Gestures.mp4)

### 原动画片段的轨迹复用

![掩嘴轻笑、扶着轮椅回望、灵光一闪、搓手取暖、舒展双臂、裹着毯子偷看](expressions.webp)

第一排三个动作保留当前坐姿中轮椅与骨盆的位置，单独提取原片段中的手部轨迹。右键菜单提供四组原始片段，悬停菜单项可查看英文标识。

| 待机动作 | 原片段 | 轨迹处理 |
|---|---|---|
| 掩嘴轻笑 | `Cafe_Reaction` | 计算手腕相对头部的位移，叠加到当前头部位置，使手指随低头动作保持在嘴边 |
| 扶着轮椅回望 | `Cafe_Walk` | 沿用手扶轮椅的落点，单独控制头部转角 |
| 灵光一闪 | `Exs_Cutin_04` | 提取手腕与头部的相对位置，调整抬手高度与食指朝向 |

确定手腕目标位置后，程序根据肩部位置、上臂和前臂长度以及肘部弯曲方向求解关节姿态。[自动化测试](../../desktop/tests/test_gestures.py)检查动作起止姿态、手臂长度、轮椅与骨盆的位置及毯子控制量。

## 工作台与立绘演示

| [3D 键鼠动作 · 10 秒](../../HimariLive/Himari-Hands.mp4) | [竖版立绘 · 9 秒](Himari-Demo.mp4) |
|:---:|:---:|
| ![双手打字、右手移至鼠标并返回键盘](hands.webp) | ![转头、眨眼与嘴型变化](portrait.webp) |

两段视频均使用预设动作，演示时摄像头关闭。左侧对应[直播工作台](../../HimariLive/)的「动作测试」。启用「键鼠联动」后，[输入模块](../../HimariLive/desk_input.py)按最近一次设备事件确定右手位置，按输入节奏触发落指动作。

右侧由 [Qt 立绘渲染器](../../desktop/bapet/himari_rig.py)生成。渲染器为脸颊、鼻梁和下颌设置不同深度，按头部姿态旋转面部网格后投影到二维平面。按[构建说明](../../README.md#从源码构建)生成应用，退出正在运行的桌宠，在项目根目录运行以下命令复现演示。

```powershell
& '.\desktop\dist\明星日鞠EE\明星日鞠EE.exe' --mode demo --model '.\desktop\artwork\Himari.png'
```

### 横版桌面场景

![横版立绘的视线变化、手指按键和鼠标点击](desk.webp)

横版立绘将桌面和角色绘制在同一张图内。[动作程序](../../desktop/bapet/face_pose.py)以 14 秒为周期控制视线、眨眼、三根手指的按键动作和鼠标点击。手指控制点与图中键位对应。该场景由导出脚本单独渲染，实时键鼠联动使用 3D 模型。

## 导出 WebP 动图

导出使用 Windows 构建环境、支持 `libwebp_anim` 的 FFmpeg 和系统微软雅黑粗体。在项目根目录执行以下命令。

```powershell
Set-Location desktop
& .\.venv\Scripts\python.exe -B -m scripts.render_gallery ..\work\gallery
```

[导出脚本](../../desktop/scripts/render_gallery.py)以每秒 15 帧调用 OpenGL 渲染器，在 `work/gallery` 中生成 `seated.webp`、`expressions.webp` 和 `desk.webp`。FFmpeg 设置为禁止覆盖同名文件。重新导出时应指定新的输出目录。

[项目首页](../../README.md)的三张预览动图来自各自链接的无声视频。实现位置见[桌宠源码](../../desktop/bapet/)与[项目文件说明](../项目文件说明.md)。

## 架构图导出

[架构图](../architecture.svg)由 [TikZ 源码](../architecture.tex)生成。编译需要 XeLaTeX、`standalone`、`xeCJK`、TikZ、Times New Roman 和宋体（SimSun）。使用 Poppler 的 `pdftocairo` 导出 SVG，文字转为矢量轮廓。编辑标签和连线时修改 TeX 源码。

在项目根目录执行以下命令，中间文件保存在 `work/figures`。

```powershell
New-Item -ItemType Directory -Force .\work\figures | Out-Null
xelatex -halt-on-error -no-shell-escape -output-directory=work/figures docs/architecture.tex
pdftocairo -svg work/figures/architecture.pdf docs/architecture.svg
```

## 许可

角色、模型和立绘归原权利人所有，限个人使用。[MIT 许可](../../LICENSE)适用于相应源码。第三方组件许可见 [HimariLive/licenses](../../HimariLive/licenses/) 和 [OpenSeeFace](../../desktop/resources/openseeface/LICENSE)。
