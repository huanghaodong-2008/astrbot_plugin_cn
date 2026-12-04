@echo off
chcp 65001 >nul
setlocal
set "PLUG=%~dp0"
if "%PLUG:~-1%"=="\" set "PLUG=%PLUG:~0,-1%"
echo [1/2] 下载安装包并覆盖文件 ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%PLUG%\install.ps1" -NoPause
echo.
echo [2/2] 完成。AstrBot 在运行就到面板点一次「重载插件」。
echo       下载慢就把下面这行的 install.ps1 后面加 -Zip <直链>
pause
