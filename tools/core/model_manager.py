"""Model-aware capabilities, context presets, token budgeting, and dynamic registry bridge."""

from __future__ import annotations

from dataclasses import dataclass
import os

CONTEXT_PRESETS: dict[str, dict[str, int | str]] = {
    "Low Memory": {"ctx_size": 2048, "max_output_tokens": 1024, "note": "Minimal KV cache (~0.3 GB); safest when GPU is busy or running CPU."},
    "Balanced": {"ctx_size": 4096, "max_output_tokens": 1536, "note": "Recommended default for 7B–9B Q4_K_M models on 8 GB VRAM."},
    "Long Context": {"ctx_size": 8192, "max_output_tokens": 2048, "note": "Comfortable on 3B–4B models on 8 GB VRAM; tight on 8B–9B (use q8_0 KV cache)."},
    "Maximum Practical": {"ctx_size": 16384, "max_output_tokens": 2048, "note": "Best suited for 1B–4B models or 7B+ with q8_0 KV cache & flash-attn."},
}


@dataclass(frozen=True)
class ModelProfile:
    name: str
    context_window: int
    max_output_tokens: int
    supports_vision: bool
    supports_audio: bool
    supports_native_tools: bool
    chars_per_token: float = 3.6
    model_id: str = ""
    system_prompt_override: str = ""
    recommended_gpu_layers: int = 99
    file_size_gb: float = 0.0


PROFILES: dict[str, ModelProfile] = {
    "gemma-4-e4b": ModelProfile(
        name="Gemma 4 E4B Heretic",
        context_window=8192,
        max_output_tokens=2048,
        supports_vision=True,
        supports_audio=True,
        supports_native_tools=False,
        file_size_gb=4.97,
    ),
    "qwen2.5-coder-7b": ModelProfile(
        name="Qwen 2.5 Coder 7B",
        context_window=4096,
        max_output_tokens=1536,
        supports_vision=False,
        supports_audio=False,
        supports_native_tools=False,
        file_size_gb=4.36,
    ),
}


def get_profile(model_filename: str = "", *, ctx_override: int = 0, max_out_override: int = 0) -> ModelProfile:
    """Resolve model capabilities dynamically from registry first, then sensible filename heuristics."""
    raw = (model_filename or "").strip()
    base = os.path.basename(raw).lower() if raw else ""

    # Bridge dynamically to models_hub.registry when available
    try:
        from models_hub.registry import find_registered_model
        reg = find_registered_model(raw)
        if reg:
            ctx = int(ctx_override or reg.get("context_default") or 4096)
            max_out = int(max_out_override or min(2048, max(512, ctx // 4)))
            caps = set(reg.get("capabilities") or [])
            params = reg.get("params") or {}
            return ModelProfile(
                name=str(reg.get("name") or os.path.basename(raw)),
                context_window=ctx,
                max_output_tokens=max_out,
                supports_vision=("vision" in caps or bool(reg.get("mmproj_path"))),
                supports_audio=("audio" in caps),
                supports_native_tools=("tools" in caps),
                model_id=str(reg.get("id") or ""),
                system_prompt_override=str(reg.get("system_prompt") or ""),
                recommended_gpu_layers=int(params.get("gpu_layers", 99)),
                file_size_gb=round(float(reg.get("file_size_bytes") or 0) / (1024 ** 3), 2),
            )
    except Exception:
        pass

    if "qwen" in base or "coder" in base:
        prof = PROFILES["qwen2.5-coder-7b"]
    elif "gemma" in base or not base:
        prof = PROFILES["gemma-4-e4b"]
    else:
        # Generic GGUF heuristic based on parameter tag
        is_small = any(k in base for k in ("1b", "1.5b", "2b", "3b", "4b"))
        is_vl = any(k in base for k in ("-vl", "vision", "llava"))
        ctx = 8192 if is_small else 4096
        prof = ModelProfile(
            name=os.path.basename(raw) or "Local GGUF",
            context_window=ctx,
            max_output_tokens=min(2048, ctx // 4),
            supports_vision=is_vl,
            supports_audio=False,
            supports_native_tools=False,
        )

    if ctx_override or max_out_override:
        ctx = int(ctx_override or prof.context_window)
        max_out = int(max_out_override or min(prof.max_output_tokens, max(512, ctx // 3)))
        return ModelProfile(
            name=prof.name,
            context_window=ctx,
            max_output_tokens=max_out,
            supports_vision=prof.supports_vision,
            supports_audio=prof.supports_audio,
            supports_native_tools=prof.supports_native_tools,
            chars_per_token=prof.chars_per_token,
            model_id=prof.model_id,
            system_prompt_override=prof.system_prompt_override,
            recommended_gpu_layers=prof.recommended_gpu_layers,
            file_size_gb=prof.file_size_gb,
        )
    return prof


def estimate_tokens(text: str, profile: ModelProfile | None = None) -> int:
    if not text:
        return 0
    cpt = profile.chars_per_token if profile else 3.6
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    ascii_chars = len(text) - non_ascii
    est = (ascii_chars / cpt) + (non_ascii / 1.5)
    return max(1, int(est))


def fit_text_budget(text: str, max_tokens: int, profile: ModelProfile | None = None) -> str:
    if not text or max_tokens <= 0:
        return ""
    if estimate_tokens(text, profile) <= max_tokens:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if estimate_tokens(text[:mid], profile) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    cut = max(0, lo - 24)
    return text[:cut].rstrip() + "\n...[truncated]"


def recommend_context_size(file_size_gb: float, vram_gb: float = 7.9, gpu_layers: int = 99) -> dict:
    """Recommend safe context size & KV quant for Intel Arc A580 8GB or CPU mode."""
    if gpu_layers == 0:
        return {"ctx_size": 4096, "kv_quant": "", "preset": "Balanced", "reason": "CPU mode: 4K keeps prompt processing responsive."}
    if file_size_gb <= 3.0:
        return {"ctx_size": 8192, "kv_quant": "", "preset": "Long Context", "reason": "Small model (<=3 GB) fits 8K+ comfortably inside 8 GB VRAM."}
    if file_size_gb <= 5.2:
        return {"ctx_size": 8192 if vram_gb >= 7.5 else 4096, "kv_quant": "q8_0", "preset": "Long Context", "reason": "4B–7B Q4 fits 8K with q8_0 KV cache on 8 GB VRAM."}
    return {"ctx_size": 4096, "kv_quant": "q8_0", "preset": "Balanced", "reason": "8B–9B model (>5.2 GB) uses 4K + q8_0 KV cache to avoid VRAM spill."}
