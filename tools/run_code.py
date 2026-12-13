"""Generate Blender 5.2 Python (bpy) scripts via llama.cpp Vulkan and execute live on localhost:9876."""

import argparse
from datetime import datetime
import glob
import os
import re
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blender_client import blender_send, is_blender_connected

LLAMA_EXE = r"C:\AI_Toolkit\tools\llama_vulkan\llama-cli.exe"
MODEL_DIR = r"C:\AI_Toolkit\models\ollama"
OUTPUT_DIR = os.environ.get("AI_OUTPUT_DIR") or r"C:\Users\User X\Downloads"

BLENDER_PRELUDE = """import bpy
import math

mat = wood = fur = metal = None


def make_mat(name="Mat", color=(0.7, 0.7, 0.7), metallic=0.1, roughness=0.5, **_kwargs):
    global mat, wood, fur, metal
    m = bpy.data.materials.new(name=name)
    if hasattr(m, "use_nodes"):
        m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF") if m.node_tree else None
    if bsdf:
        rgba = tuple(color[:4]) if len(color) >= 4 else (color[0], color[1], color[2], 1.0)
        if "Base Color" in bsdf.inputs:
            bsdf.inputs["Base Color"].default_value = rgba
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = float(metallic)
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = float(roughness)
    if mat is None:
        mat = m
    if wood is None:
        wood = m
    if fur is None:
        fur = m
    if metal is None:
        metal = m
    return m


def add_part(kind, name="Part", location=(0, 0, 0), scale=(1, 1, 1), rotation=(0, 0, 0), mat=None, **kwargs):
    k = str(kind).lower().strip()
    if k.startswith("primitive_"):
        k = k[len("primitive_"):]
    if k.endswith("_add"):
        k = k[:-len("_add")]
    if k == "sphere":
        k = "uv_sphere"
    elif k == "box":
        k = "cube"

    if mat is None and "color" in kwargs:
        mat = make_mat(f"{name}_Mat", color=kwargs.pop("color"))
    else:
        kwargs.pop("color", None)

    if "height" in kwargs and "depth" not in kwargs:
        kwargs["depth"] = kwargs.pop("height")
    if k == "cone" and "radius" in kwargs and "radius1" not in kwargs:
        kwargs["radius1"] = kwargs.pop("radius")
        kwargs.setdefault("radius2", 0.0)

    allowed = {
        "cylinder": {"vertices", "radius", "depth"},
        "cube": {"size"},
        "uv_sphere": {"segments", "ring_count", "radius"},
        "ico_sphere": {"subdivisions", "radius"},
        "cone": {"vertices", "radius1", "radius2", "depth"},
        "torus": {"major_segments", "minor_segments", "major_radius", "minor_radius"},
        "plane": {"size"},
    }.get(k, set())
    op_kwargs = {key: val for key, val in kwargs.items() if key in allowed}

    op = getattr(bpy.ops.mesh, f"primitive_{k}_add")
    op(location=location, rotation=rotation, **op_kwargs)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    if mat is not None and getattr(obj, "data", None) is not None:
        obj.data.materials.append(mat)
    return obj
"""

SYSTEM_PROMPT = (
    "You are a Blender 5.2 Python script generator. Output ONLY runnable Python calls inside one ```python block.\n"
    "Do NOT define functions (`make_mat` and `add_part` are already imported).\n"
    "Available calls:\n"
    "- mat = make_mat(name, (r, g, b), metallic=0.0, roughness=0.5)\n"
    "- add_part('cylinder', name, location=(x,y,z), rotation=(rx,ry,rz), radius=r, depth=h, mat=mat)\n"
    "- add_part('uv_sphere', name, location=(x,y,z), scale=(sx,sy,sz), radius=r, mat=mat)\n"
    "- add_part('cone', name, location=(x,y,z), rotation=(rx,ry,rz), radius1=r1, radius2=0, depth=h, mat=mat)\n"
    "- add_part('cube', name, location=(x,y,z), scale=(sx,sy,sz), size=1.0, mat=mat)\n"
    "\n"
    "Example A (N-legged round table):\n"
    "mat = make_mat('Wood', (0.55, 0.35, 0.15))\n"
    "add_part('cylinder', 'TableTop', location=(0, 0, 0.8), radius=1.0, depth=0.08, mat=mat)\n"
    "for i in range(N):\n"
    "    a = i * (2 * math.pi / N)\n"
    "    add_part('cylinder', f'Leg_{i+1}', location=(0.75 * math.cos(a), 0.75 * math.sin(a), 0.4), radius=0.05, depth=0.8, mat=mat)\n"
    "\n"
    "Example B (animal / creature):\n"
    "mat = make_mat('Fur', (0.85, 0.5, 0.2))\n"
    "add_part('uv_sphere', 'Body', location=(0, 0, 0.45), scale=(1.4, 0.8, 0.8), radius=0.35, mat=mat)\n"
    "add_part('uv_sphere', 'Head', location=(0.55, 0, 0.7), radius=0.25, mat=mat)\n"
    "add_part('cone', 'Ear_L', location=(0.6, 0.12, 0.95), radius1=0.07, radius2=0, depth=0.18, mat=mat)\n"
    "add_part('cone', 'Ear_R', location=(0.6, -0.12, 0.95), radius1=0.07, radius2=0, depth=0.18, mat=mat)\n"
    "for tag, lx, ly in [('FL', 0.35, 0.18), ('FR', 0.35, -0.18), ('BL', -0.35, 0.18), ('BR', -0.35, -0.18)]:\n"
    "    add_part('cylinder', f'Leg_{tag}', location=(lx, ly, 0.2), radius=0.05, depth=0.4, mat=mat)\n"
    "add_part('cylinder', 'Tail', location=(-0.65, 0, 0.6), rotation=(0, -0.6, 0), radius=0.04, depth=0.5, mat=mat)\n"
)


def find_gguf_model(preferred: str = "") -> str | None:
    """Return preferred or largest Coder GGUF model in MODEL_DIR (ignores mmproj)."""
    if preferred and os.path.exists(preferred):
        return preferred
    models = [
        m for m in glob.glob(os.path.join(MODEL_DIR, "*.gguf"))
        if "mmproj" not in os.path.basename(m).lower()
    ]
    if not models:
        return None
    if preferred:
        hits = [m for m in models if preferred.lower() in os.path.basename(m).lower()]
        if hits:
            return hits[0]
    coders = [m for m in models if "coder" in os.path.basename(m).lower()]
    pool = coders if coders else models
    pool.sort(key=os.path.getsize, reverse=True)
    return pool[0]


def inspect_live_scene() -> dict:
    """Inspect objects in running Blender 5.2 MCP session on localhost:9876."""
    if not is_blender_connected(timeout=1.5):
        return {"connected": False, "objects": [], "error": "Blender 5.2 MCP offline on localhost:9876."}
    resp = _safe_blender_send("get_scene_info", recv_timeout=5.0)
    if resp and resp.get("status") == "success":
        objs = resp.get("result", {}).get("objects", [])
        return {"connected": True, "objects": objs, "error": ""}
    return {"connected": False, "objects": [], "error": (resp or {}).get("message", "Could not query scene.")}


def _strip_helper_defs(body_code: str) -> str:
    kept: list[str] = []
    skipping = False
    for line in body_code.splitlines():
        stripped = line.lstrip()
        indent = len(line) - len(stripped)

        if indent == 0 and re.match(r"^def\s+(?:make_mat|add_part)\b", line):
            if kept and kept[-1].lstrip().startswith("#"):
                kept.pop()
            skipping = True
            continue

        if skipping:
            if not stripped or indent > 0:
                continue
            skipping = False

        kept.append(line)

    cleaned = "\n".join(kept).strip()
    return (cleaned + "\n") if cleaned else ""


def extract_python_code(assistant_text: str) -> str:
    matches = re.findall(r"```(?:python)?\s*\n(.*?)```", assistant_text, re.DOTALL | re.IGNORECASE)
    if matches:
        body = matches[-1].strip()
    else:
        body = re.sub(r"\[\s*Prompt:.*$", "", assistant_text, flags=re.DOTALL)
        body = re.sub(r"\bExiting\.\.\.\s*$", "", body).strip()

    lines = []
    for line in body.splitlines():
        if line.strip() in ("import bpy", "import math"):
            continue
        lines.append(line)
    return "\n".join(lines).strip() + "\n"


def compose_script(body_code: str) -> str:
    cleaned_body = _strip_helper_defs(body_code)
    return BLENDER_PRELUDE + "\n" + cleaned_body.lstrip()


def run_llm(model: str, user_prompt: str) -> str:
    with tempfile.TemporaryDirectory() as tmpdir:
        prompt_path = os.path.join(tmpdir, "prompt.txt")
        out_path = os.path.join(tmpdir, "out.txt")
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(user_prompt)

        cmd = [
            LLAMA_EXE,
            "-m", model,
            "-ngl", "99",
            "-c", "4096",
            "-n", "1024",
            "-st",
            "--simple-io",
            "--temp", "0.2",
            "--no-display-prompt",
            "-sys", SYSTEM_PROMPT,
            "-f", prompt_path,
            "-o", out_path,
        ]
        res = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode != 0:
            raise RuntimeError(res.stderr or res.stdout or f"llama-cli exited with {res.returncode}")

        raw_out = ""
        if os.path.exists(out_path):
            with open(out_path, "r", encoding="utf-8", errors="replace") as f:
                raw_out = f.read()
        if not raw_out:
            raw_out = res.stdout or ""

    if "\nAssistant:" in raw_out:
        assistant_text = raw_out.split("\nAssistant:", 1)[-1]
    elif "Assistant:" in raw_out:
        assistant_text = raw_out.split("Assistant:", 1)[-1]
    else:
        assistant_text = raw_out

    return compose_script(extract_python_code(assistant_text))


def _safe_blender_send(cmd_type: str, params: dict | None = None, recv_timeout: float = 15.0) -> dict | None:
    try:
        return blender_send(cmd_type, params=params, recv_timeout=recv_timeout)
    except Exception:
        return None


def _describe_media_for_blender(image_path: str = "", audio_path: str = "") -> str:
    if not image_path and not audio_path:
        return ""
    try:
        import run_chat
    except Exception as exc:
        print(f"[Notice] Could not load run_chat for media analysis: {exc}")
        return ""

    chat_model = run_chat.find_chat_model()
    mmproj = run_chat.find_mmproj_model(chat_model or "")
    if not chat_model or not mmproj:
        print("[Notice] Gemma multimodal model/mmproj not found; skipping media analysis.")
        return ""

    if image_path:
        vis_prompt = (
            "Describe the 3D object or scene in this image for a Blender 5.2 script builder: "
            "list its main parts, geometric shapes (cubes, cylinders, spheres, cones), "
            "relative positions, proportions, colors, and materials concisely."
        )
        print("Analyzing reference image with Gemma Vision before building...")
        desc = run_chat.run_chat(
            chat_model, vis_prompt, temp=0.2,
            system_prompt="You are a concise 3D geometry analyst.", image_path=image_path,
        )
        return f"\n\nReference image description:\n{desc.strip()}"

    aud_prompt = "Transcribe the spoken instructions in this audio accurately."
    print("Transcribing audio instructions with Gemma Audio before building...")
    desc = run_chat.run_chat(
        chat_model, aud_prompt, temp=0.2,
        system_prompt="You are an accurate speech transcriber.", audio_path=audio_path,
    )
    return f"\n\nSpoken instructions from audio:\n{desc.strip()}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and execute Blender Python scripts locally.")
    parser.add_argument("prompt", nargs="*", help="What to create in Blender")
    parser.add_argument("--prompt-file", default="", help="UTF-8 file containing the Blender prompt")
    parser.add_argument("--image", default="", help="Optional reference image path")
    parser.add_argument("--audio", default="", help="Optional voice instruction audio path")
    parser.add_argument("--model", default="", help="Optional coding model filename/path")
    parser.add_argument("--max-retries", type=int, default=2, help="Max bounded repair retries on Blender error (0-3)")
    args = parser.parse_args()

    if args.prompt_file:
        with open(args.prompt_file, "r", encoding="utf-8-sig", errors="replace") as f:
            prompt = f.read().strip()
    else:
        prompt = " ".join(args.prompt).strip()

    if not prompt and not args.image and not args.audio:
        print('Usage: ai-code "Create a red metallic table with 4 legs"')
        return 1

    if not os.path.exists(LLAMA_EXE):
        print(f"[Error] llama-cli.exe not found at {LLAMA_EXE}")
        return 1

    media_note = _describe_media_for_blender(image_path=args.image, audio_path=args.audio)
    if media_note:
        prompt = f"{prompt}{media_note}".strip()

    model = find_gguf_model(args.model.strip())
    if not model:
        print(f"[No model found] Place a .gguf model in {MODEL_DIR}")
        return 1

    print(f"Using local Vulkan model: {os.path.basename(model)}")
    scene_info = None
    if is_blender_connected(timeout=1.5):
        scene_info = _safe_blender_send("get_scene_info", recv_timeout=5.0)

    scene_note = ""
    if scene_info and scene_info.get("status") == "success":
        objs = [o.get("name") for o in scene_info.get("result", {}).get("objects", [])[:20] if isinstance(o, dict)]
        if objs:
            scene_note = f"\nCurrent Blender scene objects (keep them or build without colliding): {', '.join(objs)}"
        print("Connected to Blender 5.2 live session!")
    else:
        print("[Notice] Blender 5.2 socket is offline or busy; generating script offline to project folder...")

    full_prompt = f"Write ONLY the make_mat and add_part calls for: {prompt}{scene_note}"
    code = run_llm(model, full_prompt)

    out_dir = os.environ.get("AI_OUTPUT_DIR") or OUTPUT_DIR
    os.makedirs(out_dir, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(out_dir, f"ai_blender_{ts}.py")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(code)
    print(f"Saved Blender script to: {out_path}")

    if scene_info is not None:
        max_retries = max(0, min(3, int(args.max_retries)))
        for attempt in range(max_retries + 1):
            label = "Sending script live to Blender 5.2 (localhost:9876)..." if attempt == 0 else f"Repair attempt {attempt}/{max_retries}..."
            print(label)
            resp = _safe_blender_send("execute_code", {"code": code}, recv_timeout=30.0)
            if resp and resp.get("status") == "success":
                print("Blender executed script live! Check your Blender viewport.")
                return 0
            err_msg = (resp or {}).get("message", "No response from Blender")
            if attempt >= max_retries:
                print(f"Blender failed after {max_retries} repair(s): {err_msg}")
                print("You can still open and inspect the saved script in Blender's Scripting tab.")
                break
            print(f"Blender reported an error; repairing locally...\n{err_msg}")
            body_only = code[len(BLENDER_PRELUDE):].lstrip() if code.startswith(BLENDER_PRELUDE) else code
            repair_prompt = (
                f"The previous make_mat and add_part calls for '{prompt}' failed with:\n{err_msg}\n\n"
                f"Broken calls:\n```python\n{body_only}```\n"
                "Write ONLY the corrected make_mat and add_part calls."
            )
            code = run_llm(model, repair_prompt)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(code)
    else:
        print("Blender MCP is not listening on localhost:9876 (script saved locally).")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
