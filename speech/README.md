# 给日鞠的台词配普通话

手头已经有语音包的话，右键单击日鞠，选「日鞠语音」里的「选择语音包」，打开 `voice-packs/himari-cn/日鞠语音包.json` 就行。这个文件只记着每句台词对应哪段录音。换电脑时，旁边的 `clips` 文件夹也得一起复制，录音都在里面。

这套语音包把台词提前录成了 24 kHz、单声道的 FLAC 文件。单击日鞠，听到的是本地录音，所以平时开着桌宠，电脑上用不着再跑一个语音模型。开场、续话和问候都有对应录音，颜文字留在气泡里。桃信回复和主动消息只显示文字。音量和静音也在「日鞠语音」里调。

源码压缩包里有配音程序和每句台词的设置。想自己生成整套录音，还要另外准备语音模型、日语参考录音和普通话示范。

## 日语和普通话两套录音各用在哪儿

配中文台词时，我把音色和发音分开处理了。比如一句话里有中日文都用的汉字，想保留的是日鞠说话的音色，至于这句话怎么念、在哪儿停顿，得给模型听一遍普通话。

我先用 Qwen3-TTS-12Hz-0.6B-Base 从七段日语原声里提取说话人向量，也就是用一组数字描述说话人的音色。用这些向量试读普通话，先挑出第 1、33 句作示范。现在的配置还用到了第 2、101 句。

合成时，程序拿普通话示范的录音和文字做成一组提示，再把其中的说话人向量换成对应语气的日语原声向量，语言设为 `Chinese`。这里直接用现有模型生成声音，模型参数保持不变。

[Qwen3-TTS 技术报告第 3.3 节](https://arxiv.org/pdf/2601.15621#page=5)分别介绍了只提供说话人向量、同时提供录音和文字的用法。[CosyVoice 3 第 5.2.2 节](https://arxiv.org/pdf/2505.17589#page=12)讨论了中日共用汉字对跨语言合成的影响。上面那几句普通话示范是根据这个项目的试读结果挑的。

## 先把台词和录音对上

台词从 1 开始编号。先读 `desktop/resources/日鞠台词.txt`，每句开场后面如果有续话，续话也占一个编号。读完再接着读 `日鞠问候.txt`。所以 90 句开场加上 20 句续话，第一句问候排到第 111 句。再算上 16 句问候，一共要配 126 句。

| 位置 | 需要准备的内容 |
|---|---|
| `work/jp-references` | 七段日语参考录音，每段对应一种语气 |
| `work/references.json` | 以语气名为键，每项依次填写录音文件名和这段日语的原文 |
| `work/new-trial` | 第 1、33 句普通话示范，文件名分别是 `speaker-tease-1.wav` 和 `speaker-bright-33.wav` |
| `work/guide-trial` | 第 2、101 句普通话示范，分别是 `chat-tease-2.wav` 和 `chat-quiet-101.wav` |
| `speech/delivery.json` | 每句话用哪种语气、参照哪句普通话。只想改念法可以改 `reading`，单句补录的随机种子基数填在 `retakes` 里 |

日语参考和普通话示范都用 24 kHz 单声道录音。即使只选一句试听，脚本也会先检查配置里的示范文件，四段普通话都要备齐。

## 生成语音包

配音用 Python 3.11、支持 CUDA 的 PyTorch 和 `requirements-qwen.txt` 里的依赖。把环境变量 `HIMARI_SPEECH_HOME` 设为语音开发目录，里面的 `voice` 是 Python 虚拟环境。下面的命令按离线模式运行，先把 Qwen3-TTS-12Hz-0.6B-Base 模型放到这个目录下的 `models` 文件夹里。

在项目根目录打开 PowerShell，执行下面这段命令。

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

每批最多生成两句，Windows 下程序会把自己的运行优先级调到比正常低一档。中途停下，重新执行同一条命令，已经生成且设置没变的录音可以接着用。只想听几句时，换个输出目录，在最后一行末尾加 `--only` 和句子编号，用空格隔开。只生成部分台词时，索引文件叫 `选句.json`。

## 改过台词以后

比如在第 2 句和第 3 句之间插入一条开场，原来排第 3 的就成了第 4，后面的编号也都跟着变了。先核对语气分组和示范句编号。如果示范句的内容也变了，换掉对应的示范录音。最后再更新 `bank_sha256`，否则程序会提示台词或顺序有变化。

计算这个摘要时，去掉续话开头的箭头和空格，保留气泡里显示的完整原文，包括颜文字。各句之间放一个换行符，最后一句后面不加换行。按 UTF-8 编码，对结果计算 SHA-256。

上次制作的语音包里，第 20、53、118 句开头有杂音，分别剪掉了 380、740、690 毫秒。重新合成以后，开头的空白和杂音可能变长也可能变短，得听过再剪。`日鞠试听.wav` 里依次放的是第 1、2、62 句。

## 用来做对照的另一套配音

对照包放在 `voice-packs/himari`。这里先用 Kokoro 1.1 中文模型念出台词，再用 OpenVoice V2 转换音色。`training.json` 里记着训练音色时截取录音的起点，另外列了六段单独用来验证的片段。程序和依赖见 `train.py`、`render.py`、`requirements.txt`。

| 位置 | 文件放法 |
|---|---|
| `work/OpenVoice` | myshell-ai/OpenVoice 源码，版本 `74a1d147b17a8c3092dd5430504bd83ef6c7eb23` |
| `work/converter` | 从 myshell-ai/OpenVoiceV2 取出 `converter/config.json` 和 `converter/checkpoint.pth`，后一个文件另存为 `v2.pth` |
| `work/mandarin` | 从 onnx-community/Kokoro-82M-v1.1-zh-ONNX 取出 `onnx/model_int8.onnx`、`tokenizer.json`、`voices/zf_001.bin`，三个文件直接放在这一层 |
| `work/speech` | 这套训练和合成程序用的 Python 虚拟环境 |
