param(
    [Parameter(Mandatory)][string]$ApplicationDirectory,
    [Parameter(Mandatory)][string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
$app = (Resolve-Path -LiteralPath $ApplicationDirectory).Path
$target = (New-Item -ItemType Directory -Force -Path $OutputDirectory).FullName
$program = Join-Path $app '明星日鞠EE.exe'
if (-not (Test-Path -LiteralPath $program -PathType Leaf)) { throw '应用不完整' }
if (Test-Path -LiteralPath (Join-Path $app '_internal/voice-packs')) { throw '请使用 -Distribution 构建' }
if (Get-ChildItem -LiteralPath $app -Recurse -File | Where-Object {
    $_.Extension -in '.flac','.wav','.ogg','.mp3','.sqlite','.zstd','.log' -or
    $_.Name -in 'settings.json','bridge.json','selection.json','.env','workspace.json'
}) { throw '应用目录包含本地数据，停止打包' }
$version = (Get-Content -LiteralPath (Join-Path $app '_internal/version.txt') -Raw).Trim()
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw '版本号无效' }
$file = "Himari-$version-windows-x64.zip"
$archive = Join-Path $target $file
[System.IO.Compression.ZipFile]::CreateFromDirectory($app, $archive, [System.IO.Compression.CompressionLevel]::Fastest, $false)
$manifest = @{ version=$version; file=$file; sha256=(Get-FileHash -LiteralPath $archive).Hash }
$manifest | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $target 'Himari-release.json') -Encoding utf8
Write-Output $archive
