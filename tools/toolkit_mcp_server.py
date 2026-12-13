"""Unified MCP server exposing local AI CLI specialists in C:\\AI_Toolkit."""

import os
import subprocess
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("ai-toolkit")

BIN_DIR = r"C:\AI_Toolkit\bin"
OUTPUT_DIR = r"C:\Users\User X\Downloads"


def _run_bat(script_name: str, args: list[str] | None = None) -> str:
    """Run a toolkit batch script and return combined output."""
    cmd = ["cmd", "/c", os.path.join(BIN_DIR, script_name)]
    if args:
        cmd.extend(args)
    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (result.stdout or "").strip()
    err = (result.stderr or "").strip()
    combined = "\n".join(part for part in (output, err) if part)
    if result.returncode != 0:
        return f"Command failed (exit {result.returncode}):\n{combined}"
    return combined or f"Completed. Check {OUTPUT_DIR}"


@mcp.tool()
def toolkit_status() -> str:
    """Check installed local AI tools, Vulkan engines, and downloaded models."""
    return _run_bat("ai-status.bat")


@mcp.tool()
def upscale_image_4k(image_path: str, output_name: str = "") -> str:
    """Upscale an image 4x using Real-ESRGAN Vulkan and save to Downloads."""
    args = [image_path]
    if output_name:
        args.append(output_name)
    return _run_bat("ai-upscale.bat", args)


@mcp.tool()
def remove_background(image_path: str, output_name: str = "") -> str:
    """Remove background from an image with rembg and save transparent PNG to Downloads."""
    args = [image_path]
    if output_name:
        args.append(output_name)
    return _run_bat("ai-cutout.bat", args)


@mcp.tool()
def generate_2d_image(prompt: str) -> str:
    """Generate a 1024x1024 image with sd-cli Vulkan and save to Downloads."""
    return _run_bat("ai-draw.bat", [prompt])


@mcp.tool()
def generate_voice_dialogue(text: str, voice: str = "af_heart") -> str:
    """Synthesize spoken dialogue using Kokoro-ONNX and save a WAV file to Downloads."""
    return _run_bat("ai-voice.bat", ["--voice", voice, "--text", text])


@mcp.tool()
def image_to_3d_model(image_path: str) -> str:
    """Strip background and generate a textured 3D OBJ/MTL model from an image, saving to Downloads."""
    return _run_bat("ai-3d.bat", [image_path])


@mcp.tool()
def generate_blender_script(prompt: str) -> str:
    """Generate a Blender 5.2 Python (bpy) script using llama.cpp Vulkan and save to Downloads."""
    return _run_bat("ai-code.bat", [prompt])


if __name__ == "__main__":
    mcp.run()
