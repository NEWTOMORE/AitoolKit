@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
if "%~1"=="" (
  echo Usage: ai-3d "C:\path\to\image.png"
  exit /b 1
)

set "OUT_DIR=%AI_OUTPUT_DIR%"
if "%OUT_DIR%"=="" set "OUT_DIR=%USERPROFILE%\Downloads"
if "%OUT_DIR:~-1%"=="\" set "OUT_DIR=%OUT_DIR:~0,-1%"

call "%ROOT%\bin\ai-cutout.bat" "%~1"
if %errorlevel% neq 0 exit /b %errorlevel%

set "CUTOUT=%OUT_DIR%\%~n1_cutout.png"
if not exist "%CUTOUT%" (
  echo [Error] Expected cutout image not found: "%CUTOUT%"
  exit /b 1
)

"%ROOT%\tools\shared_env\Scripts\python.exe" "%ROOT%\tools\run_3d.py" "%CUTOUT%"
