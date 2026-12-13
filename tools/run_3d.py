"""Convert a cutout RGBA image into a double-sided UV-textured 3D OBJ/MTL mesh and auto-import into Blender if open."""

import argparse
import os
import sys
import numpy as np
import onnxruntime as ort
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blender_client import blender_send

MODEL_PATH = r"C:\AI_Toolkit\models\3d\depth_anything_v2_small_int8.onnx"
OUTPUT_DIR = os.environ.get("AI_OUTPUT_DIR") or r"C:\Users\User X\Downloads"


def estimate_depth(rgb_img: Image.Image) -> np.ndarray:
    """Run Depth Anything V2 Small ONNX inference and return normalized 2D depth [0, 1]."""
    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError(f"3D depth model not found: {MODEL_PATH}")

    session = ort.InferenceSession(MODEL_PATH, providers=["CPUExecutionProvider"])
    inp_meta = session.get_inputs()[0]
    inp_shape = inp_meta.shape
    target_h = inp_shape[2] if len(inp_shape) >= 4 and isinstance(inp_shape[2], int) else 518
    target_w = inp_shape[3] if len(inp_shape) >= 4 and isinstance(inp_shape[3], int) else 518

    resized = rgb_img.resize((target_w, target_h), Image.Resampling.BILINEAR)
    arr = np.asarray(resized, dtype=np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    tensor = np.transpose(arr, (2, 0, 1))[None, ...].astype(np.float32)

    out = session.run(None, {inp_meta.name: tensor})[0]
    depth = np.squeeze(out).astype(np.float32)
    if depth.ndim != 2:
        raise RuntimeError(f"Unexpected depth output shape: {out.shape}")
    return depth


def build_mesh_obj(cutout_path: str, max_grid: int = 128, depth_scale: float = 0.28, base_thickness: float = 0.04) -> tuple[str, str]:
    """Generate a watertight double-sided UV-textured OBJ and MTL in Downloads."""
    rgba = Image.open(cutout_path).convert("RGBA")
    orig_w, orig_h = rgba.size

    if orig_w >= orig_h:
        gw = max_grid
        gh = max(16, int(round(max_grid * (orig_h / orig_w))))
    else:
        gh = max_grid
        gw = max(16, int(round(max_grid * (orig_w / orig_h))))

    depth_raw = estimate_depth(rgba.convert("RGB"))
    depth_img = Image.fromarray(depth_raw, mode="F").resize((gw, gh), Image.Resampling.BILINEAR)
    depth_grid = np.asarray(depth_img, dtype=np.float32)

    alpha_grid = np.asarray(rgba.split()[3].resize((gw, gh), Image.Resampling.BILINEAR), dtype=np.uint8)
    mask = alpha_grid > 32
    if not np.any(mask):
        mask[:, :] = True

    fg_vals = depth_grid[mask]
    d_min, d_max = float(np.min(fg_vals)), float(np.max(fg_vals))
    if d_max - d_min > 1e-6:
        depth_norm = (depth_grid - d_min) / (d_max - d_min)
    else:
        depth_norm = np.zeros_like(depth_grid)
    depth_norm = np.clip(depth_norm, 0.0, 1.0)

    base = os.path.splitext(os.path.basename(cutout_path))[0]
    stem = base[:-7] if base.endswith("_cutout") else base
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    obj_path = os.path.join(OUTPUT_DIR, f"{stem}_3d.obj")
    mtl_path = os.path.join(OUTPUT_DIR, f"{stem}_3d.mtl")
    tex_name = os.path.basename(cutout_path)

    aspect = orig_w / max(1, orig_h)
    half_w = 0.5 * aspect if aspect >= 1.0 else 0.5
    half_h = 0.5 if aspect >= 1.0 else 0.5 / max(1e-6, aspect)

    front_idx = np.full((gh, gw), -1, dtype=np.int32)
    back_idx = np.full((gh, gw), -1, dtype=np.int32)
    uv_idx = np.full((gh, gw), -1, dtype=np.int32)

    v_lines: list[str] = []
    vt_lines: list[str] = []
    v_counter = 1
    vt_counter = 1

    for r in range(gh):
        v_coord = 1.0 - (r / (gh - 1))
        y = (0.5 - (r / (gh - 1))) * (2.0 * half_h)
        for c in range(gw):
            if not mask[r, c]:
                continue
            u_coord = c / (gw - 1)
            x = ((c / (gw - 1)) - 0.5) * (2.0 * half_w)
            d = float(depth_norm[r, c])
            zf = base_thickness * 0.5 + depth_scale * d
            zb = -(base_thickness * 0.5 + 0.2 * depth_scale * d)

            v_lines.append(f"v {x:.5f} {y:.5f} {zf:.5f}")
            front_idx[r, c] = v_counter
            v_counter += 1

            v_lines.append(f"v {x:.5f} {y:.5f} {zb:.5f}")
            back_idx[r, c] = v_counter
            v_counter += 1

            vt_lines.append(f"vt {u_coord:.5f} {v_coord:.5f}")
            uv_idx[r, c] = vt_counter
            vt_counter += 1

    valid_quad = np.zeros((gh - 1, gw - 1), dtype=bool)
    for r in range(gh - 1):
        for c in range(gw - 1):
            if (
                front_idx[r, c] > 0
                and front_idx[r, c + 1] > 0
                and front_idx[r + 1, c + 1] > 0
                and front_idx[r + 1, c] > 0
            ):
                valid_quad[r, c] = True

    f_lines: list[str] = []
    for r in range(gh - 1):
        for c in range(gw - 1):
            if not valid_quad[r, c]:
                continue
            f00, f01 = front_idx[r, c], front_idx[r, c + 1]
            f11, f10 = front_idx[r + 1, c + 1], front_idx[r + 1, c]
            b00, b01 = back_idx[r, c], back_idx[r, c + 1]
            b11, b10 = back_idx[r + 1, c + 1], back_idx[r + 1, c]
            t00, t01 = uv_idx[r, c], uv_idx[r, c + 1]
            t11, t10 = uv_idx[r + 1, c + 1], uv_idx[r + 1, c]

            f_lines.append(f"f {f00}/{t00} {f10}/{t10} {f11}/{t11}")
            f_lines.append(f"f {f00}/{t00} {f11}/{t11} {f01}/{t01}")
            f_lines.append(f"f {b00}/{t00} {b11}/{t11} {b10}/{t10}")
            f_lines.append(f"f {b00}/{t00} {b01}/{t01} {b11}/{t11}")

            if r == 0 or not valid_quad[r - 1, c]:
                f_lines.append(f"f {f00}/{t00} {f01}/{t01} {b01}/{t01}")
                f_lines.append(f"f {f00}/{t00} {b01}/{t01} {b00}/{t00}")
            if r == gh - 2 or not valid_quad[r + 1, c]:
                f_lines.append(f"f {f11}/{t11} {f10}/{t10} {b10}/{t10}")
                f_lines.append(f"f {f11}/{t11} {b10}/{t10} {b11}/{t11}")
            if c == 0 or not valid_quad[r, c - 1]:
                f_lines.append(f"f {f10}/{t10} {f00}/{t00} {b00}/{t00}")
                f_lines.append(f"f {f10}/{t10} {b00}/{t00} {b10}/{t10}")
            if c == gw - 2 or not valid_quad[r, c + 1]:
                f_lines.append(f"f {f01}/{t01} {f11}/{t11} {b11}/{t11}")
                f_lines.append(f"f {f01}/{t01} {b11}/{t11} {b01}/{t01}")

    with open(mtl_path, "w", encoding="utf-8") as mtl:
        mtl.write("newmtl mat_3d\n")
        mtl.write("Ka 0.200 0.200 0.200\n")
        mtl.write("Kd 1.000 1.000 1.000\n")
        mtl.write("Ks 0.100 0.100 0.100\n")
        mtl.write("d 1.0\n")
        mtl.write("illum 2\n")
        mtl.write(f"map_Kd {tex_name}\n")

    with open(obj_path, "w", encoding="utf-8") as obj:
        obj.write("# Generated by C:\\AI_Toolkit run_3d.py (Depth Anything V2 Small ONNX)\n")
        obj.write(f"mtllib {os.path.basename(mtl_path)}\n")
        obj.write("o Mesh3D\n")
        obj.write("usemtl mat_3d\n")
        obj.write("\n".join(v_lines) + "\n")
        obj.write("\n".join(vt_lines) + "\n")
        obj.write("\n".join(f_lines) + "\n")

    return obj_path, mtl_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert cutout PNG into a 3D OBJ/MTL model.")
    parser.add_argument("cutout_path", help="Path to RGBA cutout PNG")
    parser.add_argument("--grid", type=int, default=128, help="Max mesh grid resolution")
    args = parser.parse_args()
    obj_path, mtl_path = build_mesh_obj(args.cutout_path, max_grid=args.grid)
    print(f"Saved 3D OBJ to: {obj_path}")
    print(f"Saved 3D MTL to: {mtl_path}")

    import_code = f'import bpy\nbpy.ops.wm.obj_import(filepath=r"{obj_path}")\n'
    resp = blender_send("execute_code", {"code": import_code})
    if resp and resp.get("status") == "success":
        print("Auto-imported 3D model live into open Blender 5.2 viewport!")


if __name__ == "__main__":
    main()
