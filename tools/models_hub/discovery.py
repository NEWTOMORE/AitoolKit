"""Live Hugging Face model discovery, hardware-fit ranking, comparison & voice/music catalogs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re
from typing import Any
import urllib.parse
import urllib.request

from core.hardware_monitor import estimate_model_fit, run_hardware_scan
from storage.storage_manager import check_storage_budget, ensure_storage_layout, get_storage_stats
from .registry import get_model_for_role

# Seed query descriptors for live Hugging Face discovery (never blindly hardcoded as static weights)
CATEGORY_QUERIES: dict[str, list[dict[str, str]]] = {
    "uncensored": [
        {"repo": "mradermacher/Huihui-Qwen3.5-4B-abliterated-GGUF", "role": "uncensored", "notes": "Abliterated low-refusal Qwen 3.5 4B; fast & comfortable in 8GB VRAM."},
        {"repo": "mradermacher/Huihui-Qwen3.5-9B-abliterated-GGUF", "role": "uncensored", "notes": "Abliterated Qwen 3.5 9B; strong intelligence, tight VRAM at Q4_K_S / IQ4_XS."},
        {"repo": "DavidAU/Qwen3.5-9B-The-Defiant-Fable-Uncensored-Heretic-NEO-IMATRIX-MAX-MTP-GGUF", "role": "uncensored", "notes": "Heretic + creative/unfiltered 9B tune; ~6.0 GB IQ4_XS is tight on 8GB VRAM."},
        {"repo": "llmfan46/gemma-4-E4B-it-ultra-uncensored-heretic-GGUF", "role": "uncensored", "notes": "Ultra-uncensored Gemma 4 E4B Heretic variant (~4.97 GB Q4_K_M)."},
        {"repo": "dphn/Dolphin3.0-Llama3.1-8B-GGUF", "role": "uncensored", "notes": "Dolphin 3.0 Llama 3.1 8B uncensored instruct/RP (~4.58 GB Q4_K_M)."},
    ],
    "general": [
        {"repo": "unsloth/Qwen3.5-4B-GGUF", "role": "general", "notes": "Compact Qwen 3.5 4B (~2.55 GB Q4_K_M); fast on Arc A580 with plenty of KV headroom."},
        {"repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF", "role": "general", "notes": "Qwen3 4B Instruct (~2.33 GB Q4_K_M); strong general instruction following."},
        {"repo": "mradermacher/Huihui-Qwen3.5-4B-abliterated-GGUF", "role": "general", "notes": "Low-refusal Qwen 3.5 4B general assistant (~2.52 GB Q4_K_M)."},
    ],
    "creative": [
        {"repo": "llmfan46/gemma-4-E4B-it-ultra-uncensored-heretic-GGUF", "role": "creative", "notes": "Strong prose & creative freedom (~4.97 GB Q4_K_M)."},
        {"repo": "DavidAU/Qwen3.5-9B-The-Defiant-Fable-Uncensored-Heretic-NEO-IMATRIX-MAX-MTP-GGUF", "role": "creative", "notes": "Creative storytelling & roleplay tune (tight 8GB VRAM at IQ4_XS)."},
        {"repo": "dphn/Dolphin3.0-Llama3.1-8B-GGUF", "role": "creative", "notes": "Classic uncensored Dolphin roleplay/creative model (~4.58 GB Q4_K_M)."},
    ],
    "coding": [
        {"repo": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF", "role": "coding", "notes": "Already installed: strong 7B coding specialist (~4.36 GB Q4_K_M)."},
        {"repo": "bartowski/Qwen2.5-Coder-7B-Instruct-abliterated-GGUF", "role": "coding", "notes": "Abliterated Qwen 2.5 Coder 7B for unrestricted security/coding education."},
        {"repo": "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF", "role": "coding", "notes": "Lightweight 3B coder (~1.93 GB Q4_K_M) for fast edits or CPU fallback."},
    ],
    "reasoning": [
        {"repo": "bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF", "role": "reasoning", "notes": "DeepSeek R1 distilled 7B reasoning specialist (~4.36 GB Q4_K_M)."},
        {"repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF", "role": "reasoning", "notes": "Fast 4B analytical model (~2.33 GB Q4_K_M)."},
    ],
    "vision": [
        {"repo": "Qwen/Qwen3-VL-4B-Instruct-GGUF", "role": "vision", "notes": "Compact 4B multimodal vision model + Q8_0 mmproj (~2.75 GB total)."},
        {"repo": "unsloth/Qwen3.5-4B-GGUF", "role": "vision", "notes": "Supports multimodal mmproj for screenshots & UI inspection."},
    ],
    "lightweight": [
        {"repo": "unsloth/Qwen3.5-2B-GGUF", "role": "lightweight", "notes": "Ultra-fast 2B (~1.19 GB Q4_K_M); minimal VRAM/RAM usage."},
        {"repo": "unsloth/Llama-3.2-3B-Instruct-GGUF", "role": "lightweight", "notes": "Fast Llama 3.2 3B (~1.88 GB Q4_K_M)."},
        {"repo": "unsloth/Qwen3.5-4B-GGUF", "role": "lightweight", "notes": "4B sweet spot (~2.55 GB Q4_K_M)."},
    ],
    "cpu": [
        {"repo": "unsloth/Qwen3.5-2B-GGUF", "role": "cpu", "notes": "Ideal for Ryzen 5 5500 CPU-only (~1.19 GB Q4_K_M, ~1.8 GB RAM)."},
        {"repo": "unsloth/Llama-3.2-3B-Instruct-GGUF", "role": "cpu", "notes": "Fast CPU inference (~1.88 GB Q4_K_M, ~2.6 GB RAM)."},
        {"repo": "Qwen/Qwen2.5-3B-Instruct-GGUF", "role": "cpu", "notes": "Reliable 3B CPU fallback (~1.93 GB Q4_K_M)."},
    ],
}


def _hf_get_json(url: str, timeout: float = 6.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "AI-Toolkit-Discovery/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


def _pick_best_gguf(siblings: list[dict[str, Any]], *, prefer_cpu: bool = False) -> tuple[dict | None, dict | None]:
    """Select the single most practical quantization for 8GB Arc A580 + 16GB RAM and matching mmproj."""
    ggufs: list[dict[str, Any]] = []
    mmprojs: list[dict[str, Any]] = []
    for s in siblings:
        fn = str(s.get("rfilename") or "")
        if not fn.lower().endswith(".gguf"):
            continue
        sz = int(s.get("size") or (s.get("lfs") or {}).get("size") or 0)
        sha = str((s.get("lfs") or {}).get("sha256") or "")
        item = {"filename": fn, "size_bytes": sz, "size_gb": round(sz / (1024 ** 3), 2), "sha256": sha}
        if "mmproj" in fn.lower():
            mmprojs.append(item)
        elif "-00001-of-" not in fn.lower() and "-00002-of-" not in fn.lower():
            ggufs.append(item)

    if not ggufs:
        return None, None

    # Preference order for 8GB VRAM practical quality/size ratio
    priority = ("Q4_K_M", "Q4_K_S", "IQ4_XS", "Q3_K_M", "Q5_K_M") if not prefer_cpu else ("Q4_K_M", "Q4_K_S", "IQ4_XS", "Q3_K_M")
    chosen = None
    for q in priority:
        matches = [g for g in ggufs if q.lower() in g["filename"].lower()]
        if matches:
            # For 9B models on 8GB VRAM, prefer Q4_K_S / IQ4_XS if Q4_K_M exceeds 5.8 GB
            cand = matches[0]
            if cand["size_gb"] > 5.8 and q == "Q4_K_M":
                smaller = [g for g in ggufs if any(sq.lower() in g["filename"].lower() for sq in ("IQ4_XS", "Q4_K_S", "Q3_K_M"))]
                if smaller:
                    chosen = sorted(smaller, key=lambda x: x["size_gb"], reverse=True)[0]
                    break
            chosen = cand
            break
    if chosen is None:
        fits = [g for g in ggufs if 0.5 <= g["size_gb"] <= 6.2]
        chosen = fits[0] if fits else ggufs[0]

    chosen_mm = None
    if mmprojs:
        q8 = [m for m in mmprojs if "q8_0" in m["filename"].lower()]
        chosen_mm = q8[0] if q8 else sorted(mmprojs, key=lambda x: x["size_bytes"])[0]
    return chosen, chosen_mm


def _evaluate_storage_status(size_bytes: int) -> tuple[bool, str]:
    ok_budget, budget_msg = check_storage_budget(size_bytes, is_model_download=True)
    st = get_storage_stats()
    if ok_budget:
        if st.get("unlimited") or st["max_storage_gb"] <= 0:
            free_gb = st["disk_free_bytes"] / (1024 ** 3)
            return True, f"Unlimited (C:\\ {free_gb:.1f} GB free)"
        used_gb = st["total_ai_models_bytes"] / (1024 ** 3)
        rem_gb = st["remaining_bytes"] / (1024 ** 3)
        return True, f"Fits {st['max_storage_gb']:.1f} GB model allowance ({used_gb:.2f} GB used, {rem_gb:.2f} GB left)"
    return False, budget_msg


def _build_gguf_file_entries(siblings: list[dict[str, Any]], repo_id: str, category: str) -> tuple[list[dict[str, Any]], dict | None]:
    """Build detailed per-file GGUF metadata + compatibility list for all .gguf weights in a repo."""
    best_gguf, best_mm = _pick_best_gguf(siblings, prefer_cpu=(category == "cpu"))
    best_fn = best_gguf["filename"] if best_gguf else ""
    is_cpu = category == "cpu"
    entries: list[dict[str, Any]] = []

    for s in siblings:
        fn = str(s.get("rfilename") or "")
        if not fn.lower().endswith(".gguf") or "mmproj" in fn.lower():
            continue
        sz = int(s.get("size") or (s.get("lfs") or {}).get("size") or 0)
        sz_gb = round(sz / (1024 ** 3), 2)
        sha = str((s.get("lfs") or {}).get("sha256") or "")
        is_split = bool(re.search(r"-\d{5}-of-\d{5}\.gguf$", fn, re.I))
        quant_m = re.search(r"(IQ\d+_[A-Z0-9]+|Q\d+_[A-Z0-9_]+|F16|BF16)", fn, re.I)
        quant = quant_m.group(1).upper() if quant_m else "GGUF"

        fit = estimate_model_fit(
            sz_gb,
            ctx_size=4096 if not is_cpu else 2048,
            gpu_layers=0 if is_cpu else 99,
            kv_quant="q8_0",
        )
        if is_split:
            compatible = False
            reason = "Multi-part split shard (single-file GGUF required)."
            verdict = "Incompatible (Split Shard)"
        elif sz_gb > 12.5:
            compatible = False
            reason = f"File size ({sz_gb:.2f} GB) exceeds 16 GB system RAM + 8 GB Arc A580 capacity."
            verdict = "Incompatible (Too Large)"
        else:
            compatible = True
            reason = ""
            verdict = fit["verdict"]

        entries.append({
            "filename": fn,
            "quantization": quant,
            "size_bytes": sz,
            "size_gb": sz_gb,
            "sha256": sha,
            "download_url": f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(fn)}",
            "fit_verdict": verdict,
            "est_vram_gb": fit["est_vram_gb"],
            "est_ram_gb": fit["est_ram_gb"],
            "recommended_ctx": fit["recommended_ctx"],
            "compatible": compatible,
            "incompatible_reason": reason,
            "recommended": (fn == best_fn),
        })

    entries.sort(key=lambda e: (not e["recommended"], not e["compatible"], abs(e["size_gb"] - 3.5), e["filename"]))
    return entries, best_mm


def inspect_hf_repo(
    repo_id: str,
    category: str = "general",
    notes: str = "",
    timeout: float = 6.0,
    *,
    allow_incompatible: bool = False,
) -> dict[str, Any] | None:
    """Query live Hugging Face repo metadata, list all GGUF files, sizes, SHA-256 & compatibility."""
    url = f"https://huggingface.co/api/models/{urllib.parse.quote(repo_id, safe='/')}?blobs=true"
    d = _hf_get_json(url, timeout=timeout)
    siblings = d.get("siblings") or []
    entries, mm = _build_gguf_file_entries(siblings, repo_id, category)

    lic = (d.get("cardData") or {}).get("license")
    if isinstance(lic, list):
        lic = ", ".join(str(x) for x in lic)
    if not lic:
        lic = next((t.split(":", 1)[1] for t in (d.get("tags") or []) if t.startswith("license:")), "Check model card")

    if not entries:
        if not allow_incompatible:
            return None
        return {
            "repo_id": repo_id,
            "name": repo_id.split("/")[-1],
            "developer": repo_id.split("/")[0],
            "category": category,
            "filename": "",
            "download_url": "",
            "size_bytes": 0,
            "size_gb": 0.0,
            "sha256": "",
            "quantization": "Non-GGUF",
            "mmproj_filename": "",
            "mmproj_url": "",
            "mmproj_size_bytes": 0,
            "mmproj_size_gb": 0.0,
            "downloads": int(d.get("downloads") or 0),
            "likes": int(d.get("likes") or 0),
            "license": str(lic),
            "fit_verdict": "Incompatible (No GGUF files)",
            "est_vram_gb": 0.0,
            "est_ram_gb": 0.0,
            "recommended_ctx": 0,
            "compatible": False,
            "incompatible_reason": "Repository contains no GGUF weights compatible with llama.cpp.",
            "available_ggufs": [],
            "storage_ok": True,
            "storage_note": "N/A",
            "notes": "Repository has no GGUF files compatible with llama.cpp.",
            "provenance": "Live Hugging Face API",
            "discovered_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    primary = entries[0]
    ok_budget, budget_msg = _evaluate_storage_status(primary["size_bytes"])

    return {
        "repo_id": repo_id,
        "name": repo_id.split("/")[-1].replace("-GGUF", ""),
        "developer": repo_id.split("/")[0],
        "category": category,
        "filename": primary["filename"],
        "download_url": primary["download_url"],
        "size_bytes": primary["size_bytes"],
        "size_gb": primary["size_gb"],
        "sha256": primary["sha256"],
        "quantization": primary["quantization"],
        "mmproj_filename": mm["filename"] if mm else "",
        "mmproj_url": (f"https://huggingface.co/{repo_id}/resolve/main/{urllib.parse.quote(mm['filename'])}" if mm else ""),
        "mmproj_size_bytes": int(mm["size_bytes"]) if mm else 0,
        "mmproj_size_gb": mm["size_gb"] if mm else 0.0,
        "downloads": int(d.get("downloads") or 0),
        "likes": int(d.get("likes") or 0),
        "license": str(lic),
        "fit_verdict": primary["fit_verdict"],
        "est_vram_gb": primary["est_vram_gb"],
        "est_ram_gb": primary["est_ram_gb"],
        "recommended_ctx": primary["recommended_ctx"],
        "compatible": primary["compatible"],
        "incompatible_reason": primary["incompatible_reason"],
        "available_ggufs": entries,
        "storage_ok": ok_budget,
        "storage_note": budget_msg,
        "notes": notes,
        "provenance": "Live Hugging Face API + Hardware Fit Estimate",
        "discovered_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def discover_models(category: str = "uncensored", search_query: str = "", limit: int = 6) -> dict[str, Any]:
    """Discover & verify live Hugging Face GGUF candidates for category/query; falls back to cached JSON when offline."""
    paths = ensure_storage_layout()
    cache_file = paths["discovery_cache_file"]
    run_hardware_scan(force_refresh=False)

    cache_data: dict[str, Any] = {}
    if os.path.isfile(cache_file):
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                cache_data = json.load(f)
        except Exception:
            cache_data = {}

    results: list[dict[str, Any]] = []
    online_ok = True
    err_msg = ""
    sq = search_query.strip()

    try:
        targets: list[dict[str, str]] = []
        if sq:
            url = "https://huggingface.co/api/models?" + urllib.parse.urlencode({
                "search": f"{sq} GGUF",
                "filter": "gguf",
                "sort": "downloads",
                "direction": -1,
                "limit": max(4, limit + 2),
            })
            raw = _hf_get_json(url, timeout=6.0)
            if not raw:
                fallback_url = "https://huggingface.co/api/models?" + urllib.parse.urlencode({
                    "search": sq,
                    "sort": "downloads",
                    "direction": -1,
                    "limit": max(4, limit + 2),
                })
                raw = _hf_get_json(fallback_url, timeout=6.0)
            for item in (raw or [])[:limit]:
                rid = str(item.get("id") or "")
                if rid:
                    targets.append({"repo": rid, "role": category, "notes": "Live Hugging Face search result."})
        else:
            targets = list(CATEGORY_QUERIES.get(category, CATEGORY_QUERIES["general"]))[:limit]

        for t in targets:
            try:
                info = inspect_hf_repo(
                    t["repo"], category=t["role"], notes=t["notes"], timeout=6.0, allow_incompatible=bool(sq)
                )
                if info:
                    results.append(info)
            except Exception:
                continue

        if results:
            cache_key = f"{category}:{search_query.strip().lower()}"
            cache_data[cache_key] = {
                "cached_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "items": results,
            }
            tmp = cache_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cache_data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, cache_file)
    except Exception as exc:
        online_ok = False
        err_msg = str(exc)

    if not results:
        cache_key = f"{category}:{search_query.strip().lower()}"
        cached = cache_data.get(cache_key)
        if cached and cached.get("items"):
            refreshed_items: list[dict[str, Any]] = []
            for item in cached["items"]:
                copy_item = dict(item)
                ok_b, note_b = _evaluate_storage_status(int(copy_item.get("size_bytes") or 0))
                copy_item["storage_ok"] = ok_b
                copy_item["storage_note"] = note_b
                refreshed_items.append(copy_item)
            return {
                "online": False,
                "from_cache": True,
                "cached_at": cached.get("cached_at", ""),
                "items": refreshed_items,
                "error": err_msg or "Offline — showing cached live discovery snapshot.",
            }
        return {"online": online_ok, "from_cache": False, "items": [], "error": err_msg or "No matching GGUF models discovered."}

    return {"online": True, "from_cache": False, "items": results, "error": ""}


def compare_candidate_with_installed(candidate: dict[str, Any], role: str = "general") -> dict[str, Any]:
    """Compare a discovered candidate against currently active model for a role."""
    current = get_model_for_role(role)
    cur_gb = round((current.get("file_size_bytes") or 0) / (1024 ** 3), 2) if current else 0.0
    cand_gb = float(candidate.get("size_gb") or 0.0)
    delta_gb = round(cand_gb - cur_gb, 2)
    pros: list[str] = []
    cons: list[str] = []

    if candidate.get("fit_verdict", "").startswith("Comfortable"):
        pros.append(f"Fits comfortably ({candidate['fit_verdict']}, est. {candidate['est_vram_gb']} GB VRAM / {candidate['est_ram_gb']} GB RAM).")
    elif "Tight" in candidate.get("fit_verdict", ""):
        cons.append(f"Tight memory headroom ({candidate['fit_verdict']}, est. {candidate['est_vram_gb']} GB VRAM) — cap context at 4K with q8_0 KV.")
    else:
        cons.append(f"Risk of slow spill ({candidate.get('fit_verdict')}).")

    if "abliterated" in candidate.get("name", "").lower() or "heretic" in candidate.get("name", "").lower():
        pros.append("Low-refusal / abliterated weights reduce false refusals on creative & dark fiction.")
    if candidate.get("mmproj_filename"):
        pros.append(f"Includes vision projector ({candidate['mmproj_filename']}, +{candidate['mmproj_size_gb']} GB).")
    if not candidate.get("storage_ok", True):
        cons.append(candidate.get("storage_note") or "Exceeds configured AI storage limit or free disk space.")
    if current:
        pros.append(f"Existing model '{current['name']}' will be preserved on disk for instant rollback.")

    return {
        "role": role,
        "installed_name": current["name"] if current else "None",
        "installed_size_gb": cur_gb,
        "candidate_name": f"{candidate['name']} ({candidate['quantization']})",
        "candidate_size_gb": cand_gb,
        "size_delta_gb": delta_gb,
        "pros": pros,
        "cons": cons,
        "storage_ok": candidate.get("storage_ok", True),
        "storage_note": candidate.get("storage_note", ""),
    }


def get_audio_voice_music_catalog() -> dict[str, list[dict[str, str]]]:
    """Verified local Voice (TTS/STT) and Music model comparison catalog for Ryzen 5 5500 + Arc A580."""
    return {
        "voice_tts": [
            {
                "name": "Indic Tiny TTS Bengali (ONNX)",
                "languages": "Bangla (bn)",
                "status": "Installed",
                "size": "~91 MB ONNX",
                "hardware": "CPU (Ryzen 5 5500, faster than real-time)",
                "quality": "Clear natural Bangla pronunciation, female/male presets, no espeak dependency.",
            },
            {
                "name": "Kokoro-ONNX v1.0 (int8)",
                "languages": "English (US/UK), Hindi",
                "status": "Installed",
                "size": "~120 MB (model + voices)",
                "hardware": "CPU ONNX (~10x+ faster than real-time)",
                "quality": "Very natural English voices (af_heart, bm_george, etc.) + Hindi support.",
            },
            {
                "name": "Meta MMS-TTS Bengali (VITS ONNX)",
                "languages": "Bangla (bn)",
                "status": "Optional Download (Hugging Face)",
                "size": "~145 MB",
                "hardware": "CPU ONNX",
                "quality": "Single-speaker VITS; decent intelligibility, slightly more robotic prosody than Indic Tiny TTS.",
            },
            {
                "name": "Indic Parler-TTS",
                "languages": "Bangla, Hindi, English + Indic",
                "status": "Cached (~3.49 GB)",
                "size": "~3.5 GB",
                "hardware": "Heavy PyTorch/CPU (slow without XPU/CUDA)",
                "quality": "Expressive prompt-controlled narration, but much heavier/slower on 16GB CPU than Indic Tiny ONNX.",
            },
        ],
        "voice_stt": [
            {
                "name": "Gemma 4 E4B Multimodal Audio",
                "languages": "Multilingual (EN/BN/etc.)",
                "status": "Installed (via llama-cli + mmproj)",
                "size": "Shared with installed Gemma 4 E4B",
                "hardware": "Intel Arc A580 Vulkan0",
                "quality": "Works immediately for short audio clips, speech transcription & summarization.",
            },
            {
                "name": "Faster-Whisper (CTranslate2 INT8, small/base)",
                "languages": "99 languages incl. Bangla & English",
                "status": "Optional (`pip install faster-whisper`, +~250-500 MB model)",
                "size": "~150 MB (base) / ~480 MB (small)",
                "hardware": "CPU Ryzen 5 5500 (INT8 fast) — no CUDA needed",
                "quality": "Gold-standard local timestamped transcription for long recordings.",
            },
        ],
        "music": [
            {
                "name": "Built-in Multi-Track Studio Synth (NumPy/SciPy)",
                "capabilities": "Instrumental + Chord/Melody/Bass/Drums + Optional TTS Vocal Guide",
                "status": "Installed & Ready Offline",
                "size": "0 MB extra",
                "hardware": "CPU (<1s render)",
                "limitations": "Synthesized/electronic instrumentation rather than neural studio audio; completely offline and instant.",
            },
            {
                "name": "ACE-Step v1.5 (Base / OpenVINO / ONNX)",
                "capabilities": "Full-song diffusion with vocals + lyrics + accompaniment",
                "status": "Optional External Download (User Approval Required)",
                "size": "~5–8 GB weights",
                "hardware": "Tight on 8 GB VRAM + 16 GB RAM; native PyTorch targets CUDA/MPS; requires OpenVINO/ONNX or Intel XPU PyTorch with CPU offload on Arc A580.",
                "limitations": "Not natively accelerated via Vulkan llama.cpp; slow on pure CPU.",
            },
            {
                "name": "DiffRhythm (Base / ONNX)",
                "capabilities": "Full-length songs with vocals & timed lyrics",
                "status": "Optional External Download (User Approval Required)",
                "size": "~3–5 GB",
                "hardware": "8 GB VRAM minimum with aggressive offloading; CUDA primary, ONNX/CPU fallback is slow.",
                "limitations": "Requires dedicated PyTorch/ONNX audio environment; verify Intel XPU or CPU offload speed first.",
            },
            {
                "name": "MusicGen Small (300M, ONNX/OpenVINO)",
                "capabilities": "Instrumental music loops (30s)",
                "status": "Optional External Download (User Approval Required)",
                "size": "~1.2–1.8 GB",
                "hardware": "Feasible on Ryzen 5 5500 CPU / OpenVINO Intel Arc",
                "limitations": "Instrumental only (no singing vocals/lyrics).",
            },
        ],
    }
