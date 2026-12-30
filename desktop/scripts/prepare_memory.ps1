$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$folder = (New-Item -ItemType Directory -Force -Path (Join-Path $root 'work/himari-next/bge')).FullName
$revision = '75c43b069aac4d136ba6bc1122f995fedcfd2781'
$source = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/$revision"
function Get-HimariResource([string]$Name, [string]$Remote, [string]$Hash) {
    $target = Join-Path $folder $Name
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
        $incoming = Join-Path $folder ($Name + '.' + [guid]::NewGuid() + '.part')
        $url = if ($Remote.StartsWith('https://')) { $Remote } else { "$source/$Remote" }
        Invoke-WebRequest $url -OutFile $incoming -TimeoutSec 240
        if ((Get-FileHash -LiteralPath $incoming).Hash -ne $Hash) { throw "$Name 下载校验失败" }
        Move-Item -LiteralPath $incoming -Destination $target
    }
    if ((Get-FileHash -LiteralPath $target).Hash -ne $Hash) { throw "$Name 文件校验失败" }
}
Get-HimariResource 'tokenizer.json' 'tokenizer.json' '48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26'
Get-HimariResource 'model.onnx' 'onnx/model_quantized.onnx' '15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc'
Get-HimariResource 'LICENSE' 'https://raw.githubusercontent.com/FlagOpen/FlagEmbedding/master/LICENSE' '587a673933425dbc36ec61268d3b954051b2d3ef3c9b322ede357976055ffdd5'
