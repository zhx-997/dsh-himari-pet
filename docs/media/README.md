# 明星日鞠的动作和美术资源

在桌宠上点右键，选「播放动作」。菜单最上面的 12 个动作分成了下面两张动图。每张图里的六个日鞠同时动，动作短的那几个在开头和结尾会多坐一会儿。想挨个看，可以点开[第一组的连续演示](Himari-Gestures.mp4)。

## 晃脚和裹毯子

![挥手打招呼、好奇地歪头、托腮思考、晃晃小脚、裹紧小毯子、打个盹](seated.webp)

看第二排前两个动作，比较容易看清这条毯子是怎么动的。

晃脚的时候，一只脚先往上踢，另一只脚晚 0.72 秒跟上。哪只脚在动，毯子就从哪边鼓起来。裹毯子的时候，脚还在原处，动的是两只手抓住的上沿。

所以我把毯子分成三个地方来控制。[动作程序](../../desktop/bapet/gestures.py)里，抬脚和同一侧的下摆共用一条随时间变化的曲线，双手抬起和上沿升高也用同一套时间安排。[针织毯的着色器](../../desktop/bapet/knit.py)拿到上沿的高度和左右脚的动作幅度以后，逐点调整网格，膝盖前面的褶子也跟着变。

## 把原来的动作放到轮椅上

![掩嘴轻笑、扶着轮椅回望、灵光一闪、搓手取暖、舒展双臂、裹着毯子偷看](expressions.webp)

第一排三个动作借用了原模型里的手部轨迹。右键菜单再往下翻，有四组共 29 个原始动画片段。鼠标放在菜单项上能看到英文名，可以跟桌宠的动作对着看。

| 桌宠里的动作 | 借用的片段 | 取了哪部分动作 |
|---|---|---|
| 掩嘴轻笑 | `Cafe_Reaction` | 手腕相对头的位置和手指的朝向。日鞠低头笑的时候，手还能挡在嘴边。 |
| 扶着轮椅回望 | `Cafe_Walk` | 手扶轮椅时的落点。回头的角度另外算，轮椅留在原地。 |
| 灵光一闪 | `Exs_Cutin_04` | 抬手时手腕相对头的位置。换到坐姿后调整手的高度，让食指朝上。 |

三个动作都沿用当前坐姿里轮椅和骨盆的位置。手够不够得着、胳膊肘往哪边弯，由肩膀的位置和两段手臂的长度决定。

## 键盘前的小日鞠和竖版立绘

| [3D 小日鞠，10 秒视频](../../HimariLive/Himari-Hands.mp4) | [竖版立绘，9 秒视频](Himari-Demo.mp4) |
|:---:|:---:|
| ![打字、移动鼠标、回到键盘](hands.webp) | ![转头、眨眼和嘴型](portrait.webp) |

两段视频都能关着摄像头复现。左边是[直播工作台](../../HimariLive/)的「动作测试」。想让她跟着你动，选「3D 小日鞠」，勾选「键鼠联动」。[输入程序](../../HimariLive/desk_input.py)记住最后用的是键盘还是鼠标，停下来时右手就留在那里。

右边是 [Qt 立绘渲染器](../../desktop/bapet/himari_rig.py)画出来的。按[构建说明](../../README.md#从源码构建)生成 Windows 应用，退出已经运行的桌宠，再从项目根目录执行下面这条命令。

```powershell
& '.\desktop\dist\明星日鞠EE\明星日鞠EE.exe' --mode demo --model '.\desktop\artwork\Himari.png'
```

## 横版立绘

![横版日鞠立绘低头看键盘，手指按键并点击鼠标](desk.webp)

这张图的键盘和鼠标原本就画在立绘里。要让手指按到画好的键上，我给手指单独设了控制点。[这段动作](../../desktop/bapet/face_pose.py)长 14 秒，里面排好了她什么时候低头、眨眼，哪根手指按键，什么时候点鼠标。一共有三根手指参与敲键盘。横版场景用下面的脚本单独导出，工作台里跟着你打字的是前面的 3D 模型。

## 图片、模型和源码

两张图都叫 `Himari.png`。用之前先看尺寸，方图给网页工作台用，竖图给 Windows 独立立绘演示用。两张图上的眼睛和嘴位置不同，各自配了一套控制点。

| 文件 | 里面有什么 | 相关代码 |
|---|---|---|
| [Himari.glb](../../HimariLive/assets/Himari.glb) | 桌宠和直播共用的模型，含 16 个网格、18 张内嵌图像、29 个动画片段 | [读取模型](../../desktop/bapet/models.py)、[OpenGL 渲染](../../desktop/bapet/renderer.py)、[Three.js 角色](../../HimariLive/assets/chibi.js) |
| [方图，1254 × 1254](../../HimariLive/assets/Himari.png) | 工作台和 OBS 里的「大日鞠」，也用作应用图标 | [面部网格](../../HimariLive/assets/rig.js)、[眼睛和嘴的表情](../../HimariLive/assets/expressions.js) |
| [竖图，1122 × 1402](../../desktop/artwork/Himari.png) | Qt 独立演示和立绘面捕用的半身像 | [载入立绘](../../desktop/bapet/portrait.py)、[控制姿态](../../desktop/bapet/face_pose.py) |
| [横图，1402 × 1122](../../desktop/artwork/Himari-Desk.png) | 显示器、键鼠和日鞠都在同一张图里 | [脸部和手指控制](../../desktop/bapet/himari_rig.py) |
| [3D 键盘、鼠标和桌垫](../../HimariLive/assets/desk.js) | Three.js 在运行时生成桌面物件和材质，手指按下时相应的键帽也会动 | [动作和姿势](../../HimariLive/assets/motion.js) |

## 自己导出动图

在 Windows 上用构建桌宠时创建的 Python 环境，再装一个支持 `libwebp_anim` 的 FFmpeg。动作名称用系统的微软雅黑粗体显示。回到项目根目录，运行下面两行。

```powershell
Set-Location desktop
& .\.venv\Scripts\python.exe -B -m scripts.render_gallery ..\work\gallery
```

[导出脚本](../../desktop/scripts/render_gallery.py)调用桌宠的 OpenGL 渲染器，每秒画 15 帧。输出目录里会有两张各含六个动作的动图和一张横版桌面动图。遇到同名文件，FFmpeg 会停止写入。要保留两次导出的结果，第二次运行时换个目录。

[项目首页](../../README.md)的三张小动图截取自各自链接的无声视频。要找其他实现，可以从[桌宠源码](../../desktop/bapet/)或[项目文件说明](../项目文件说明.md)查起。

角色、模型和立绘归原权利人所有，限个人使用。[MIT 许可](../../LICENSE)适用于相应源码。第三方组件的许可见 [HimariLive/licenses](../../HimariLive/licenses/) 和 [OpenSeeFace](../../desktop/resources/openseeface/LICENSE)。
