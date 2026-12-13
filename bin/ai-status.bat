@echo off
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
echo ============================================
echo   AI_Toolkit Status
echo ============================================
echo Root folder   : %ROOT%
echo Output folder : %USERPROFILE%\Downloads
echo Shared Python : %ROOT%\tools\shared_env
echo.
if exist "%ROOT%\bin\blender-mcp.exe" (
  echo [OK] blender-mcp CLI
) else (
  echo [--] blender-mcp CLI missing
)
if exist "%ROOT%\tools\toolkit_mcp_server.py" (
  echo [OK] ai-toolkit MCP Server
) else (
  echo [--] ai-toolkit MCP Server missing
)
if exist "%ROOT%\tools\blender_mcp\addon.py" (
  echo [OK] Blender 5.2 MCP Addon
) else (
  echo [--] Blender 5.2 MCP Addon missing
)
if exist "%ROOT%\tools\realesrgan\realesrgan-ncnn-vulkan.exe" (
  echo [OK] realesrgan-ncnn-vulkan ^(4K Upscaler^)
) else (
  echo [--] realesrgan-ncnn-vulkan missing
)
if exist "%ROOT%\tools\sd_vulkan\sd-cli.exe" (
  echo [OK] sd-cli ^(Vulkan Image Engine^)
) else (
  echo [--] sd-cli missing
)
if exist "%ROOT%\tools\llama_vulkan\llama-cli.exe" (
  echo [OK] llama-cli ^(Vulkan Blender Coder Engine^)
) else (
  echo [--] llama-cli missing
)
if exist "%ROOT%\tools\shared_env\Scripts\rembg.exe" (
  echo [OK] rembg Cutout Expert ^(shared_env^)
) else (
  echo [--] rembg Cutout Expert missing
)
if exist "%ROOT%\tools\run_3d.py" (
  echo [OK] Picture-to-3D Expert ^(Depth-Anything-V2 ONNX^)
) else (
  echo [--] Picture-to-3D Expert missing
)
if exist "%ROOT%\tools\run_voice.py" (
  echo [OK] Kokoro-ONNX Voice Expert ^(shared_env int8^)
) else (
  echo [--] Kokoro-ONNX Voice Expert missing
)
echo.
echo Models on disk:
dir /b "%ROOT%\models\sd" 2>nul
dir /b "%ROOT%\models\ollama" 2>nul
dir /b "%ROOT%\models\3d" 2>nul
dir /b "%ROOT%\models\voice" 2>nul
echo ============================================
