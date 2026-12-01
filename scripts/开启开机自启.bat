@echo off
chcp 65001 >nul
for %%I in ("%~dp0..") do set "ROOT_DIR=%%~fI"
set "VBS_PATH=%~dp0后台静默启动服务.vbs"
set "LNK_PATH=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\StudioOneRackRemote.lnk"
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%LNK_PATH%'); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%VBS_PATH%\"'; $s.WorkingDirectory = '%ROOT_DIR%'; $s.Description = 'Studio One Rack Remote Silent Service'; $s.Save()"
echo 已开启开机静默自启：%LNK_PATH%
pause
