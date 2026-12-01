@echo off
chcp 65001 >nul
title Studio One / Fender Studio Pro 无线机架控制台
cd /d "%~dp0.."
python server.py
pause
