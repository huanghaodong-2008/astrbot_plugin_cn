# CNTIR查询 · 一键安装 / 升级（Windows）
# 用法：powershell -ExecutionPolicy Bypass -File install.ps1
#       powershell -ExecutionPolicy Bypass -File install.ps1 -Zip C:\path\pkg.zip
#       powershell -ExecutionPolicy Bypass -File install.ps1 -Zip https://example.com/pkg.zip -NoPause
param(
  [string]$Zip = "",
  [string]$AstrBotDir = "",
  [switch]$NoPause
)

$ErrorActionPreference = "Stop"
$Plugin = "astrbot_plugin_cn"
$Ver    = "1.9.8"
$Url    = "https://github.com/huanghaodong-2008/astrbot_plugin_cn/releases/download/v$Ver/$Plugin-$Ver.zip"
# 没指定 AstrBot 根目录时，按脚本自身位置推断：<AstrBot>\data\plugins\<插件>
$PlugDir = $PSScriptRoot
if (-not $AstrBotDir) { $AstrBotDir = (Split-Path (Split-Path (Split-Path $PlugDir -Parent) -Parent) -Parent) }
$Dest   = Join-Path $AstrBotDir "data\plugins\$Plugin"

if (-not (Test-Path $Dest)) { throw "找不到插件目录：$Dest（用 -AstrBotDir 指定 AstrBot 根目录）" }

$t0   = Get-Date
$tmp  = Join-Path $env:TEMP ("cn-install-" + [guid]::NewGuid().ToString("N").Substring(0,8))
New-Item -ItemType Directory -Path $tmp -Force | Out-Null

Write-Host "-> 获取安装包"
$pkg = Join-Path $tmp "pkg.zip"
if ($Zip -and (Test-Path $Zip)) { Copy-Item $Zip $pkg -Force }
else {
  $u = if ($Zip) { $Zip } else { $Url }
  Invoke-WebRequest -Uri $u -OutFile $pkg -UseBasicParsing -TimeoutSec 120
}
Expand-Archive -LiteralPath $pkg -DestinationPath (Join-Path $tmp "x") -Force
$src = Join-Path $tmp "x\$Plugin"
if (-not (Test-Path (Join-Path $src "metadata.yaml"))) { throw "包结构不对：缺 $Plugin/metadata.yaml" }
$newVer = (Get-Content (Join-Path $src "VERSION") -ErrorAction SilentlyContinue) -join ""

Write-Host "-> 备份当前版本"
$oldVer = (Get-Content (Join-Path $Dest "VERSION") -ErrorAction SilentlyContinue) -join ""
$bkRoot = Join-Path $AstrBotDir "plugin_backups"
New-Item -ItemType Directory -Path $bkRoot -Force | Out-Null
$bk = Join-Path $bkRoot ("$Plugin.v$oldVer-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
Copy-Item $Dest $bk -Recurse -Force

Write-Host "-> 覆盖文件（保留 _core\config.json）"
Copy-Item (Join-Path $src "*") $Dest -Recurse -Force
foreach ($d in @("__pycache__", "_core\__pycache__")) {
  $p = Join-Path $Dest $d
  if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
Remove-Item $tmp -Recurse -Force

Write-Host "-> 安装地图渲染依赖（pmtiles / mapbox-vector-tile）"
$venvPy = Join-Path $AstrBotDir ".venv\Scripts\python.exe"
if (Test-Path $venvPy) {
  try {
    & $venvPy -m pip install -q --disable-pip-version-check pmtiles mapbox-vector-tile | Out-Null
    if ($LASTEXITCODE -eq 0) { Write-Host "   矢量地图依赖已就绪" }
    else { Write-Host "   依赖装不上，定位图退回低清光栅（不影响其它功能）" }
  } catch { Write-Host "   依赖装不上，定位图退回低清光栅（不影响其它功能）" }
} else { Write-Host "   没找到 .venv，跳过（AstrBot 自带的依赖里可能已有）" }

$elapsed = (Get-Date) - $t0
$sec = [int]$elapsed.TotalSeconds
Write-Host "-> 完成：$Plugin $newVer（耗时 $sec 秒）"
Write-Host "   备份：$bk"
Write-Host "   如 AstrBot 正在运行，到面板「插件」点一次重载即可生效（无需重启整机）。"
if (-not $NoPause) { Read-Host "按回车退出" | Out-Null }
