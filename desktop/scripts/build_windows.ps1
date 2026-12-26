param(
    [string]$PythonPath,
    [string]$ArtifactDirectory
)

$ErrorActionPreference = 'Stop'
$desktop = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$artifacts = if ($ArtifactDirectory) { (New-Item -ItemType Directory -Path $ArtifactDirectory -Force).FullName } else { $desktop }
if ($PythonPath) { $PythonPath = (Resolve-Path -LiteralPath $PythonPath).Path }
$previousCache = $env:PYINSTALLER_CONFIG_DIR
Push-Location -LiteralPath $desktop
try {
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
    Write-Output $program
} finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    Pop-Location
}
