# 给本机 Codex 的运行与验收说明

目标是在 Windows 本机启动并检查这个独立的日鞠面捕版。无需覆盖正在维护的旧工程。保持本机用户现有规则，不使用 Computer Use，不发布或推流。

1. 解压后在本文件所在目录检查 Python 和模型文件。使用 PowerShell 运行 `py -3 -B .\start.py`，没有 py 启动器时可用 `python -B .\start.py`。也可直接打开 Start.cmd。保持进程运行。成功时会自动打开本机控制页。若浏览器没有打开，可执行 `Start-Process 'http://127.0.0.1:19483/'`。
2. 检查 `Invoke-RestMethod 'http://127.0.0.1:19483/status'` 返回的 app 为 himari-live-v1，desktop 为 True，overlayError 为 False。若端口已有服务，检查是否为本程序，避免重复启动。浏览器输出页地址为 http://127.0.0.1:19483/obs ，用 `Start-Process 'http://127.0.0.1:19483/obs'` 可做独立预览。此时 sources 应增加，单纯访问控制页不会增加。
3. 启动脚本默认打开 `/?preview=1`，先演示 10 秒循环，摄像头和真实键鼠联动关闭。检查两套皮套切换与透明输出同步。小日鞠应双手分区打字、拇指按空格、右手移动和点击鼠标，然后回到键盘。勾选「键鼠联动」后分别检查打字、移动、点击和停顿。仅核对节奏，不采集键名或输入文本。
4. 用户点「开启面捕」并允许摄像头后，戴眼镜平视，睁眼、闭嘴完成 9 帧校准。检查静止时眼口是否稳定，再核对眨眼、微笑、说话、转头、回正和切换窗口后的表现。单眼受干扰时检查「眼镜防抖」的联动提示。测试不录制或传回相机原画。
5. 检查 Windows 悬浮窗位置、缩放、透明区域穿透和角色拖动。分别记录面捕识别耗时、浏览器预览与 OBS 浏览器源的实际帧率。没有运行 OBS 时只报告已测的部分。保留控制页，不启动推流。

本机服务、悬浮窗与输入节奏分别由 `start.py`、`overlay.py` 和 `desk_input.py` 管理。`assets` 中的 `tracking.js` 和 `landmarks.js` 调用本地 MediaPipe 模型，`motion.js` 负责校准和滤波。`chibi.js` 和 `desk.js` 控制三维模型与手部动作，`rig.js` 和 `expressions.js` 控制大日鞠。工作台由 `index.html` 和 `controller.js` 驱动，透明输出由 `obs.html` 和 `source.js` 驱动。
