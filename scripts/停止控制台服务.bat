@echo off
chcp 65001 >nul
for %%I in ("%~dp0..") do set "ROOT_DIR=%%~fI"
echo 正在停止后台控制台服务...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*server.py*' -and $_.CommandLine -like ('*' + [System.IO.Path]::GetFileName('%ROOT_DIR%') + '*') } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo 已停止！
timeout /t 2 >nul
