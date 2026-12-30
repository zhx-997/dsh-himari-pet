param(
    [string]$PackageDirectory = (Join-Path $PSScriptRoot '../updates'),
    [string]$Destination = (Join-Path $PSScriptRoot '../dist/versions'),
    [switch]$Launch
)
$ErrorActionPreference = 'Stop'
$manifest = Get-Content -LiteralPath (Join-Path $PackageDirectory 'Himari-release.json') -Raw -Encoding utf8 | ConvertFrom-Json
if ($manifest.version -notmatch '^\d+\.\d+\.\d+$' -or $manifest.file -cne "Himari-$($manifest.version)-windows-x64.zip") {
    throw '安装包名称或版本无效'
}
$root = (New-Item -ItemType Directory -Force -Path $Destination).FullName
$active = Join-Path $root 'current.json'
$version = [version]$manifest.version
$previous = $null
if (Test-Path -LiteralPath $active) {
    $previous = Get-Content -LiteralPath $active -Raw -Encoding utf8 | ConvertFrom-Json
    if ([version]$previous.version -gt $version) { throw '已安装的版本较新，停止降级' }
}
$path = Join-Path $root $version.ToString()
$exe = Join-Path $path '明星日鞠EE.exe'
if (-not $previous -or [version]$previous.version -lt $version) {
    $archive = Join-Path $PackageDirectory $manifest.file
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $manifest.sha256) { throw '压缩包校验失败' }
    $stage = Join-Path $root ([guid]::NewGuid().ToString())
    if (Test-Path -LiteralPath $path) { throw '目标目录已存在，保留原文件' }
    [System.IO.Compression.ZipFile]::ExtractToDirectory($archive, $stage)
    $marker = Get-Content -LiteralPath (Join-Path $stage '_internal/version.txt') -Raw
    if ($marker.Trim() -cne $version.ToString()) { throw '安装包内部版本不匹配' }
    $check = Start-Process -FilePath (Join-Path $stage '明星日鞠EE.exe') -ArgumentList '--check-assistant' -WindowStyle Hidden -PassThru -Wait
    if ($check.ExitCode -ne 0) { throw '离线自检失败，保留当前版本' }
    $actual = (Resolve-Path -LiteralPath $stage).Path
    if ([System.IO.Path]::GetDirectoryName($actual) -ne $root -or [System.IO.Path]::GetDirectoryName($path) -ne $root) {
        throw '安装目录超出目标范围'
    }
    Move-Item -LiteralPath $actual -Destination $path
    $manifest | ConvertTo-Json | Set-Content -LiteralPath "$active.new" -Encoding utf8
    [System.IO.File]::Move("$active.new", $active, $true)
} elseif ($previous.sha256 -ne $manifest.sha256) {
    throw '同版本的安装包已变化，请核实发布版本'
}
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw '未找到主程序' }
if ($Launch) { Start-Process -FilePath $exe }
Write-Output $exe
