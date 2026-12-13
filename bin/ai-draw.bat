@echo off
setlocal
if "%~1"=="" (
  echo Usage: ai-draw "your prompt here"  OR  ai-draw --file "prompt.txt"
  exit /b 1
)
set "EXE=C:\AI_Toolkit\tools\sd_vulkan\sd-cli.exe"
if not exist "%EXE%" (
  echo [Error] sd-cli.exe not found in C:\AI_Toolkit\tools\sd_vulkan
  exit /b 1
)
set "MODEL="
for %%M in ("C:\AI_Toolkit\models\sd\*.safetensors" "C:\AI_Toolkit\models\sd\*.gguf") do (
  if not defined MODEL set "MODEL=%%~fM"
)
if not defined MODEL (
  echo [No model found] Place a .safetensors or .gguf model in C:\AI_Toolkit\models\sd
  echo Or run "install-models-after-game" to download DreamShaper 8 Pruned.
  exit /b 1
)
set "OUT_DIR=%AI_OUTPUT_DIR%"
if "%OUT_DIR%"=="" set "OUT_DIR=C:\Users\User X\Downloads"
if "%OUT_DIR:~-1%"=="\" set "OUT_DIR=%OUT_DIR:~0,-1%"
if not exist "%OUT_DIR%" mkdir "%OUT_DIR%"

if /i "%~1"=="--file" (
  if "%~2"=="" (
    echo Usage: ai-draw --file "prompt.txt"
    exit /b 1
  )
  for /f "usebackq delims=" %%L in (`powershell -NoProfile -Command "$t = (Get-Content -LiteralPath '%~2' -Raw) -replace '\r?\n', ' '; $t -replace '\"', ''"`) do set "PROMPT=%%L"
) else (
  set "PROMPT=%*"
  set "PROMPT=%PROMPT:"=%"
)
for /f %%T in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set "TS=%%T"
set "OUT=%OUT_DIR%\ai_draw_%TS%.png"
"%EXE%" -m "%MODEL%" -p "%PROMPT%" -W 512 -H 512 --steps 20 --cfg-scale 7.0 --type f16 --backend "diffusion=Vulkan0,te=Vulkan0,vae=Vulkan0" --params-backend "diffusion=Vulkan0,te=Vulkan0,vae=Vulkan0" --disable-segmented-compute --eager-load --flash-attn off,diffusion=on --vae-tiling -o "%OUT%"
if %errorlevel%==0 (
  echo Saved generated image to: "%OUT%"
)
