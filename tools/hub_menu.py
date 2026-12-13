"""Interactive desktop launcher hub for C:\\AI_Toolkit local AI specialists."""

import glob
import os
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blender_client import is_blender_connected

BIN_DIR = r"C:\AI_Toolkit\bin"
SD_MODEL_DIR = r"C:\AI_Toolkit\models\sd"
OLLAMA_MODEL_DIR = r"C:\AI_Toolkit\models\ollama"
OUTPUT_DIR = r"C:\Users\User X\Downloads"
DREAMSHAPER_URL = "https://huggingface.co/Lykon/DreamShaper/resolve/main/DreamShaper_8_pruned.safetensors"
DREAMSHAPER_PATH = os.path.join(SD_MODEL_DIR, "DreamShaper_8_pruned.safetensors")
QWEN7B_URL = "https://huggingface.co/Qwen/Qwen2.5-Coder-7B-Instruct-GGUF/resolve/main/qwen2.5-coder-7b-instruct-q4_k_m.gguf"
QWEN7B_PATH = os.path.join(OLLAMA_MODEL_DIR, "qwen2.5-coder-7b-instruct-q4_k_m.gguf")


def pick_image() -> str:
    """Open a native Windows file dialog to pick an image file."""
    try:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(
            title="Select an image",
            initialdir=OUTPUT_DIR,
            filetypes=[("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"), ("All files", "*.*")],
        )
        root.destroy()
        return path.strip()
    except Exception:
        return input("Paste image path (or Enter to cancel): ").strip().strip('"')


def run_bat(name: str, args: list[str] | None = None) -> None:
    """Run a batch file inside C:\\AI_Toolkit\\bin and stream output."""
    cmd = ["cmd", "/c", os.path.join(BIN_DIR, name)]
    if args:
        cmd.extend(args)
    print()
    subprocess.run(cmd)
    print()
    input("Press Enter to return to the menu...")


def handle_draw() -> None:
    """Check for a 2D SD checkpoint or offer fast download, then run ai-draw."""
    models = glob.glob(os.path.join(SD_MODEL_DIR, "*.safetensors")) + glob.glob(os.path.join(SD_MODEL_DIR, "*.gguf"))
    if not models:
        print("\nNo 2D drawing model found in C:\\AI_Toolkit\\models\\sd yet.")
        ans = input("Download DreamShaper_8_pruned.safetensors (~2.03 GB) with 16x speed now? (y/n): ").strip().lower()
        if ans == "y":
            run_bat("ai-fast-dl.bat", [DREAMSHAPER_URL, DREAMSHAPER_PATH, "--workers", "16", "--chunk-mb", "2.0"])
        else:
            return
    models = glob.glob(os.path.join(SD_MODEL_DIR, "*.safetensors")) + glob.glob(os.path.join(SD_MODEL_DIR, "*.gguf"))
    if not models:
        return
    prompt = input("\nEnter 2D art / texture prompt: ").strip()
    if prompt:
        run_bat("ai-draw.bat", [prompt])


def active_coder_label() -> str:
    """Describe the active local Blender coder GGUF model."""
    models = glob.glob(os.path.join(OLLAMA_MODEL_DIR, "*.gguf"))
    if not models:
        return "None"
    models.sort(key=os.path.getsize, reverse=True)
    name = os.path.basename(models[0])
    return f"{name} ({os.path.getsize(models[0]) / 1073741824:.2f} GB)"


def main() -> None:
    while True:
        os.system("cls")
        blender_state = "[CONNECTED - Live Viewport Control]" if is_blender_connected() else "[Offline - Click 'Connect to MCP server' in Blender]"
        print("========================================================")
        print("   AI TOOLKIT HUB  (100% Free Local AI on Arc A580)")
        print("   No Cloud Limits | Saves to: C:\\Users\\User X\\Downloads")
        print("========================================================")
        print(f"  Blender 5.2 Socket : {blender_state}")
        print(f"  Local Coder Model  : {active_coder_label()}")
        print("--------------------------------------------------------")
        print("  [1] 4K Upscale an Image        (Real-ESRGAN Vulkan)")
        print("  [2] Remove Image Background    (rembg Cutout)")
        print("  [3] Picture to 3D Model (.obj) (Auto-imports if Blender open)")
        print("  [4] Generate Voice Dialogue    (Kokoro-ONNX .wav)")
        print("  [5] Build in Blender 5.2 Live  (Local Vulkan Coder AI)")
        print("  [6] Draw 2D Art / Texture      (sd-cli Vulkan)")
        print("  [7] Open Downloads Folder")
        print("  [8] Upgrade Local Blender AI -> Qwen2.5-Coder-7B Pro (~4.68 GB)")
        print("  [0] Exit")
        print("========================================================")

        choice = input("Choose a number [0-8]: ").strip()
        if choice == "1":
            img = pick_image()
            if img:
                run_bat("ai-upscale.bat", [img])
        elif choice == "2":
            img = pick_image()
            if img:
                run_bat("ai-cutout.bat", [img])
        elif choice == "3":
            img = pick_image()
            if img:
                run_bat("ai-3d.bat", [img])
        elif choice == "4":
            print("\nSample voices: af_heart (female), am_adam (male), am_michael (male), bf_emma (UK female)")
            voice = input("Voice preset [Enter = af_heart]: ").strip() or "af_heart"
            text = input("Dialogue text to speak: ").strip()
            if text:
                run_bat("ai-voice.bat", ["--voice", voice, "--text", text])
        elif choice == "5":
            prompt = input("\nDescribe what to build in Blender 5.2: ").strip()
            if prompt:
                run_bat("ai-code.bat", [prompt])
        elif choice == "6":
            handle_draw()
        elif choice == "7":
            subprocess.Popen(["explorer", OUTPUT_DIR])
        elif choice == "8":
            if os.path.exists(QWEN7B_PATH):
                print(f"\n7B Pro model already installed: {QWEN7B_PATH}")
                input("Press Enter to return...")
            else:
                print("\nDownloading Qwen2.5-Coder-7B-Instruct Q4_K_M (~4.68 GB) at 16x speed...")
                run_bat("ai-fast-dl.bat", [QWEN7B_URL, QWEN7B_PATH, "--workers", "16", "--chunk-mb", "2.0"])
        elif choice == "0":
            break


if __name__ == "__main__":
    main()
