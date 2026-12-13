@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
if "%~1"=="" (
  echo Usage: ai-upscale "C:\path\to\image.png" [optional_output_name.png]
  exit /b 1
)

set "OUT_DIR=%AI_OUTPUT_DIR%"
if "%OUT_DIR%"=="" set "OUT_DIR=%USERPROFILE%\Downloads"
if "%OUT_DIR:~-1%"=="\" set "OUT_DIR=%OUT_DIR:~0,-1%"
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

set "EXE=%ROOT%\tools\realesrgan\realesrgan-ncnn-vulkan.exe"
if not exist "%EXE%" (
  for /r "%ROOT%\tools\realesrgan" %%F in (realesrgan-ncnn-vulkan.exe) do set "EXE=%%F"
)

if not exist "%EXE%" (
  echo [Error] realesrgan-ncnn-vulkan.exe not found yet in %ROOT%\tools\realesrgan
  exit /b 1
)

if "%~2"=="" (
  set "OUT=%OUT_DIR%\%~n1_4k.png"
) else (
  set "OUT=%OUT_DIR%\%~nx2"
)

"%EXE%" -i "%~1" -o "%OUT%" -n realesrgan-x4plus
if %errorlevel%==0 (
  echo Saved upscaled image to: "%OUT%"
)
