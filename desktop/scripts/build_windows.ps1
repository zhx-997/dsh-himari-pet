param(
    [string]$PythonPath,
    [string]$ArtifactDirectory,
    [switch]$Distribution
)

$ErrorActionPreference = 'Stop'
$desktop = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$artifacts = if ($ArtifactDirectory) { (New-Item -ItemType Directory -Path $ArtifactDirectory -Force).FullName } else { $desktop }
if ($PythonPath) { $PythonPath = (Resolve-Path -LiteralPath $PythonPath).Path }
$previousCache = $env:PYINSTALLER_CONFIG_DIR
$previousMode = $env:HIMARI_DISTRIBUTION
Push-Location -LiteralPath $desktop
try {
    & (Join-Path $PSScriptRoot 'prepare_memory.ps1')
    $env:HIMARI_DISTRIBUTION = [int]$Distribution.IsPresent
    if (-not $PythonPath) {
        $PythonPath = Join-Path $desktop '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
            & py -3.14 -m venv (Join-Path $desktop '.venv')
            if ($LASTEXITCODE -ne 0) { throw '无法创建 Python 3.14 虚拟环境。' }
        }
        & $PythonPath -m pip install -r requirements-build.txt
        if ($LASTEXITCODE -ne 0) { throw '无法安装桌宠的构建依赖。' }
    }

    $build = Join-Path $artifacts 'build'
    $dist = Join-Path $artifacts 'dist'
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $build 'cache'
    & $PythonPath -B -m PyInstaller --noconfirm --distpath $dist --workpath $build bapet.spec
    if ($LASTEXITCODE -ne 0) { throw '桌宠的 Windows 构建失败。' }
    $program = Join-Path $dist '明星日鞠EE\明星日鞠EE.exe'
    if (-not (Test-Path -LiteralPath $program -PathType Leaf)) { throw '未生成桌宠程序。' }
    if ($Distribution -and (Test-Path -LiteralPath (Join-Path $dist '明星日鞠EE/_internal/voice-packs'))) {
        throw '分发包中包含本地录音目录'
    }
    Write-Output $program
} finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    $env:HIMARI_DISTRIBUTION = $previousMode
    Pop-Location
}
