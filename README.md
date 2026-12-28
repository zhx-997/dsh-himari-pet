# BA pet · 明星日鞠EE

明星日鞠EE 是基于 [BApet v1.0.0](https://github.com/kagdakj/BApet/releases/tag/v1.0.0) 开发的 Windows 桌宠应用。桌宠与直播工作台共用一套 3D 角色模型，分别使用 ModernGL 和 Three.js 渲染。直播工作台支持键鼠联动、单人面部捕捉和 OBS 透明输出。双击桌宠即可打开桃信，接着桌宠刚说的台词聊天。切换千问和 Codex 时，桃信会分别保留两边的会话和草稿。

| 轮椅桌宠 | 键鼠联动 | 桃信 |
|:---:|:---:|:---:|
| [![挥手和裹毯子](docs/media/pet.webp)](docs/media/Himari-Gestures.mp4) | [![打字和操作鼠标](docs/media/hands.webp)](HimariLive/Himari-Hands.mp4) | [<img src="https://zhx-997.github.io/figures/momotalk.png" width="330" alt="桃信聊天窗口，示例对话">](#桃信) |
| [待机动作 · 34 秒](docs/media/Himari-Gestures.mp4) | [键鼠切换 · 10 秒](HimariLive/Himari-Hands.mp4) | [会话与模型切换](#桃信) |

## 软件架构

<img src="docs/architecture.svg" width="100%" alt="明星日鞠EE软件架构。PySide6 管理桌宠和桃信。工作台通过 HimariLive 向 OBS 发送动作参数，向桌面悬浮窗发送透明图像。">

**图 1　软件组件与数据流。** 黑色实线表示控制调用或数据传递，红色虚线表示返回数据。桌面应用通过 Qt WebEngine 加载工作台，独立模式由浏览器加载同一页面。两种模式都在本机完成面部识别。[SVG 原图](docs/architecture.svg) · [LaTeX/TikZ 源码](docs/architecture.tex) · [编译方法](docs/media/README.md#架构图导出)

[桌面控制器](desktop/bapet/studio.py)负责窗口、托盘和功能开关。[模型管理器](desktop/bapet/models.py)加载 [Himari.glb](HimariLive/assets/Himari.glb)，[桌宠渲染器](desktop/bapet/renderer.py)根据骨骼姿态和毯子形变生成透明图像。直播工作台在网页内识别面部关键点，计算表情和姿态，再将结果发送给 [HimariLive 本机服务](HimariLive/start.py)。

OBS 的 `/obs` 页面订阅动作参数，在浏览器源内重新渲染角色。桌面悬浮窗直接显示工作台渲染的透明图像。两条输出路径都不传输摄像头原始画面。

| 组件间接口 | 传输内容 | 实现 |
|---|---|---|
| 工作台 → 本机服务 · `POST /pose` | 提交姿态、模型选择、缩放和键鼠模式。启用联动后，服务返回最新的键鼠状态。 | [控制页](HimariLive/assets/controller.js)、[输入采集](HimariLive/desk_input.py) |
| 本机服务 → OBS · `GET /events` | OBS 输出页发起订阅，服务通过 SSE 事件流推送动作参数和键鼠状态。 | [OBS 输出页](HimariLive/assets/source.js) |
| 工作台 → 本机服务 · `POST /overlay` | 提交预乘 Alpha 的 BGRA 像素。服务转交给 Win32 悬浮窗，有窗口操作时返回命令。 | [悬浮窗](HimariLive/overlay.py) |
| 桃信 → DSH 或 Codex CLI | 千问通过本机 HTTP 插件收发消息。Codex 通过子进程的标准输入和输出收发提示与结果。 | [聊天窗口](desktop/bapet/himari_chat.py)、[DSH 插件](dsh-plugin/README.md)、[Codex 调用](desktop/bapet/himari_codex.py) |

## 运行环境

从 GitHub 下载源码并完整解压，或克隆仓库。以下命令均在包含 `desktop` 和 `HimariLive` 的项目根目录中执行。

| 运行方式 | 环境与依赖 | 功能范围 |
|---|---|---|
| 独立工作台 | Windows，Python 3.9 及以上，支持 WebGL 2 和 WebAssembly SIMD 的 Edge 或 Chrome | 3D 键鼠联动、2.5D 立绘、面捕、悬浮窗和 OBS 输出 |
| Windows 桌面应用 | 64 位 Windows，Python 3.14 及 `py` 启动器，PowerShell 7，Windows 10 或 11 SDK，.NET Framework 4.x 编译器，支持 OpenGL 3.3 和 WebGL 2 的显卡驱动 | 轮椅桌宠、台词气泡、桃信、配音及内嵌工作台 |

### 独立工作台

双击 [HimariLive\Start.cmd](HimariLive/Start.cmd)，或在 PowerShell 中执行以下命令。服务使用 Python 标准库，网页、运行库和模型均随仓库提供。

```powershell
py -3 -B .\HimariLive\start.py
```

启动后，工作台循环播放 10 秒的预设动作。要验证真实键鼠输入，先点「停止测试」，再选择「3D 小日鞠」，勾选「键鼠联动」和「桌面悬浮窗」。滚动鼠标后，右手应停留在鼠标上，下一次键盘输入后返回键盘。此过程无需摄像头。

独立工作台默认使用本机端口 `19483`，桌面应用使用 `19484`。接入 OBS 时，从当前工作台的「OBS 透明画面」复制地址，添加宽高均为 900 像素的「浏览器」来源。保留工作台和本机服务运行。[面捕校准、输出参数与故障排查](HimariLive/README.md)

## 从源码构建

首次构建会创建 `desktop\.venv`，联网安装[运行依赖](desktop/requirements.txt)和[打包依赖](desktop/requirements-build.txt)，再用 PyInstaller 生成应用。[FaceBox 编译脚本](desktop/scripts/build_face.py)使用 Windows SDK 的 `Windows.winmd` 和 .NET Framework 编译器构建 [C# 人脸检测程序](desktop/packaging/FaceBox.cs)。

```powershell
py -3.14 --version
pwsh -File .\desktop\scripts\build_windows.ps1
```

构建完成后运行主程序。首次启动时，主窗口与轮椅桌宠同时显示。部署时保留整个 `明星日鞠EE` 目录，程序从同目录的 `_internal` 加载运行库和模型。

```powershell
& '.\desktop\dist\明星日鞠EE\明星日鞠EE.exe'
```

## 桌宠交互与动作

| 操作 | 行为 |
|---|---|
| 左键拖动、右键「暂停桌宠移动」 | 调整桌宠位置或停止自动移动。暂停移动时仍可播放待机动作。 |
| 光标悬停 | 桌宠处于空闲状态且气泡已关闭时，悬停约 0.65 秒可触发歪头。再次触发需移开光标，触发间隔至少 22 秒。 |
| 右键「播放动作」 | 可选择 12 个待机动作，也可按四个分组播放模型原有的 29 个片段。 |
| 单击 | 从本地台词库抽取开场或问候。在气泡消失前再次单击，有续话时显示下一句。 |
| 双击 | 打开桃信。内置台词显示后 60 秒内打开桃信，随后 90 秒内发送的第一条消息会附带该台词。自编和导入的台词不自动引用。 |

[动作模块](desktop/bapet/gestures.py)将原片段中的局部轨迹应用到当前坐姿。例如「掩嘴轻笑」从 `Cafe_Reaction` 提取手腕相对头部的位移，换算到当前头部坐标后，通过双骨骼逆向运动学求解肘部位置。轮椅和骨盆保持原位。[毯子着色器](desktop/bapet/knit.py)分别接收上沿抬升量和左右脚的动作幅度，使下摆随两脚错开 0.72 秒移动。

[动作演示与美术资源](docs/media/README.md)包含全部待机动作、三张立绘、模型文件、渲染源码和动图导出命令。

## 可选功能与数据范围

### 桃信

在主窗口或右键菜单的「桃信模型」中选择后端。两种后端分别保存会话，切换时各自保留本次运行中未发送的草稿。桌宠、面捕和键鼠联动均可独立运行。

| 后端 | 接入条件 | 发送给模型服务的内容 |
|---|---|---|
| 千问（默认） | 安装 Node.js 与 Windows 版 DeepSeek Harness（DSH），按[插件说明](dsh-plugin/README.md)配置支持 `Qwen4-35B-A3B` 的服务，执行 `node scripts/install-dsh.cjs`。 | 当前消息、角色设定和必要的对话上下文。工具操作需要确认时，桃信显示「允许一次」和「拒绝」。 |
| Codex | 安装并登录 Codex CLI，账号需要 `gpt-6.3-astra` 调用权限。 | 当前消息、近期桃信对话，以及从本机 Codex 和 DSH 近期会话中选取的片段。[筛选逻辑](desktop/bapet/himari_memory.py)过滤常见凭据、联系方式与路径。 |

**Codex 的主动消息会消耗账号额度。** 新安装时两类提醒默认勾选，切换到 Codex 后生效。「生活与二次元」每 5 分钟检查一次，「工作」每 7 分 30 秒检查一次，合计每小时最多安排 20 次主动请求。未显示提醒的请求也可能消耗额度。

在「桃信模型」中取消两项勾选可停止定时请求。切回千问或关闭桌宠也会暂停主动消息。**关闭定时请求后，手动使用 Codex 仍会选取近期会话片段。**

<details>
<summary>提醒规则与本地存储</summary>

生活和二次元提醒从最近 30 天的候选会话中选题，工作提醒主要使用最近 7 天的任务。主动请求可以搜索网页。设置本地环境变量 `HIMARI_NOTICE_DOMAIN` 后，工作提醒可查询指定公开站点的公告，查询时会将域名传给 Codex。未设置时跳过站点查询。

同时到期时优先显示工作提醒。气泡在 45 秒后收成信封，单击信封重新展开，单击气泡打开桃信。带来源的消息可在桃信中查看原文。

DSH 管理千问的会话和工作区记忆。Codex 对话保存在 `%LOCALAPPDATA%\DSHHimariPet\桃信\codex.sqlite`，应用日志位于 `%LOCALAPPDATA%\DSHHimariPet\logs`。

</details>

### 台词与配音

首次启动后，应用从 `%APPDATA%\DSHHimariPet` 读取 `日鞠台词.txt` 和 `日鞠问候.txt`。默认包含 90 句开场、20 句续话和 16 句问候。文本采用 UTF-8 编码，每行一句，续话以 `↳` 和一个空格开头。通过「导入日鞠台词…」添加的文本单独保存为 `日鞠游戏台词.txt`。

源码包默认以文字气泡显示台词。通过主窗口「语音」或右键「日鞠语音」加载本地语音包后，单击可播放配音。桃信和主动消息仅显示文字。[语音包格式与批量合成](speech/README.md)

### 摄像头

面捕只在获得本次授权后启动。摄像头图像在本机处理。隐藏悬浮窗或收起到托盘时，已启动的面捕会继续运行。停止采集需选择「关闭面捕和悬浮窗」，或在浏览器工作台点击「关闭面捕」。

## 验证

构建完成后，可用下列命令离线检查 FaceBox 进程通信、OpenSeeFace 推理和立绘渲染。检查不打开摄像头。进程退出码为 `0` 表示通过，失败时查看应用日志。

```powershell
$app = '.\desktop\dist\明星日鞠EE\明星日鞠EE.exe'
$check = Start-Process -FilePath $app -ArgumentList '--check-live','--mode','demo','--model','desktop/artwork/Himari.png' -WindowStyle Hidden -Wait -PassThru
$check.ExitCode
```

以下命令运行 25 项 Python 测试和 3 项 Node.js 测试，覆盖模型动作、键鼠切换、台词、聊天排版、桌面提醒和工作台姿态。Python 测试使用构建环境，姿态测试需要 Node.js。

```powershell
$env:PYTHONPATH = "$PWD\desktop;$PWD"
$env:HIMARI_TEST_SCRATCH = (New-Item -ItemType Directory -Force .\work\tests).FullName
& .\desktop\.venv\Scripts\python.exe -B -m unittest desktop.tests.test_gestures desktop.tests.test_desk_input desktop.tests.test_dialogue desktop.tests.test_chat_layout desktop.tests.test_desktop_notice
node --test desktop/tests/test_posture.cjs
```

## 源码和许可

[桌宠源码](desktop/bapet/) · [直播工作台](HimariLive/) · [测试用例](desktop/tests/) · [文件说明](docs/项目文件说明.md) · [开发日志](docs/开发日志.md)

[MIT 许可](LICENSE)适用于相应源码。角色、模型和立绘归原权利人所有，美术资源限个人使用。第三方组件许可见 [HimariLive/licenses](HimariLive/licenses/) 和 [OpenSeeFace](desktop/resources/openseeface/LICENSE)。
