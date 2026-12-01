@echo off
chcp 65001 >nul
set "LNK_PATH=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\StudioOneRackRemote.lnk"
if exist "%LNK_PATH%" (
  del /f /q "%LNK_PATH%"
  echo 已关闭开机自动启动！
) else (
  echo 当前未设置开机自动启动。
)
pause
