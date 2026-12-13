@echo off
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
start "" "%ROOT%\tools\shared_env\Scripts\pythonw.exe" "%ROOT%\tools\gui_hub.py"
exit /b 0
