"""Dynamic AI_Toolkit_Memory directory resolution, SSD-safe SQLite pragmas, full storage accounting & backups."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import glob
import json
import os
import shutil
import sqlite3
import tempfile
from typing import Iterator

DEFAULT_MODEL_DIR = r"C:\AI_Toolkit\models\ollama"
MODELS_ROOT_DIR = r"C:\AI_Toolkit\models"
LEGACY_CONFIG_DIR = r"C:\AI_Toolkit\config"
DEFAULT_MAX_STORAGE_BYTES = 20 * 1024 * 1024 * 1024  # 20 GiB AI model storage allowance


def detect_selected_model(preferred_path: str = "") -> str:
    """Return path to the active local primary GGUF model without modifying model weights."""
    if preferred_path and os.path.exists(preferred_path):
        return preferred_path
    models = [
        m for m in glob.glob(os.path.join(DEFAULT_MODEL_DIR, "*.gguf"))
        if "mmproj" not in os.path.basename(m).lower()
    ]
    if models:
        heretics = [m for m in models if "heretic" in os.path.basename(m).lower() or "gemma" in os.path.basename(m).lower()]
        pool = heretics if heretics else models
        pool.sort(key=os.path.getsize, reverse=True)
        return pool[0]
    return os.path.join(DEFAULT_MODEL_DIR, "gemma-4-E4B-it-heretic.Q4_K_M.gguf")


def get_memory_paths(model_path: str = "") -> dict[str, str]:
    """Resolve AI_Toolkit_Memory inside the established model-adjacent directory (never touching model weights)."""
    resolved_model = detect_selected_model(model_path)
    parent_dir = os.path.dirname(os.path.abspath(resolved_model))
    root = os.path.join(parent_dir, "AI_Toolkit_Memory")
    return {
        "model_path": resolved_model,
        "model_parent": parent_dir,
        "root": root,
        "database": os.path.join(root, "database"),
        "conversations_db": os.path.join(root, "database", "conversations.db"),
        "memory_db": os.path.join(root, "database", "memory.db"),
        "audit_db": os.path.join(root, "database", "audit.db"),
        "summaries": os.path.join(root, "summaries"),
        "indexes": os.path.join(root, "indexes"),
        "attachments_metadata": os.path.join(root, "attachments_metadata"),
        "backups": os.path.join(root, "backups"),
        "config": os.path.join(root, "config"),
        "cache": os.path.join(root, "cache"),
        "settings_file": os.path.join(root, "config", "settings.json"),
        "hardware_file": os.path.join(root, "config", "hardware_profile.json"),
        "registry_file": os.path.join(root, "config", "model_registry.json"),
        "discovery_cache_file": os.path.join(root, "config", "discovery_cache.json"),
        "staging_dir": os.path.join(MODELS_ROOT_DIR, "staging"),
    }


def ensure_storage_layout(model_path: str = "") -> dict[str, str]:
    """Create AI_Toolkit_Memory structure on demand and safely preserve/migrate legacy memory.db."""
    paths = get_memory_paths(model_path)
    for key in ("root", "database", "summaries", "indexes", "attachments_metadata", "backups", "config", "cache"):
        os.makedirs(paths[key], exist_ok=True)

    legacy_mem = os.path.join(LEGACY_CONFIG_DIR, "memory.db")
    target_mem = paths["memory_db"]
    if os.path.exists(legacy_mem) and not os.path.exists(target_mem):
        pre_bak = os.path.join(paths["backups"], "pre_migration_legacy_memory.db")
        if not os.path.exists(pre_bak):
            shutil.copy2(legacy_mem, pre_bak)
        shutil.copy2(legacy_mem, target_mem)
    return paths


@contextmanager
def open_db(db_path: str) -> Iterator[sqlite3.Connection]:
    """Open SQLite connection with SSD-endurance WAL pragmas and deterministic close."""
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA wal_autocheckpoint=1000")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
    finally:
        conn.close()


def _dir_bytes(folder: str, exclude_names: tuple[str, ...] = ()) -> int:
    total = 0
    if not os.path.isdir(folder):
        return 0
    for root_dir, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in exclude_names]
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root_dir, fn))
            except OSError:
                pass
    return total


DEFAULT_SETTINGS: dict = {
    "theme": "dark",
    "default_model": "",
    "memory_enabled": True,
    "memory_root_override": "",
    "max_storage_gb": 20.0,
    "retention_days": 30,
    "trash_grace_days": 7,
    "exclude_pinned": True,
    "exclude_projects": True,
    "warn_expiration_days": 5,
    "auto_backup_hours": 24,
    "last_backup_at": "",
    "permission_mode": "DEFAULT",
    "permission_scope": "this_command",
    "weather_location": "",
    # Inference / Context / Hardware Resource Controls
    "ctx_preset": "Balanced",
    "ctx_size": 4096,
    "max_output_tokens": 1536,
    "temperature": 0.7,
    "top_p": 0.9,
    "top_k": 40,
    "repeat_penalty": 1.15,
    "seed": -1,
    "gpu_layers": 99,
    "cpu_threads": 6,
    "kv_quant": "q8_0",
    "flash_attn": "on",
    "resource_profile": "Balanced",
    # Model Routing & Behavior
    "model_routing_mode": "manual",   # 'manual' | 'auto'
    "behavior_preset": "Standard Assistant",
    "temporary_chat_default": False,
    "keep_vision_loaded": False,
    # Web Research & Privacy
    "web_mode": "auto",               # 'auto' | 'off' | 'always'
    "web_timeout_s": 6.5,
    "web_page_timeout_s": 3.5,
    "web_max_sources": 5,
    "web_max_download_kb": 350,
    "web_ask_before_request": False,
    "web_allowed_domains": [],
    "web_restricted_domains": [],
    "image_search_enabled": True,
    "image_search_count": 1,
    # Agent Mode & Workspaces
    "agent_mode_enabled": False,
    "agent_permission_level": "ask_dangerous",   # 'read_only' | 'ask_all' | 'ask_dangerous' | 'workspace_auto'
    "agent_max_iterations": 6,
    "agent_max_tool_calls": 10,
    "agent_max_time_s": 90,
    "research_depth": "standard",     # 'quick' | 'standard' | 'deep'
    "approved_workspaces": [r"C:\AI_Toolkit", r"C:\Users\User X\Desktop\Local AI", r"C:\Users\User X\Downloads"],
    "blender_max_retries": 2,
}


def load_settings(model_path: str = "") -> dict:
    paths = ensure_storage_layout(model_path)
    cfg = dict(DEFAULT_SETTINGS)
    sfile = paths["settings_file"]
    if os.path.exists(sfile):
        try:
            with open(sfile, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_settings(settings: dict, model_path: str = "") -> dict:
    paths = ensure_storage_layout(model_path)
    merged = dict(DEFAULT_SETTINGS)
    merged.update(settings or {})
    sfile = paths["settings_file"]
    tmp = sfile + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2)
    os.replace(tmp, sfile)
    return merged


def get_storage_stats(model_path: str = "") -> dict:
    """Inspect real byte usage across model files on disk vs 20 GB AI model allowance + SSD space."""
    paths = ensure_storage_layout(model_path)
    settings = load_settings(model_path)
    raw_limit = settings.get("max_storage_gb")
    limit_gb = 20.0 if raw_limit is None else max(0.0, float(raw_limit))
    unlimited = limit_gb <= 0.0
    max_bytes = 0 if unlimited else int(limit_gb * 1024 * 1024 * 1024)

    # Actual model files on disk (excluding AI_Toolkit_Memory & voice/hf_cache)
    llm_models_bytes = _dir_bytes(os.path.join(MODELS_ROOT_DIR, "ollama"), exclude_names=("AI_Toolkit_Memory",))
    sd_models_bytes = _dir_bytes(os.path.join(MODELS_ROOT_DIR, "sd"))
    threed_models_bytes = _dir_bytes(os.path.join(MODELS_ROOT_DIR, "3d"))
    voice_hf_cache = os.path.join(MODELS_ROOT_DIR, "voice", "hf_cache")
    voice_models_bytes = _dir_bytes(os.path.join(MODELS_ROOT_DIR, "voice"), exclude_names=("hf_cache", ".cache"))
    staging_bytes = _dir_bytes(paths["staging_dir"])

    web_img_cache = os.path.join(tempfile.gettempdir(), "ai_toolkit_web_images")
    cache_bytes = _dir_bytes(voice_hf_cache) + _dir_bytes(paths["cache"]) + _dir_bytes(web_img_cache)

    db_bytes = _dir_bytes(paths["database"])
    summary_bytes = _dir_bytes(paths["summaries"])
    index_bytes = _dir_bytes(paths["indexes"])
    backup_bytes = _dir_bytes(paths["backups"])
    memory_total_bytes = _dir_bytes(paths["root"])

    total_ai_models_bytes = llm_models_bytes + sd_models_bytes + threed_models_bytes + voice_models_bytes
    total_managed_bytes = total_ai_models_bytes + cache_bytes + staging_bytes + memory_total_bytes

    disk_total = 0
    disk_free = 0
    try:
        du = shutil.disk_usage(r"C:\AI_Toolkit")
        disk_total, disk_free = du.total, du.free
    except OSError:
        pass

    if unlimited:
        remaining_bytes = max(0, disk_free - 5 * (1024 ** 3))
        pct = 0.0
    else:
        remaining_bytes = max(0, max_bytes - total_ai_models_bytes)
        pct = (total_ai_models_bytes / max_bytes * 100.0) if max_bytes > 0 else 0.0

    fts_ok = False
    if os.path.exists(paths["conversations_db"]):
        try:
            with open_db(paths["conversations_db"]) as conn:
                row = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='messages_fts'"
                ).fetchone()
                fts_ok = row is not None
        except Exception:
            fts_ok = False

    warning = ""
    if not unlimited:
        if pct >= 100.0:
            warning = (
                f"AI model storage allowance ({limit_gb:.1f} GB) reached or exceeded "
                f"({total_ai_models_bytes / (1024**3):.2f} GB models on disk)."
            )
        elif pct >= 90.0:
            warning = (
                f"Approaching {limit_gb:.1f} GB AI model storage allowance "
                f"({pct:.1f}% used, {remaining_bytes / (1024**3):.2f} GB remaining)."
            )
    if disk_free and disk_free < 10 * (1024 ** 3):
        warning = (warning + " | " if warning else "") + f"Low C:\\ free disk space ({disk_free / (1024**3):.1f} GB left)."

    return {
        "root": paths["root"],
        "model_path": paths["model_path"],
        "llm_models_bytes": llm_models_bytes,
        "sd_models_bytes": sd_models_bytes,
        "threed_models_bytes": threed_models_bytes,
        "voice_models_bytes": voice_models_bytes,
        "cache_bytes": cache_bytes,
        "staging_bytes": staging_bytes,
        "database_bytes": db_bytes,
        "summary_bytes": summary_bytes,
        "index_bytes": index_bytes,
        "backup_bytes": backup_bytes,
        "memory_total_bytes": memory_total_bytes,
        "total_ai_models_bytes": total_ai_models_bytes,
        "total_bytes": total_managed_bytes,
        "max_bytes": max_bytes,
        "max_storage_gb": limit_gb,
        "unlimited": unlimited,
        "remaining_bytes": remaining_bytes,
        "percent_used": round(pct, 2),
        "disk_total_bytes": disk_total,
        "disk_free_bytes": disk_free,
        "fts5_ready": fts_ok,
        "last_backup_at": settings.get("last_backup_at") or "Never",
        "warning": warning,
    }


def check_storage_budget(
    extra_bytes: int = 0,
    model_path: str = "",
    *,
    is_model_download: bool = False,
    ignore_budget: bool = False,
) -> tuple[bool, str]:
    """Verify whether adding extra_bytes keeps a 5 GB OS SSD margin & fits AI model storage allowance."""
    stats = get_storage_stats(model_path)
    if stats["disk_free_bytes"] and (extra_bytes + 5 * 1024**3) > stats["disk_free_bytes"]:
        return False, (
            f"Insufficient free space on C:\\ ({stats['disk_free_bytes'] / (1024**3):.1f} GB free) "
            f"to safely add {extra_bytes / (1024**3):.2f} GB while keeping 5 GB OS margin."
        )
    if stats["unlimited"] or ignore_budget or stats["max_bytes"] <= 0:
        return True, stats["warning"]
    if is_model_download:
        if stats["total_ai_models_bytes"] + max(0, extra_bytes) > stats["max_bytes"]:
            used_gb = stats["total_ai_models_bytes"] / (1024 ** 3)
            rem_gb = stats["remaining_bytes"] / (1024 ** 3)
            add_gb = max(0, extra_bytes) / (1024 ** 3)
            return False, (
                f"AI model storage allowance ({stats['max_storage_gb']:.1f} GB) would be exceeded: "
                f"currently {used_gb:.2f} GB used ({rem_gb:.2f} GB remaining) + {add_gb:.2f} GB download."
            )
        return True, stats["warning"]
    if stats["memory_total_bytes"] + max(0, extra_bytes) > 2 * (1024 ** 3):
        return False, "SQLite conversation/memory database directory exceeded 2.0 GB safety cap."
    return True, stats["warning"]


def create_backup(model_path: str = "", force: bool = False) -> tuple[bool, str]:
    """Safely back up SQLite DBs via sqlite3.backup(), verify quick_check, prune >5 old sets."""
    paths = ensure_storage_layout(model_path)
    settings = load_settings(model_path)
    now = datetime.now(timezone.utc)
    if not force and settings.get("last_backup_at"):
        try:
            prev = datetime.fromisoformat(str(settings["last_backup_at"]).replace("Z", "+00:00"))
            hours = (now - prev).total_seconds() / 3600.0
            if hours < float(settings.get("auto_backup_hours") or 24):
                return False, "Skipped: recent backup already exists."
        except Exception:
            pass

    stamp = now.strftime("%Y%m%d_%H%M%S")
    backed = 0
    for key in ("conversations_db", "memory_db", "audit_db"):
        src_path = paths[key]
        if not os.path.exists(src_path):
            continue
        dst_path = os.path.join(paths["backups"], f"{key}_{stamp}.db")
        tmp_path = dst_path + ".tmp"
        with closing(sqlite3.connect(src_path, timeout=5.0)) as src_conn:
            with closing(sqlite3.connect(tmp_path, timeout=5.0)) as dst_conn:
                src_conn.backup(dst_conn)
        with closing(sqlite3.connect(tmp_path, timeout=5.0)) as chk:
            res = chk.execute("PRAGMA quick_check").fetchone()
            if not res or str(res[0]).lower() != "ok":
                os.remove(tmp_path)
                return False, f"Backup integrity check failed for {key}."
        os.replace(tmp_path, dst_path)
        backed += 1

        old_files = sorted(glob.glob(os.path.join(paths["backups"], f"{key}_*.db")), reverse=True)
        for old in old_files[5:]:
            try:
                os.remove(old)
            except OSError:
                pass

    if backed:
        settings["last_backup_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        save_settings(settings, model_path)
        return True, f"Backed up {backed} database(s) cleanly at {stamp}."
    return False, "No databases to back up yet."


def create_full_checkpoint(label: str = "manual", model_path: str = "") -> tuple[bool, str]:
    """Create a full recovery checkpoint of DBs + configs without touching model weights."""
    paths = ensure_storage_layout(model_path)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_lbl = "".join(c for c in label if c.isalnum() or c in ("_", "-"))[:24] or "ckpt"
    ckpt_dir = os.path.join(paths["backups"], f"checkpoint_{safe_lbl}_{stamp}")
    os.makedirs(ckpt_dir, exist_ok=True)
    for key in ("conversations_db", "memory_db", "audit_db"):
        src = paths[key]
        if os.path.exists(src):
            dst = os.path.join(ckpt_dir, os.path.basename(src))
            with closing(sqlite3.connect(src, timeout=5.0)) as s:
                with closing(sqlite3.connect(dst, timeout=5.0)) as d:
                    s.backup(d)
    cfg_dst = os.path.join(ckpt_dir, "config")
    shutil.copytree(paths["config"], cfg_dst, dirs_exist_ok=True)
    return True, ckpt_dir


def restore_backup(backup_file: str, target_key: str = "conversations_db", model_path: str = "") -> tuple[bool, str]:
    """Verify backup integrity and safely restore over active DB."""
    if not os.path.exists(backup_file):
        return False, "Backup file does not exist."
    with closing(sqlite3.connect(backup_file, timeout=5.0)) as chk:
        res = chk.execute("PRAGMA quick_check").fetchone()
        if not res or str(res[0]).lower() != "ok":
            return False, "Selected backup failed integrity check; restore aborted."
    paths = ensure_storage_layout(model_path)
    dst = paths[target_key]
    tmp_restore = dst + ".restore.tmp"
    shutil.copy2(backup_file, tmp_restore)
    os.replace(tmp_restore, dst)
    for ext in ("-wal", "-shm"):
        if os.path.exists(dst + ext):
            try:
                os.remove(dst + ext)
            except OSError:
                pass
    return True, f"Restored {target_key} from {os.path.basename(backup_file)}."
