@echo off
setlocal
echo Launching AI Toolkit v0.1.0 Installer...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
set "ERR=%ERRORLEVEL%"
echo.
if %ERR% neq 0 (
  echo [ERROR] Installation failed with exit code %ERR%.
)
pause
exit /b %ERR%
