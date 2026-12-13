"""Portable path resolution for AI_Toolkit (works from any install directory & Windows user)."""

from __future__ import annotations

import os

TOOLKIT_ROOT = os.path.abspath(
    os.environ.get("AI_TOOLKIT_ROOT")
    or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
BIN_DIR = os.path.join(TOOLKIT_ROOT, "bin")
TOOLS_DIR = os.path.join(TOOLKIT_ROOT, "tools")
CONFIG_DIR = os.path.join(TOOLKIT_ROOT, "config")
MODELS_ROOT_DIR = os.path.join(TOOLKIT_ROOT, "models")
OLLAMA_MODEL_DIR = os.path.join(MODELS_ROOT_DIR, "ollama")
SD_MODEL_DIR = os.path.join(MODELS_ROOT_DIR, "sd")
MODELS_3D_DIR = os.path.join(MODELS_ROOT_DIR, "3d")
VOICE_MODEL_DIR = os.path.join(MODELS_ROOT_DIR, "voice")
SHARED_ENV_PYTHON = os.path.join(TOOLS_DIR, "shared_env", "Scripts", "python.exe")
LLAMA_CLI_EXE = os.path.join(TOOLS_DIR, "llama_vulkan", "llama-cli.exe")
LLAMA_SERVER_EXE = os.path.join(TOOLS_DIR, "llama_vulkan", "llama-server.exe")
SD_CLI_EXE = os.path.join(TOOLS_DIR, "sd_vulkan", "sd-cli.exe")
REALESRGAN_EXE = os.path.join(TOOLS_DIR, "realesrgan", "realesrgan-ncnn-vulkan.exe")
DEFAULT_OUTPUT_DIR = os.environ.get("AI_OUTPUT_DIR") or os.path.join(
    os.path.expanduser("~"), "Downloads"
)
