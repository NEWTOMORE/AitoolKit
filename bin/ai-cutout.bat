@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
if "%~1"=="" (
  echo Usage: ai-cutout "C:\path\to\image.png" [optional_output_name.png]
  exit /b 1
)

set "OUT_DIR=%AI_OUTPUT_DIR%"
if "%OUT_DIR%"=="" set "OUT_DIR=%USERPROFILE%\Downloads"
if "%OUT_DIR:~-1%"=="\" set "OUT_DIR=%OUT_DIR:~0,-1%"
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

set "U2NET_HOME=%ROOT%\models\3d"
set "REMBG_EXE=%ROOT%\tools\shared_env\Scripts\rembg.exe"
set "MODEL=u2netp"
if exist "%ROOT%\models\3d\u2net.onnx" set "MODEL=u2net"
if "%~2"=="" (
  set "OUT=%OUT_DIR%\%~n1_cutout.png"
) else (
  set "OUT=%OUT_DIR%\%~nx2"
)
"%REMBG_EXE%" i -m %MODEL% "%~1" "%OUT%"
if %errorlevel%==0 (
  echo Saved cutout PNG to: "%OUT%"
)
