"""Policy-compliant 2D image generator launcher inside tools\\shared_env."""

import argparse
from datetime import datetime
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.paths import DEFAULT_OUTPUT_DIR as OUTPUT_DIR, SD_MODEL_DIR as MODEL_DIR


def find_local_model() -> str | None:
    """Locate an OpenVINO/Diffusers folder or local SD checkpoint in MODEL_DIR."""
    if not os.path.isdir(MODEL_DIR):
        return None
    for entry in sorted(os.listdir(MODEL_DIR)):
        full = os.path.join(MODEL_DIR, entry)
        if os.path.isdir(full) and os.path.exists(os.path.join(full, "model_index.json")):
            return full
    for ext in ("*.safetensors", "*.onnx"):
        matches = sorted(glob.glob(os.path.join(MODEL_DIR, ext)))
        if matches:
            return matches[0]
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a 2D image and save to Downloads.")
    parser.add_argument("prompt", nargs="*", help="Image prompt")
    parser.add_argument("--steps", type=int, default=6, help="Inference steps")
    parser.add_argument("--width", type=int, default=1024, help="Image width")
    parser.add_argument("--height", type=int, default=1024, help="Image height")
    args = parser.parse_args()

    prompt_text = " ".join(args.prompt).strip()
    if not prompt_text:
        print('Usage: ai-draw "your prompt here"')
        return 1

    model_path = find_local_model()
    if not model_path:
        print(f"[No model found] Place an OpenVINO/Diffusers SD model folder or checkpoint in {MODEL_DIR}")
        print("Note: Unsigned sd-cli.exe was blocked by Windows Application Control, so ai-draw uses shared_env Python or Intel AI Playground.")
        return 1

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(OUTPUT_DIR, f"ai_draw_{ts}.png")

    try:
        from optimum.intel.openvino import OVPipelineForText2Image
    except ImportError:
        print("OpenVINO/Diffusers image pipeline is not installed in C:\\AI_Toolkit\\tools\\shared_env yet.")
        print("Install optimum-intel[openvino,diffusers] into shared_env or use Intel AI Playground for 2D generation.")
        return 1

    pipe = OVPipelineForText2Image.from_pretrained(model_path, device="GPU")
    image = pipe(
        prompt_text,
        num_inference_steps=args.steps,
        width=args.width,
        height=args.height,
    ).images[0]
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    image.save(out_path)
    print(f"Saved generated image to: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
