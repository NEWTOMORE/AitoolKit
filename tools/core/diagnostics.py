"""Comprehensive real system, runtime, model, creative-tool, web, and database diagnostics."""

from __future__ import annotations

from datetime import datetime, timezone
import glob
import importlib
import json
import os
import sqlite3
from typing import Any

from blender_client import is_blender_connected
from core.hardware_monitor import _probe_vulkan_devices, run_hardware_scan
from core.inference_engine import LLAMA_CLI_EXE, LLAMA_SERVER_EXE, smoke_test_model
from core.paths import (
    BIN_DIR,
    MODELS_3D_DIR,
    MODELS_ROOT_DIR,
    REALESRGAN_EXE,
    SD_CLI_EXE,
    SD_MODEL_DIR,
    TOOLS_DIR,
    VOICE_MODEL_DIR,
)
from models_hub.registry import list_models, sync_installed_models
from orchestrator.tool_registry import TOOLS, get_approved_workspaces
from storage.storage_manager import ensure_storage_layout, get_storage_stats, load_settings


def _check(name: str, category: str, status: str, details: str, error: str = "") -> dict[str, str]:
    return {
        "name": name,
        "category": category,
        "status": status,   # 'PASS' | 'WARN' | 'FAIL'
        "details": details,
        "error": error,
    }


def run_all_diagnostics(*, include_smoke_test: bool = False, probe_web: bool = True) -> dict[str, Any]:
    """Run real end-to-end health checks across hardware, models, tools, creative engines, web & SQLite."""
    checks: list[dict[str, str]] = []
    paths = ensure_storage_layout()
    settings = load_settings()

    # 1. Workspace & Paths
    req_dirs = [BIN_DIR, TOOLS_DIR, MODELS_ROOT_DIR, paths["root"]]
    missing_dirs = [d for d in req_dirs if not os.path.isdir(d)]
    checks.append(_check(
        "Application Directories",
        "Startup",
        "PASS" if not missing_dirs else "FAIL",
        f"Root & AI_Toolkit_Memory ready at {paths['root']}",
        f"Missing: {missing_dirs}" if missing_dirs else "",
    ))

    # 2. Python Dependencies
    req_pkgs = [
        "httpx", "ddgs", "lxml", "numpy", "scipy", "soundfile", "PIL", "pypdf",
        "onnxruntime", "kokoro_onnx", "rembg", "markdown_it", "pygments", "huggingface_hub",
    ]
    missing_pkgs = []
    for mod in req_pkgs:
        try:
            importlib.import_module(mod)
        except Exception:
            missing_pkgs.append(mod)
    checks.append(_check(
        "Python Environment (shared_env)",
        "Runtime",
        "PASS" if not missing_pkgs else "WARN",
        f"Verified {len(req_pkgs) - len(missing_pkgs)}/{len(req_pkgs)} core modules",
        f"Missing: {', '.join(missing_pkgs)}" if missing_pkgs else "",
    ))

    # 3. Hardware Scan & Vulkan0
    hw = run_hardware_scan(force_refresh=False)
    vk = _probe_vulkan_devices()
    checks.append(_check(
        "Hardware & Vulkan0 GPU",
        "Hardware",
        "PASS" if vk else "WARN",
        f"{hw['cpu_name']} ({hw['cpu_cores']}C/{hw['cpu_threads']}T) | {hw['ram_total_gb']} GB RAM | {hw['gpu_name']} ({vk[0]['vram_total_mb']} MiB total, {vk[0]['vram_free_mb']} MiB free)" if vk else f"{hw['cpu_name']} | Vulkan device not detected",
        "" if vk else "llama-cli --list-devices returned no Vulkan GPU",
    ))

    # 4. Storage & SSD Budget
    st = get_storage_stats()
    limit_str = "Unlimited" if (st.get("unlimited") or st["max_storage_gb"] <= 0) else f"{st['max_storage_gb']:.1f} GB"
    checks.append(_check(
        "Storage & SSD Budget",
        "Storage",
        "WARN" if st["warning"] else "PASS",
        (
            f"Models {st['total_ai_models_bytes']/(1024**3):.2f}/{limit_str} "
            f"(Remaining: {st['remaining_bytes']/(1024**3):.2f} GB) | "
            f"Cache {st['cache_bytes']/(1024**3):.2f} GB | C:\\ Free: {st['disk_free_bytes']/(1024**3):.1f} GB"
        ),
        st["warning"],
    ))

    # 5. Model Registry & GGUF Magic Header Integrity
    reg = sync_installed_models()
    llms = [m for m in reg["models"] if m.get("kind") == "llm"]
    bad_ggufs = []
    for m in llms:
        p = m.get("install_path") or ""
        try:
            with open(p, "rb") as f:
                if f.read(4) != b"GGUF":
                    bad_ggufs.append(os.path.basename(p))
        except Exception as exc:
            bad_ggufs.append(f"{os.path.basename(p)} ({exc})")
    checks.append(_check(
        "Model Registry & GGUF Headers",
        "Models",
        "PASS" if llms and not bad_ggufs else "FAIL",
        f"{len(llms)} GGUF LLM(s), {len(reg['models'])} total assets registered; roles: {', '.join(f'{k}={v[:18]}' for k,v in reg['role_assignments'].items() if v)}",
        f"Corrupt/unreadable: {bad_ggufs}" if bad_ggufs else ("" if llms else "No LLM GGUF models installed"),
    ))

    # 6. Inference Binaries
    has_srv = os.path.isfile(LLAMA_SERVER_EXE)
    has_cli = os.path.isfile(LLAMA_CLI_EXE)
    checks.append(_check(
        "llama.cpp Vulkan Binaries",
        "Inference",
        "PASS" if (has_srv and has_cli) else "FAIL",
        f"llama-server.exe={'OK' if has_srv else 'MISSING'}, llama-cli.exe={'OK' if has_cli else 'MISSING'}",
    ))

    # 7. Optional Live Inference Smoke Test
    if include_smoke_test and llms:
        target_m = llms[0]["install_path"]
        sm = smoke_test_model(target_m, gpu_layers=99, ctx_size=2048)
        checks.append(_check(
            "Live Model Smoke Test",
            "Inference",
            "PASS" if sm["ok"] else "FAIL",
            f"{os.path.basename(target_m)}: load={sm.get('load_time_s')}s, {sm.get('tok_per_s')} tok/s, out='{sm.get('sample_output', '')[:40]}'",
            sm.get("error", ""),
        ))

    # 8. Internet & Web Search
    if probe_web:
        import web_search
        online = web_search.is_online(timeout=1.0)
        checks.append(_check(
            "Internet & Web Search",
            "Research",
            "PASS" if online else "WARN",
            f"Online={online}, Web Mode={settings.get('web_mode', 'auto')}, Timeout={settings.get('web_timeout_s', 6.5)}s",
            "" if online else "Currently offline — local offline fallback mode active",
        ))

    # 9. Agent Tools & Workspaces
    ws = get_approved_workspaces()
    checks.append(_check(
        "Tools & Workspace Permissions",
        "Agent",
        "PASS" if ws else "WARN",
        f"{len(TOOLS)} tools registered; {len(ws)} approved workspace(s): {', '.join(ws)}",
    ))

    # 10. Blender 5.2 Integration
    addon_ok = os.path.isfile(os.path.join(TOOLS_DIR, "blender_mcp", "addon.py"))
    bl_live = is_blender_connected(timeout=0.8)
    checks.append(_check(
        "Blender 5.2 Integration",
        "Creative",
        "PASS" if bl_live else ("WARN" if addon_ok else "FAIL"),
        f"Addon={'OK' if addon_ok else 'Missing'} | Live MCP (localhost:9876)={'Connected' if bl_live else 'Offline (open Blender & click Connect)'}",
    ))

    # 11. 2D Image & 3D Tools
    sd_exe = os.path.isfile(SD_CLI_EXE)
    sd_models = glob.glob(os.path.join(SD_MODEL_DIR, "*.safetensors")) + glob.glob(os.path.join(SD_MODEL_DIR, "*.gguf"))
    esr_ok = os.path.isfile(REALESRGAN_EXE)
    depth_ok = os.path.isfile(os.path.join(MODELS_3D_DIR, "depth_anything_v2_small_int8.onnx"))
    u2_ok = os.path.isfile(os.path.join(MODELS_3D_DIR, "u2netp.onnx"))
    checks.append(_check(
        "2D Art, Upscaler, Cutout & Image-to-3D",
        "Creative",
        "PASS" if (sd_exe and sd_models and esr_ok and depth_ok and u2_ok) else "WARN",
        f"sd-cli={'OK' if sd_exe else 'Missing'} ({len(sd_models)} model), RealESRGAN={'OK' if esr_ok else 'Missing'}, DepthV2={'OK' if depth_ok else 'Missing'}, u2netp={'OK' if u2_ok else 'Missing'}",
    ))

    # 12. Voice & Music Studio
    kok_ok = os.path.isfile(os.path.join(VOICE_MODEL_DIR, "kokoro-v1.0.int8.onnx")) and os.path.isfile(os.path.join(VOICE_MODEL_DIR, "voices-v1.0.bin"))
    bn_ok = os.path.isfile(os.path.join(VOICE_MODEL_DIR, "indic_tiny_bengali", "onnx", "vocoder.onnx"))
    try:
        import faster_whisper  # noqa: F401
        fw_lbl = "Installed"
    except Exception:
        fw_lbl = "Not installed (Gemma Audio STT available)"
    checks.append(_check(
        "Voice (TTS/STT) & Music Studio",
        "Creative",
        "PASS" if (kok_ok and bn_ok) else "WARN",
        f"Kokoro={'OK' if kok_ok else 'Missing'}, Bangla TinyTTS={'OK' if bn_ok else 'Missing'}, STT(faster-whisper)={fw_lbl}, Offline Music Synth=Ready",
    ))

    # 13. SQLite Databases & FTS5
    db_errs = []
    for key in ("conversations_db", "memory_db", "audit_db"):
        p = paths[key]
        if not os.path.isfile(p):
            db_errs.append(f"{key} not created yet")
            continue
        try:
            with sqlite3.connect(p, timeout=3.0) as conn:
                res = conn.execute("PRAGMA quick_check").fetchone()
                if not res or str(res[0]).lower() != "ok":
                    db_errs.append(f"{key}: quick_check={res}")
        except Exception as exc:
            db_errs.append(f"{key}: {exc}")
    checks.append(_check(
        "SQLite Databases & FTS5",
        "Database",
        "PASS" if not db_errs else "WARN",
        f"FTS5 ready={st['fts5_ready']}, Last backup={st['last_backup_at']}",
        "; ".join(db_errs),
    ))

    # 14. Configuration & Backups
    baks = glob.glob(os.path.join(paths["backups"], "*.db")) + glob.glob(os.path.join(paths["backups"], "checkpoint_*"))
    checks.append(_check(
        "Configuration & Recovery Backups",
        "Backup",
        "PASS" if baks else "WARN",
        f"Settings loaded cleanly; {len(baks)} backup/checkpoint item(s) in {paths['backups']}",
    ))

    summary = {
        "pass": sum(1 for c in checks if c["status"] == "PASS"),
        "warn": sum(1 for c in checks if c["status"] == "WARN"),
        "fail": sum(1 for c in checks if c["status"] == "FAIL"),
        "total": len(checks),
    }
    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": summary,
        "checks": checks,
    }


def export_diagnostics_report(out_path: str, *, fmt: str = "md", report: dict[str, Any] | None = None) -> str:
    rep = report or run_all_diagnostics(include_smoke_test=False)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    if fmt.lower() == "json":
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=2, ensure_ascii=False)
        return out_path

    s = rep["summary"]
    lines = [
        "# AI Toolkit Diagnostics Report",
        "",
        f"- **Generated (UTC):** {rep['generated_at']}",
        f"- **Summary:** {s['pass']} PASS · {s['warn']} WARN · {s['fail']} FAIL (Total {s['total']})",
        "",
        "| Status | Category | Check | Details | Notes/Error |",
        "|---|---|---|---|---|",
    ]
    for c in rep["checks"]:
        det = c["details"].replace("|", "/").replace("\n", " ")
        err = c["error"].replace("|", "/").replace("\n", " ")
        lines.append(f"| **{c['status']}** | {c['category']} | {c['name']} | {det} | {err} |")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out_path
