"""Optional transparent specialist model router with manual lock & explicit switch notification."""

from __future__ import annotations

import os
from typing import Any

from models_hub.registry import find_registered_model, get_model_for_role, list_models

_TASK_TO_ROLE: dict[str, str] = {
    "programming": "coding",
    "diagnostic": "coding",
    "blender": "coding",
    "creative": "creative",
    "bangla_story": "creative",
    "document": "creative",
    "math": "reasoning",
    "vision": "vision",
    "educational": "general",
    "research": "general",
    "voice": "creative",
    "agent": "coding",
    "general": "general",
}


def select_model_for_turn(
    *,
    task_type: str,
    has_image: bool = False,
    has_audio: bool = False,
    routing_mode: str = "manual",     # 'manual' | 'auto'
    manual_model: str = "",
    current_loaded_path: str = "",
    gpu_busy: bool = False,
    simple_prompt: bool = False,
) -> dict[str, Any]:
    """Return {'model': dict | None, 'role': str, 'reason': str, 'switched': bool, 'gpu_layers': int}."""
    installed = list_models("llm")
    if not installed:
        return {"model": None, "role": "general", "reason": "No installed GGUF models found.", "switched": False, "gpu_layers": 99}

    # Manual lock always wins unless vision/audio explicitly needs a multimodal model and user chose Auto
    if routing_mode != "auto" and manual_model.strip():
        chosen = find_registered_model(manual_model) or installed[0]
        gpu_layers = 0 if gpu_busy else int((chosen.get("params") or {}).get("gpu_layers", 99))
        cur_base = os.path.basename(current_loaded_path or "").lower()
        new_base = os.path.basename(chosen.get("install_path") or "").lower()
        return {
            "model": chosen,
            "role": "locked",
            "reason": f"Manual selection locked to {chosen['name']}.",
            "switched": bool(cur_base and cur_base != new_base),
            "gpu_layers": gpu_layers,
        }

    # Optional Automatic Routing
    if gpu_busy:
        target_role = "cpu"
        reason = "GPU busy — routing to CPU-friendly model."
    elif has_image or has_audio:
        target_role = "vision"
        reason = "Multimodal attachment detected — routing to Vision-capable model."
    elif simple_prompt and task_type == "general":
        lw = get_model_for_role("lightweight")
        gen = get_model_for_role("general")
        if lw and gen and lw["id"] != gen["id"]:
            target_role = "lightweight"
            reason = f"Short simple prompt — routing to lightweight model ({lw['name']})."
        else:
            target_role = "general"
            reason = "Routing to General-Purpose model."
    else:
        target_role = _TASK_TO_ROLE.get(task_type, "general")
        reason = f"Task classified as '{task_type}' — routing to '{target_role}' specialist."

    chosen = get_model_for_role(target_role) or installed[0]
    gpu_layers = 0 if target_role == "cpu" or gpu_busy else int((chosen.get("params") or {}).get("gpu_layers", 99))

    cur_base = os.path.basename(current_loaded_path or "").lower()
    new_base = os.path.basename(chosen.get("install_path") or "").lower()
    switched = bool(cur_base and cur_base != new_base)
    return {
        "model": chosen,
        "role": target_role,
        "reason": reason,
        "switched": switched,
        "gpu_layers": gpu_layers,
    }
