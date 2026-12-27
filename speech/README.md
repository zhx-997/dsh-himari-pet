# 普通话配音与语音包

桌宠通过 Qt Multimedia 播放本地录音，也可调用本机语音合成服务。配音适用于单击触发的开场、续话和问候。桃信回复和主动消息只显示文字。源码包包含台词、配音配置和生成程序，模型权重、参考录音和成品语音包需另行准备。

## 运行时加载

从主窗口「语音」或右键「日鞠语音」进入「选择语音包」，打开 UTF-8 编码的 JSON 文件。完整语音包的索引为 `voice-packs/himari-cn/日鞠语音包.json`，音频位于同级 `clips` 目录。复制或部署时需保留相对路径。播放预生成录音时无需启动合成模型。

### 最小配置

以下示例为[台词库](../desktop/resources/日鞠台词.txt)中的第一句开场配置配音。将 `01.wav` 与 `语音包.json` 放在同一目录，加载索引后，抽到这句台词时会播放对应录音。

```json
{
  "clips": {
    "今天的作战计划已经算好了哦。老师，想看看日程表吗？": "01.wav"
  }
}
```

| 字段 | 约束 |
|---|---|
| `clips` | 以台词为键、音频相对路径为值。支持 WAV、MP3、OGG 和 FLAC。文件必须位于语音包目录内。匹配时先查原文，再查去掉颜文字的文本 |
| `endpoint` | 带端口的本机 HTTP 地址，主机限 `127.0.0.1` 或 `::1`。服务接收含 `text` 字段的 POST JSON，返回 HTTP 200 和 WAV 音频 |

至少配置一条录音或一个服务地址。两者同时存在时，[播放器](../desktop/bapet/himari_voice.py)优先匹配已有录音。音量和静音设置由主窗口与右键菜单共用。

**分发前检查录音目录。** 构建时若 `voice-packs/himari-cn/` 下存在 `日鞠语音包.json`，打包脚本会将索引和整个 `clips` 目录一并复制到应用目录。

## 离线批量合成

[合成程序](clone.py)使用 Qwen3-TTS-12Hz-0.6B-Base 推理，模型参数保持不变。程序从七段日语参考录音中提取说话人向量，用普通话示范录音与对应文本构造发音提示，再将提示中的说话人向量替换为目标语气的向量。合成语言设为 `Chinese`。

日语录音提供音色，普通话示范提供发音与节奏。当前配置采用试读中的第 1、33 句作为主要示范，另用第 2、101 句处理特定台词。相关方法见 [Qwen3-TTS 技术报告第 3.3 节](https://arxiv.org/pdf/2601.15621#page=5)和 [CosyVoice 3 第 5.2.2 节](https://arxiv.org/pdf/2505.17589#page=12)。

### 输入文件

台词从 1 开始编号。[台词读取程序](clone.py)先读 `desktop/resources/日鞠台词.txt`，续话紧跟对应的开场并独立编号，再读 `日鞠问候.txt`。默认的 90 句开场和 20 句续话占第 1 至 110 号，16 句问候占第 111 至 126 号。

| 路径 | 内容 |
|---|---|
| `work/jp-references` | 七段日语参考录音，每段对应一种语气 |
| `work/references.json` | 以语气名为键，每项依次保存文件名和日语原文 |
| `work/new-trial` | 第 1、33 句示范，分别为 `speaker-tease-1.wav`、`speaker-bright-33.wav` |
| `work/guide-trial` | 第 2、101 句示范，分别为 `chat-tease-2.wav`、`chat-quiet-101.wav` |
| [speech/delivery.json](delivery.json) | 语气分组、示范句映射与补录设置。`reading` 覆盖朗读文本，`retakes` 指定单句补录的随机种子基数 |

参考录音与示范录音均采用 24 kHz 单声道。即使使用 `--only` 生成选定台词，程序也会读取全部四段示范文件。

### 环境与执行命令

准备 Python 3.11、支持 CUDA 的 PyTorch 和 [requirements-qwen.txt](requirements-qwen.txt) 中的依赖。环境变量 `HIMARI_SPEECH_HOME` 指向语音开发目录，子目录 `voice` 存放 Python 虚拟环境，`models` 存放已下载的模型。以下命令启用离线模式，在项目根目录的 PowerShell 中执行。

```powershell
$root = $env:HIMARI_SPEECH_HOME
if (!$root) { throw '请先把 HIMARI_SPEECH_HOME 设为包含 voice 环境和 models 目录的语音开发目录' }
$env:PYTHONPATH = "$root\voice\Lib\site-packages;$PWD\work\speech\Lib\site-packages;$PWD\desktop;$PWD\speech"
$env:NUMBA_CACHE_DIR = "$PWD\work\cache\numba"
$env:CUDA_MODULE_LOADING = 'EAGER'
$env:HF_HUB_OFFLINE = '1'
$env:OMP_NUM_THREADS = '2'
$env:MKL_NUM_THREADS = '2'
$env:OPENBLAS_NUM_THREADS = '1'
& "$root\voice\Scripts\python.exe" -B speech/studio.py --model "$root\models\Qwen3-TTS-12Hz-0.6B-Base" --out voice-packs/himari-cn --batch 2
```

[生成脚本](studio.py)每批处理 1 至 2 句，Windows 下采用低于正常的进程优先级。重新执行时可复用输入与设置未变化的录音。单独试听时将 `--out` 指向独立目录，在命令末尾追加 `--only` 及以空格分隔的台词编号。部分生成的索引为 `选句.json`。

### 输出检查与台词更新

程序在写入索引前逐条解码 FLAC，检查采样率为 24 kHz、声道数为 1、时长大于 1 秒且小于 18 秒、幅值绝对值不超过 0.999。完整索引中的条目数需与台词数量一致。

修改台词或顺序后，重新核对语气分组、示范句编号与录音内容，再更新 `bank_sha256`。计算摘要前去掉续话标记及其后的空格，保留颜文字。各句之间使用一个换行符，末尾不加换行，按 UTF-8 编码后计算 SHA-256。

已有配音的剪辑记录中，第 20、53、118 句分别剪除了开头 380、740、690 毫秒的杂音。重新合成后需按实际波形确定剪辑位置。历史试听文件 `日鞠试听.wav` 依次包含第 1、2、62 句。

## 对照方案

对照程序先使用 Kokoro 1.1 中文模型生成普通话，再使用 OpenVoice V2 转换音色。输出目录为 `voice-packs/himari`。`training.json` 记录训练片段和六段独立验证片段的起点。实现与依赖见 [train.py](train.py)、[render.py](render.py) 和 [requirements.txt](requirements.txt)。

| 目录 | 依赖文件 |
|---|---|
| `work/OpenVoice` | myshell-ai/OpenVoice 源码，版本 `74a1d147b17a8c3092dd5430504bd83ef6c7eb23` |
| `work/converter` | myshell-ai/OpenVoiceV2 的 `converter/config.json` 与 `converter/checkpoint.pth`，后者另存为 `v2.pth` |
| `work/mandarin` | onnx-community/Kokoro-82M-v1.1-zh-ONNX 的 `onnx/model_int8.onnx`、`tokenizer.json`、`voices/zf_001.bin`，直接放入该目录 |
| `work/speech` | 对照方案的训练与合成环境 |
