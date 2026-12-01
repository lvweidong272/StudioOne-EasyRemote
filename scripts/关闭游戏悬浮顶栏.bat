@echo off
chcp 65001 >nul
echo 正在关闭游戏悬浮顶栏...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*game_overlay.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo 已关闭！
timeout /t 1 >nul
