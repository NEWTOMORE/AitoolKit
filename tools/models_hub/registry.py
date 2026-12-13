"""Persistent Model Registry tracking installed LLMs, SD, 3D, Voice models, roles & rollback history."""

from __future__ import annotations

from datetime import datetime, timezone
import glob
import json
import os
import re
from typing import Any

from core.hardware_monitor import estimate_model_fit
from core.inference_engine import find_matching_mmproj
from storage.storage_manager import MODELS_ROOT_DIR, ensure_storage_layout

ROLES = ("general", "creative", "coding", "reasoning", "vision", "lightweight", "cpu")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _infer_metadata_from_filename(path: str, kind: str) -> dict[str, Any]:
    fn = os.path.basename(path)
    low = fn.lower()
    size_bytes = os.path.getsize(path) if os.path.exists(path) else 0
    size_gb = round(size_bytes / (1024 ** 3), 2)

    quant = "Unknown"
    qm = re.search(r"\b(IQ\d+_[A-Z0-9]+|Q\d+_[A-Z0-9_]+|F16|BF16|INT8)\b", fn, re.I)
    if qm:
        quant = qm.group(1).upper()

    if kind == "llm":
        mmproj = find_matching_mmproj(path)
        if "gemma-4" in low or "gemma4" in low:
            name = "Gemma 4 E4B Heretic" if "heretic" in low else "Gemma 4 E4B"
            dev = "Google / mradermacher (Heretic)" if "heretic" in low else "Google"
            caps = ["chat", "creative", "reasoning", "multilingual", "vision", "audio"]
            roles = ["general", "creative", "vision"]
            ctx_def, ctx_max = 8192, 32768
            lic = "Gemma License"
            lims = "8 GB VRAM fits 4K–8K text cleanly; loading mmproj adds ~0.52 GB VRAM + extra load time."
        elif "qwen2.5-coder" in low:
            name = "Qwen 2.5 Coder 7B Instruct"
            dev = "Qwen / Alibaba Cloud"
            caps = ["coding", "blender", "chat", "reasoning"]
            roles = ["coding", "reasoning"]
            ctx_def, ctx_max = 4096, 32768
            lic = "Apache-2.0"
            lims = "Text/code only (no vision); use 4K–8K ctx with q8_0 KV cache on 8 GB VRAM."
        elif "qwen3.5" in low:
            is_un = "abliterated" in low or "heretic" in low or "uncensored" in low
            name = fn[:-5]
            dev = "Qwen / Community Abliterated" if is_un else "Qwen"
            caps = ["chat", "reasoning", "coding", "multilingual"] + (["vision"] if mmproj else []) + (["low-refusal"] if is_un else [])
            roles = ["general", "creative", "reasoning"]
            ctx_def, ctx_max = (8192 if size_gb <= 3.5 else 4096), 32768
            lic = "Apache-2.0"
            lims = "Check exact quantization fit vs KV cache on 8 GB VRAM."
        else:
            name = os.path.splitext(fn)[0]
            dev = "Local GGUF"
            is_small = size_gb <= 2.6
            caps = ["chat"] + (["vision"] if mmproj or "vl" in low else [])
            roles = ["lightweight", "cpu"] if is_small else ["general"]
            ctx_def, ctx_max = (8192 if is_small else 4096), 32768
            lic = "Check model card"
            lims = "Verify prompt template and VRAM/RAM headroom."

        fit = estimate_model_fit(size_gb, ctx_size=ctx_def, gpu_layers=99, kv_quant="q8_0")
        cpu_fit = estimate_model_fit(size_gb, ctx_size=2048, gpu_layers=0)
        return {
            "id": re.sub(r"[^a-z0-9_.\-]+", "-", low),
            "kind": "llm",
            "name": name,
            "developer": dev,
            "source": "Local Disk",
            "repo_id": "",
            "version": "installed",
            "quantization": quant,
            "file_size_bytes": size_bytes,
            "installed_size_bytes": size_bytes,
            "context_default": ctx_def,
            "context_max": ctx_max,
            "ram_estimate_gb": cpu_fit["est_ram_gb"] if size_gb <= 2.8 else fit["est_ram_gb"],
            "vram_estimate_gb": fit["est_vram_gb"],
            "backends": ["Vulkan0 (Intel Arc A580)", "CPU (Ryzen 5 5500)"],
            "license": lic,
            "capabilities": caps,
            "roles": roles,
            "limitations": lims,
            "status": "installed",
            "install_path": os.path.abspath(path),
            "mmproj_path": mmproj,
            "sha256": "",
            "system_prompt": "",
            "params": {"temperature": 0.7, "top_p": 0.9, "top_k": 40, "repeat_penalty": 1.15, "gpu_layers": 99},
            "measured_tok_per_s": None,
            "measured_prompt_tok_per_s": None,
            "measured_load_s": None,
            "installed_at": _now_iso(),
        }

    # Image / 3D / Voice non-GGUF assets
    return {
        "id": f"{kind}:{fn.lower()}",
        "kind": kind,
        "name": fn,
        "developer": "Local Asset",
        "source": "Local Disk",
        "repo_id": "",
        "version": "installed",
        "quantization": quant,
        "file_size_bytes": size_bytes,
        "installed_size_bytes": size_bytes,
        "context_default": 0,
        "context_max": 0,
        "ram_estimate_gb": round(size_gb * 1.3, 2),
        "vram_estimate_gb": round(size_gb * 1.3, 2) if kind == "sd" else 0.0,
        "backends": ["Vulkan0"] if kind == "sd" else ["CPU ONNX"],
        "license": "See model card",
        "capabilities": [kind],
        "roles": [],
        "limitations": "",
        "status": "installed",
        "install_path": os.path.abspath(path),
        "mmproj_path": "",
        "sha256": "",
        "system_prompt": "",
        "params": {},
        "measured_tok_per_s": None,
        "measured_prompt_tok_per_s": None,
        "measured_load_s": None,
        "installed_at": _now_iso(),
    }


def load_registry() -> dict[str, Any]:
    paths = ensure_storage_layout()
    rfile = paths["registry_file"]
    default_reg: dict[str, Any] = {
        "updated_at": _now_iso(),
        "models": [],
        "role_assignments": {r: "" for r in ROLES},
        "role_history": {r: [] for r in ROLES},
    }
    if os.path.isfile(rfile):
        try:
            with open(rfile, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("models"), list):
                default_reg.update(data)
                for r in ROLES:
                    default_reg["role_assignments"].setdefault(r, "")
                    default_reg["role_history"].setdefault(r, [])
                return default_reg
        except Exception:
            pass
    return default_reg


def save_registry(reg: dict[str, Any]) -> None:
    paths = ensure_storage_layout()
    rfile = paths["registry_file"]
    reg["updated_at"] = _now_iso()
    tmp = rfile + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, rfile)


def sync_installed_models() -> dict[str, Any]:
    """Scan local model directories read-only and reconcile model_registry.json without modifying weights."""
    reg = load_registry()
    by_path: dict[str, dict[str, Any]] = {}
    for m in reg.get("models", []):
        p = os.path.abspath(m.get("install_path") or "")
        if p:
            by_path[p.lower()] = m

    discovered: list[tuple[str, str]] = []
    llm_dir = os.path.join(MODELS_ROOT_DIR, "ollama")
    for p in glob.glob(os.path.join(llm_dir, "*.gguf")):
        if "mmproj" in os.path.basename(p).lower():
            continue
        discovered.append((os.path.abspath(p), "llm"))
    for p in glob.glob(os.path.join(MODELS_ROOT_DIR, "sd", "*.safetensors")) + glob.glob(os.path.join(MODELS_ROOT_DIR, "sd", "*.gguf")):
        discovered.append((os.path.abspath(p), "sd"))
    for p in glob.glob(os.path.join(MODELS_ROOT_DIR, "3d", "*.onnx")):
        discovered.append((os.path.abspath(p), "3d"))
    for p in glob.glob(os.path.join(MODELS_ROOT_DIR, "voice", "*.onnx")):
        discovered.append((os.path.abspath(p), "voice"))
    bn_vocoder = os.path.join(MODELS_ROOT_DIR, "voice", "indic_tiny_bengali", "onnx", "vocoder.onnx")
    if os.path.isfile(bn_vocoder):
        discovered.append((os.path.abspath(bn_vocoder), "voice"))

    new_models: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for p, kind in discovered:
        low_p = p.lower()
        seen_paths.add(low_p)
        if low_p in by_path:
            existing = dict(by_path[low_p])
            existing["status"] = "installed"
            existing["installed_size_bytes"] = os.path.getsize(p) if os.path.exists(p) else existing.get("installed_size_bytes", 0)
            if kind == "llm" and not existing.get("mmproj_path"):
                existing["mmproj_path"] = find_matching_mmproj(p)
            new_models.append(existing)
        else:
            new_models.append(_infer_metadata_from_filename(p, kind))

    # Keep staged/previously recorded non-missing models only if path still exists or status != installed
    for low_p, m in by_path.items():
        if low_p not in seen_paths and m.get("status") != "installed":
            new_models.append(m)

    reg["models"] = new_models

    # Auto-populate empty specialist role assignments from installed LLMs cleanly
    llms = [m for m in new_models if m.get("kind") == "llm" and m.get("status") == "installed"]
    llm_ids = {m["id"]: m for m in llms}
    assignments = reg["role_assignments"]

    def _pick_first(pred) -> str:
        for m in llms:
            if pred(m):
                return m["id"]
        return llms[0]["id"] if llms else ""

    for role in ROLES:
        cur = assignments.get(role, "")
        if cur and cur in llm_ids:
            continue
        if role in ("general", "creative"):
            assignments[role] = _pick_first(lambda m: "heretic" in m["name"].lower() or "gemma" in m["name"].lower())
        elif role == "coding":
            assignments[role] = _pick_first(lambda m: "coder" in m["name"].lower() or "coding" in (m.get("capabilities") or []))
        elif role == "reasoning":
            assignments[role] = _pick_first(lambda m: "r1" in m["name"].lower() or "reasoning" in (m.get("capabilities") or []) or "coder" in m["name"].lower())
        elif role == "vision":
            assignments[role] = _pick_first(lambda m: bool(m.get("mmproj_path")) or "vision" in (m.get("capabilities") or []))
        elif role in ("lightweight", "cpu"):
            # Pick smallest installed LLM cleanly
            small = sorted(llms, key=lambda m: m.get("file_size_bytes", 0))
            assignments[role] = small[0]["id"] if small else ""

    save_registry(reg)
    return reg


def list_models(kind: str = "llm") -> list[dict[str, Any]]:
    reg = sync_installed_models()
    if not kind:
        return list(reg["models"])
    return [m for m in reg["models"] if m.get("kind") == kind]


def find_registered_model(name_or_path_or_id: str) -> dict[str, Any] | None:
    if not name_or_path_or_id:
        return None
    q = name_or_path_or_id.strip().lower()
    reg = load_registry()
    if not reg.get("models"):
        reg = sync_installed_models()
    for m in reg.get("models", []):
        if (
            m.get("id", "").lower() == q
            or os.path.basename(m.get("install_path") or "").lower() == os.path.basename(q)
            or m.get("name", "").lower() == q
            or q in os.path.basename(m.get("install_path") or "").lower()
        ):
            return m
    return None


def get_model_for_role(role: str) -> dict[str, Any] | None:
    reg = sync_installed_models()
    mid = reg.get("role_assignments", {}).get(role) or reg.get("role_assignments", {}).get("general") or ""
    if mid:
        for m in reg["models"]:
            if m.get("id") == mid and os.path.isfile(m.get("install_path") or ""):
                return m
    llms = [m for m in reg["models"] if m.get("kind") == "llm" and os.path.isfile(m.get("install_path") or "")]
    return llms[0] if llms else None


def assign_role(role: str, model_id: str) -> tuple[bool, str]:
    if role not in ROLES:
        return False, f"Unknown role: {role}"
    reg = sync_installed_models()
    target = next((m for m in reg["models"] if m.get("id") == model_id and os.path.isfile(m.get("install_path") or "")), None)
    if not target:
        return False, f"Installed model '{model_id}' not found."
    prev = reg["role_assignments"].get(role, "")
    if prev and prev != model_id:
        hist = list(reg["role_history"].get(role) or [])
        hist.append({"model_id": prev, "replaced_at": _now_iso()})
        reg["role_history"][role] = hist[-10:]
    reg["role_assignments"][role] = model_id
    save_registry(reg)
    return True, f"Assigned '{target['name']}' to role '{role}'."


def rollback_role(role: str) -> tuple[bool, str]:
    if role not in ROLES:
        return False, f"Unknown role: {role}"
    reg = sync_installed_models()
    hist = list(reg["role_history"].get(role) or [])
    while hist:
        prev_item = hist.pop()
        prev_id = prev_item.get("model_id", "")
        target = next((m for m in reg["models"] if m.get("id") == prev_id and os.path.isfile(m.get("install_path") or "")), None)
        if target:
            reg["role_assignments"][role] = prev_id
            reg["role_history"][role] = hist
            save_registry(reg)
            return True, f"Rolled back '{role}' to '{target['name']}'."
    return False, f"No valid previous installed model in rollback history for '{role}'."


def update_model_config(
    model_id: str,
    *,
    system_prompt: str | None = None,
    context_default: int | None = None,
    params: dict[str, Any] | None = None,
) -> bool:
    reg = sync_installed_models()
    for m in reg["models"]:
        if m.get("id") == model_id:
            if system_prompt is not None:
                m["system_prompt"] = system_prompt
            if context_default is not None:
                m["context_default"] = int(context_default)
            if params is not None:
                merged = dict(m.get("params") or {})
                merged.update(params)
                m["params"] = merged
            save_registry(reg)
            return True
    return False


def record_benchmark(model_id_or_path: str, tok_per_s: float, prompt_tok_per_s: float, load_s: float) -> None:
    reg = sync_installed_models()
    q = model_id_or_path.lower()
    for m in reg["models"]:
        if m.get("id", "").lower() == q or os.path.abspath(m.get("install_path") or "").lower() == os.path.abspath(model_id_or_path).lower():
            m["measured_tok_per_s"] = round(float(tok_per_s), 2)
            m["measured_prompt_tok_per_s"] = round(float(prompt_tok_per_s), 2)
            m["measured_load_s"] = round(float(load_s), 2)
            m["benchmarked_at"] = _now_iso()
            save_registry(reg)
            break
