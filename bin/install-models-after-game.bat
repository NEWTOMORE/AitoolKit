@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
echo ============================================
echo   AI_Toolkit - Fast 16x Model Installer
echo ============================================
echo All models save inside %ROOT%\models
echo.

if not exist "%ROOT%\models\ollama" mkdir "%ROOT%\models\ollama"
if not exist "%ROOT%\models\sd" mkdir "%ROOT%\models\sd"

if not exist "%ROOT%\models\ollama\qwen2.5-coder-1.5b-instruct-q4_k_m.gguf" (
  echo [1/2] Downloading Qwen2.5-Coder-1.5B-Instruct Q4_K_M ^(~1.07 GB^) for llama.cpp Vulkan...
  call "%ROOT%\bin\ai-fast-dl.bat" "https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf" "%ROOT%\models\ollama\qwen2.5-coder-1.5b-instruct-q4_k_m.gguf" --workers 16 --chunk-mb 2.0
) else (
  echo [1/2] Qwen2.5-Coder-1.5B GGUF already exists.
)

echo.
if not exist "%ROOT%\models\sd\DreamShaper_8_pruned.safetensors" (
  echo [2/2] Downloading DreamShaper 8 Pruned ^(~2.03 GB^) for sd-cli Vulkan...
  call "%ROOT%\bin\ai-fast-dl.bat" "https://huggingface.co/Lykon/DreamShaper/resolve/main/DreamShaper_8_pruned.safetensors" "%ROOT%\models\sd\DreamShaper_8_pruned.safetensors" --workers 16 --chunk-mb 2.0
) else (
  echo [2/2] DreamShaper_8_pruned.safetensors already exists.
)

echo.
echo ============================================
echo Done! All outputs save to %USERPROFILE%\Downloads
echo ============================================
pause
