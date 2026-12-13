@echo off
setlocal
echo ============================================
echo   C:\AI_Toolkit - Fast 16x Model Installer
echo ============================================
echo All models save inside C:\AI_Toolkit\models
echo.

if not exist "C:\AI_Toolkit\models\ollama\qwen2.5-coder-1.5b-instruct-q4_k_m.gguf" (
  echo [1/2] Downloading Qwen2.5-Coder-1.5B-Instruct Q4_K_M ^(~1.07 GB^) for llama.cpp Vulkan...
  call "C:\AI_Toolkit\bin\ai-fast-dl.bat" "https://huggingface.co/Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF/resolve/main/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf" "C:\AI_Toolkit\models\ollama\qwen2.5-coder-1.5b-instruct-q4_k_m.gguf" --workers 16 --chunk-mb 2.0
) else (
  echo [1/2] Qwen2.5-Coder-1.5B GGUF already exists.
)

echo.
if not exist "C:\AI_Toolkit\models\sd\DreamShaper_8_pruned.safetensors" (
  echo [2/2] Downloading DreamShaper 8 Pruned ^(~2.03 GB^) for sd-cli Vulkan...
  call "C:\AI_Toolkit\bin\ai-fast-dl.bat" "https://huggingface.co/Lykon/DreamShaper/resolve/main/DreamShaper_8_pruned.safetensors" "C:\AI_Toolkit\models\sd\DreamShaper_8_pruned.safetensors" --workers 16 --chunk-mb 2.0
) else (
  echo [2/2] DreamShaper_8_pruned.safetensors already exists.
)

echo.
echo ============================================
echo Done! All outputs save to C:\Users\User X\Downloads
echo ============================================
pause
