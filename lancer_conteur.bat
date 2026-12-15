@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%USERPROFILE%\.venvs\reachy-boken\Scripts\python.exe" -X utf8 -m reachy_conteur play %*
echo.
pause
