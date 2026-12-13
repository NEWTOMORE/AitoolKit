# C:\AI_Toolkit

Self-contained local AI CLI & MCP harness configured for **Intel Arc A580 (8 GB VRAM)** and **16 GB RAM**.
All Python tools share one single environment (`C:\AI_Toolkit\tools\shared_env`) and `uv` hardlink cache (`C:\AI_Toolkit\tools\uv_cache`) to avoid duplicate packages on your SSD.
To uninstall everything cleanly at any time, delete `C:\AI_Toolkit` (and optionally remove `blender_mcp_addon.py` from Blender's addons folder).

## Folder Layout
- `C:\AI_Toolkit\bin\` — CLI commands (`ai-upscale`, `ai-cutout`, `ai-3d`, `ai-voice`, `ai-draw`, `ai-code`, `ai-fast-dl`, `ai-blender-mcp`, `ai-toolkit-mcp`, `ai-status`, `install-models-after-game`)
- `C:\AI_Toolkit\config\mcp_config.json` — Unified MCP config (`blender` + `ai-toolkit` servers)
- `C:\AI_Toolkit\tools\shared_env\` — Single shared Python 3.12 virtual environment (zero duplicate PyTorch/Python bloat)
- `C:\AI_Toolkit\tools\` — Vulkan CLI binaries (`realesrgan`, `sd_vulkan`, `llama_vulkan`), Blender MCP addon, and unified MCP server (`toolkit_mcp_server.py`)
- `C:\AI_Toolkit\models\` — Storage folder for all AI models (`ollama` GGUF, `sd`, `3d`, `voice`)
- **Output Directory (All Created Files):** `C:\Users\User X\Downloads`

## CLI Commands (Available in any new terminal)
- `ai-status` — Shows installed tools, Vulkan engines, and downloaded models
- `ai-upscale "path\to\image.png"` — 4x upscales any image using Intel Arc Vulkan and saves `<name>_4k.png` in `Downloads`
- `ai-cutout "path\to\image.png"` — Strips background cleanly with `rembg` and saves `<name>_cutout.png` in `Downloads`
- `ai-3d "path\to\image.png"` — Strips background and builds a UV-textured double-sided 3D `.obj` + `.mtl` model in `Downloads` (ready to import into Blender 5.2)
- `ai-voice "Dialogue text"` (or `ai-voice --voice af_heart --text "Dialogue text"`) — Synthesizes dialogue audio with Kokoro-ONNX (`int8`) and saves `ai_voice_<timestamp>.wav` in `Downloads`
- `ai-code "Create a low-poly medieval tower in Blender"` — Generates a Blender 5.2 Python (`bpy`) script using `llama.cpp` Vulkan on Intel Arc A580 and saves `ai_blender_<timestamp>.py` in `Downloads`
- `ai-draw "your prompt here"` — Generates a 1024x1024 image using `sd-cli` (Vulkan) and saves `ai_draw_<timestamp>.png` in `Downloads` *(requires a `.safetensors` or `.gguf` model in `C:\AI_Toolkit\models\sd`)*
- `ai-fast-dl <url> <output_path>` — 16-connection parallel HTTP Range downloader with resume support
- `ai-toolkit-mcp` — Starts the unified All-in-One AI Toolkit MCP stdio server
- `ai-blender-mcp` — Starts the Blender MCP stdio server

## Enable Blender 5.2 Addon
1. Open **Blender 5.2**
2. Go to **Edit > Preferences > Add-ons**
3. Search for **Blender MCP** (`blender_mcp_addon.py` is already copied into your Blender 5.2 addons folder) and enable it
4. Press `N` in the 3D Viewport to open the **BlenderMCP** sidebar tab and click **Connect to MCP server**
