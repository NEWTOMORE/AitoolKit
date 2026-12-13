# AI Toolkit

Self-contained, portable local AI CLI, GUI Hub & MCP workstation configured for **Vulkan GPUs (e.g. Intel Arc A580 8 GB VRAM)** and **CPU fallback**.
All Python tools share a single environment (`<InstallDir>\tools\shared_env`) managed via `uv` and Python 3.12 so there is zero duplicate PyTorch/Python bloat on your SSD.

> **No AI models are bundled in the repository or release archive.** Download models on demand using the built-in **Model Library** inside AI Toolkit Hub or by running `bin\install-models-after-game.bat`.

---

## Screenshots

| AI Toolkit Hub | Model Library | Hardware & Resource Manager |
| :---: | :---: | :---: |
| ![AI Toolkit Hub](docs/screenshots/aitoolkit-hub.png) | ![Model Library](docs/screenshots/aitoolkit-models.png) | ![Hardware Manager](docs/screenshots/aitoolkit-hardware.png) |

---

## Quick Install (Windows 10 / 11 — Release Build)

1. Download **`AitoolKit-v0.1.1-win64.rar`** from the [Releases](https://github.com/NEWTOMORE/AitoolKit/releases) page.
2. Extract it to your preferred folder (for example `C:\AI_Toolkit` or `D:\AI_Toolkit`).
3. Double-click **`install.bat`**.
   - Lets you confirm or change the install location.
   - Installs `uv` (if missing) + portable Python 3.12 into `<InstallDir>\tools\python`.
   - Creates `<InstallDir>\tools\shared_env` and installs dependencies from `requirements.txt`.
   - Generates `<InstallDir>\config\mcp_config.json` for your install path.
   - Adds `<InstallDir>\bin` to your User `PATH` and creates a **Desktop shortcut (`AI Toolkit Hub`)**.
4. Open **AI Toolkit Hub** and use **Model Library** (or run `bin\install-models-after-game.bat`) to download your preferred models into `<InstallDir>\models\`.

---

## Folder Layout
- `<InstallDir>\bin\` — CLI commands (`ai-upscale`, `ai-cutout`, `ai-3d`, `ai-voice`, `ai-story-voice`, `ai-draw`, `ai-code`, `ai-fast-dl`, `ai-blender-mcp`, `ai-toolkit-mcp`, `ai-status`, `install-models-after-game`)
- `<InstallDir>\config\mcp_config.json` — Unified MCP config (`blender` + `ai-toolkit` servers)
- `<InstallDir>\tools\shared_env\` — Single shared Python 3.12 virtual environment
- `<InstallDir>\tools\` — Vulkan CLI engines (`realesrgan`, `sd_vulkan`, `llama_vulkan`), Blender MCP addon, GUI Hub (`gui_hub.py`), and unified MCP server (`toolkit_mcp_server.py`)
- `<InstallDir>\models\` — Storage folder for downloaded AI models (`ollama` GGUF, `sd`, `3d`, `voice`)
- **Default Output Directory:** `%USERPROFILE%\Downloads` (override anytime via `AI_OUTPUT_DIR`)

## CLI Commands (Available in any new terminal)
- `ai-status` — Shows installed tools, Vulkan engines, and downloaded models
- `ai-upscale "path\to\image.png"` — 4x upscales any image using Real-ESRGAN Vulkan and saves `<name>_4k.png` in `Downloads`
- `ai-cutout "path\to\image.png"` — Strips background cleanly with `rembg` and saves `<name>_cutout.png` in `Downloads`
- `ai-3d "path\to\image.png"` — Strips background and builds a UV-textured double-sided 3D `.obj` + `.mtl` model in `Downloads` (ready to import into Blender 5.2)
- `ai-voice "Dialogue text"` (or `ai-voice --voice af_heart --text "Dialogue text"`) — Synthesizes dialogue audio with Kokoro-ONNX (`int8`) and saves `ai_voice_<timestamp>.wav` in `Downloads`
- `ai-code "Create a low-poly medieval tower in Blender"` — Generates a Blender 5.2 Python (`bpy`) script using `llama.cpp` Vulkan and saves `ai_blender_<timestamp>.py` in `Downloads`
- `ai-draw "your prompt here"` — Generates an image using `sd-cli` (Vulkan) and saves `ai_draw_<timestamp>.png` in `Downloads` *(requires a `.safetensors` or `.gguf` model in `<InstallDir>\models\sd`)*
- `ai-fast-dl <url> <output_path>` — 16-connection parallel HTTP Range downloader with resume support
- `ai-toolkit-mcp` — Starts the unified All-in-One AI Toolkit MCP stdio server
- `ai-blender-mcp` — Starts the Blender MCP stdio server

## Enable Blender 5.2 Addon
1. Open **Blender 5.2**
2. Go to **Edit > Preferences > Add-ons**
3. Search for **Blender MCP** (`<InstallDir>\tools\blender_mcp\addon.py`) and enable it
4. Press `N` in the 3D Viewport to open the **BlenderMCP** sidebar tab and click **Connect to MCP server**
