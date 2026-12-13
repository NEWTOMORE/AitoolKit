"""Staged, verified, reversible GGUF model installer, resume inspector & validator."""

from __future__ import annotations

import glob
import hashlib
import json
import os
import shutil
import threading
import time
from typing import Any, Callable

from core.inference_engine import get_engine, smoke_test_model
from fast_download import DownloadCancelled, download_file
from storage.storage_manager import DEFAULT_MODEL_DIR, check_storage_budget, ensure_storage_layout
from .registry import assign_role, record_benchmark, rollback_role, save_registry, sync_installed_models


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(4 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_gguf_integrity(file_path: str, expected_sha256: str = "", expected_bytes: int = 0) -> tuple[bool, str, str]:
    """Verify GGUF magic bytes ('GGUF'), file size, and optional SHA-256 checksum."""
    if not os.path.isfile(file_path):
        return False, "", "Staged file does not exist."
    actual_size = os.path.getsize(file_path)
    if expected_bytes > 0 and actual_size != expected_bytes:
        return False, "", f"Size mismatch: expected {expected_bytes} bytes, got {actual_size}."
    with open(file_path, "rb") as f:
        magic = f.read(4)
    if magic != b"GGUF":
        return False, "", f"Invalid GGUF header ({magic!r}) — file may be corrupt or HTML error page."
    sha = compute_sha256(file_path)
    if expected_sha256 and sha.lower() != expected_sha256.strip().lower():
        return False, sha, f"SHA-256 mismatch: expected {expected_sha256[:12]}..., got {sha[:12]}..."
    return True, sha, "GGUF header & integrity verified."


def get_model_download_state(filename: str, expected_bytes: int = 0) -> dict[str, Any]:
    """Inspect real on-disk download & install state for a model filename."""
    fn = os.path.basename(str(filename or ""))
    if not fn:
        return {
            "status": "Not downloaded",
            "already_bytes": 0,
            "remaining_bytes": max(0, int(expected_bytes or 0)),
            "installed": False,
            "can_resume": False,
        }

    final_path = os.path.join(DEFAULT_MODEL_DIR, fn)
    if os.path.isfile(final_path):
        sz = os.path.getsize(final_path)
        return {
            "status": "Ready to use",
            "already_bytes": sz,
            "remaining_bytes": 0,
            "installed": True,
            "can_resume": False,
        }

    paths = ensure_storage_layout()
    staged_path = os.path.join(paths["staging_dir"], fn)
    if os.path.isfile(staged_path):
        sz = os.path.getsize(staged_path)
        if expected_bytes <= 0 or sz == expected_bytes:
            return {
                "status": "Downloaded",
                "already_bytes": sz,
                "remaining_bytes": 0,
                "installed": False,
                "can_resume": True,
            }

    part_path = staged_path + ".part"
    map_path = staged_path + ".chunks.json"
    if os.path.isfile(part_path) and os.path.isfile(map_path):
        try:
            with open(map_path, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
            total = int(meta.get("total_size") or expected_bytes or 0)
            cs = int(meta.get("chunk_size") or 0)
            done = set(int(i) for i in (meta.get("done") or []))
            already = 0
            if total > 0 and cs > 0 and done:
                for idx in done:
                    start = idx * cs
                    if start < total:
                        end = min(start + cs - 1, total - 1)
                        already += (end - start + 1)
            already = min(total, already) if total > 0 else already
            if already > 0:
                return {
                    "status": "Paused",
                    "already_bytes": already,
                    "remaining_bytes": max(0, total - already) if total > 0 else 0,
                    "installed": False,
                    "can_resume": True,
                }
        except Exception:
            pass

    return {
        "status": "Not downloaded",
        "already_bytes": 0,
        "remaining_bytes": max(0, int(expected_bytes or 0)),
        "installed": False,
        "can_resume": False,
    }


def cleanup_staging_incomplete() -> list[str]:
    """Safely clean incomplete .part/.chunks.json files in staging or model dirs (never deletes completed models)."""
    paths = ensure_storage_layout()
    removed: list[str] = []
    for folder in (paths["staging_dir"], DEFAULT_MODEL_DIR):
        if not os.path.isdir(folder):
            continue
        for pat in ("*.part", "*.chunks.json", "*.tmp"):
            for fp in glob.glob(os.path.join(folder, pat)):
                try:
                    os.remove(fp)
                    removed.append(fp)
                except OSError:
                    pass
    return removed


def install_candidate_staged(
    candidate: dict[str, Any],
    *,
    role: str = "",
    run_smoke: bool = True,
    download_mmproj: bool = False,
    progress_cb: Callable[[str], None] | None = None,
    download_progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
    ignore_budget: bool = False,
) -> dict[str, Any]:
    """Download to staging/, verify GGUF & SHA-256, validate loadability BEFORE promotion, then register."""
    def _log(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    url = str(candidate.get("download_url") or "")
    filename = os.path.basename(str(candidate.get("filename") or ""))
    expected_bytes = int(candidate.get("size_bytes") or 0)
    expected_sha = str(candidate.get("sha256") or "")
    if not url or not filename.lower().endswith(".gguf"):
        return {"ok": False, "error": "Invalid GGUF candidate metadata."}

    os.makedirs(DEFAULT_MODEL_DIR, exist_ok=True)
    final_path = os.path.join(DEFAULT_MODEL_DIR, filename)
    if os.path.exists(final_path):
        return {"ok": False, "error": f"Target model file already exists (never overwritten): {final_path}"}

    has_mm = bool(download_mmproj and candidate.get("mmproj_url") and candidate.get("mmproj_filename"))
    mm_est_bytes = int(
        candidate.get("mmproj_size_bytes")
        or round(float(candidate.get("mmproj_size_gb") or 0) * (1024 ** 3))
    ) if has_mm else 0

    dl_state = get_model_download_state(filename, expected_bytes)
    already_saved = dl_state.get("already_bytes", 0)
    need_additional_bytes = max(0, expected_bytes - already_saved) + mm_est_bytes

    ok_budget, budget_msg = check_storage_budget(need_additional_bytes, is_model_download=True, ignore_budget=ignore_budget)
    if not ok_budget:
        return {"ok": False, "error": budget_msg}

    paths = ensure_storage_layout()
    staging_dir = paths["staging_dir"]
    os.makedirs(staging_dir, exist_ok=True)
    staged_path = os.path.join(staging_dir, filename)

    agg_total_est = (expected_bytes + mm_est_bytes) if (expected_bytes > 0 and (not has_mm or mm_est_bytes > 0)) else expected_bytes
    t_start = time.time()

    def _emit_status(status: str, fname: str, *, pct: float | None = 0.0, done_bytes: int = 0, total_bytes: int = 0, error: str = "") -> None:
        if download_progress_cb is None:
            return
        rem = max(0, total_bytes - done_bytes) if total_bytes > 0 else (-1 if pct is None else 0)
        try:
            download_progress_cb({
                "status": status,
                "filename": fname,
                "pct": pct,
                "done_bytes": done_bytes,
                "total_bytes": total_bytes,
                "done_mb": round(done_bytes / 1048576.0, 2),
                "total_mb": round(total_bytes / 1048576.0, 2),
                "remaining_bytes": rem,
                "remaining_mb": round(rem / 1048576.0, 2) if rem >= 0 else -1.0,
                "speed_mbs": 0.0,
                "eta_s": -1.0,
                "error": error,
            })
        except Exception:
            pass

    def _make_agg_cb(offset_bytes: int, more_files_following: bool) -> Callable[[dict[str, Any]], None]:
        def _wrapped(ev: dict[str, Any]) -> None:
            if download_progress_cb is None:
                return
            st = ev.get("status", "downloading")
            if st == "complete" and more_files_following:
                st = "checking"
            cur_done = int(ev.get("done_bytes") or 0)
            cur_tot = int(ev.get("total_bytes") or 0)
            tot_bytes = max(agg_total_est, offset_bytes + cur_tot) if cur_tot > 0 else (agg_total_est if offset_bytes > 0 else 0)
            done_bytes = offset_bytes + cur_done
            if tot_bytes > 0 and ev.get("pct") is not None:
                done_bytes = min(tot_bytes, done_bytes)
                rem_bytes = max(0, tot_bytes - done_bytes)
                pct = round(min(100.0, (done_bytes / tot_bytes) * 100.0), 2)
                elapsed = max(0.05, time.time() - t_start)
                spd_bps = done_bytes / elapsed if offset_bytes > 0 else (float(ev.get("speed_mbs") or 0.0) * 1048576.0)
                eta = (rem_bytes / spd_bps) if spd_bps > 1024 else -1.0
                spd_mbs = round(spd_bps / 1048576.0, 2)
            else:
                rem_bytes = -1
                pct = None if ev.get("pct") is None else ev.get("pct")
                eta = -1.0
                spd_mbs = float(ev.get("speed_mbs") or 0.0)

            try:
                download_progress_cb({
                    "status": st,
                    "filename": filename,
                    "pct": pct,
                    "done_bytes": done_bytes,
                    "total_bytes": tot_bytes,
                    "done_mb": round(done_bytes / 1048576.0, 2),
                    "total_mb": round(tot_bytes / 1048576.0, 2),
                    "remaining_bytes": rem_bytes,
                    "remaining_mb": round(rem_bytes / 1048576.0, 2) if rem_bytes >= 0 else -1.0,
                    "speed_mbs": spd_mbs,
                    "eta_s": round(eta, 1) if eta >= 0 else -1.0,
                })
            except Exception:
                pass
        return _wrapped

    try:
        _emit_status("checking", filename, pct=0.0, done_bytes=already_saved, total_bytes=agg_total_est)
        _log(f"Downloading {filename} ({candidate.get('size_gb', '?')} GB) to staging...")
        download_file(
            url,
            staged_path,
            workers=12,
            chunk_mb=2.0,
            progress_cb=_make_agg_cb(0, has_mm),
            cancel_event=cancel_event,
        )

        main_size = os.path.getsize(staged_path) if os.path.isfile(staged_path) else expected_bytes
        staged_mm = ""
        final_mm = ""
        if has_mm:
            mm_fn = os.path.basename(candidate["mmproj_filename"])
            staged_mm = os.path.join(staging_dir, mm_fn)
            final_mm = os.path.join(DEFAULT_MODEL_DIR, mm_fn)
            if not os.path.exists(final_mm):
                _log(f"Downloading vision projector {mm_fn}...")
                download_file(
                    candidate["mmproj_url"],
                    staged_mm,
                    workers=8,
                    chunk_mb=1.0,
                    progress_cb=_make_agg_cb(main_size, False),
                    cancel_event=cancel_event,
                )

        total_downloaded = main_size + (os.path.getsize(staged_mm) if staged_mm and os.path.isfile(staged_mm) else 0)
        _log("Checking GGUF magic header & SHA-256 checksum...")
        _emit_status("validating", filename, pct=100.0, done_bytes=total_downloaded, total_bytes=total_downloaded)

        ok_int, actual_sha, int_msg = verify_gguf_integrity(staged_path, expected_sha256=expected_sha, expected_bytes=expected_bytes)
        if not ok_int:
            _emit_status("failed", filename, pct=0.0, error=int_msg)
            return {"ok": False, "stage": "integrity", "error": int_msg, "staged_path": staged_path}

        if staged_mm and os.path.isfile(staged_mm):
            ok_mm, _msha, mm_msg = verify_gguf_integrity(staged_mm)
            if not ok_mm:
                err_mm = f"mmproj failed verification: {mm_msg}"
                _emit_status("failed", filename, pct=0.0, error=err_mm)
                return {"ok": False, "stage": "integrity", "error": err_mm}

        smoke_res = {"ok": True, "tok_per_s": 0.0, "prompt_tok_per_s": 0.0, "load_time_s": 0.0}
        if run_smoke:
            _log("Validating model loadability in llama-server (unloading active model first)...")
            _emit_status("validating", filename, pct=100.0, done_bytes=total_downloaded, total_bytes=total_downloaded)
            get_engine().unload()
            ngl = 0 if role == "cpu" or candidate.get("category") == "cpu" else 99
            smoke_res = smoke_test_model(staged_path, gpu_layers=ngl, ctx_size=2048, mmproj_path=staged_mm)
            if not smoke_res.get("ok"):
                err_val = f"Model downloaded & verified, but failed to load in llama.cpp: {smoke_res.get('error')}"
                _emit_status("failed", filename, pct=100.0, done_bytes=total_downloaded, total_bytes=total_downloaded, error=err_val)
                return {"ok": False, "stage": "validation", "error": err_val, "staged_path": staged_path}

        _log("Promoting validated model to C:\\AI_Toolkit\\models\\ollama...")
        shutil.move(staged_path, final_path)
        if staged_mm and os.path.exists(staged_mm) and final_mm and not os.path.exists(final_mm):
            shutil.move(staged_mm, final_mm)

        reg = sync_installed_models()
        new_id = ""
        for m in reg["models"]:
            if os.path.abspath(m.get("install_path") or "").lower() == os.path.abspath(final_path).lower():
                m["repo_id"] = candidate.get("repo_id", "")
                m["source"] = f"Hugging Face ({candidate.get('repo_id', '')})"
                m["license"] = candidate.get("license", m.get("license", ""))
                m["sha256"] = actual_sha
                m["mmproj_path"] = final_mm or m.get("mmproj_path", "")
                new_id = m["id"]
                break
        save_registry(reg)
        if new_id and run_smoke:
            record_benchmark(
                new_id,
                smoke_res.get("tok_per_s", 0.0),
                smoke_res.get("prompt_tok_per_s", 0.0),
                smoke_res.get("load_time_s", 0.0),
            )
        if role and new_id:
            assign_role(role, new_id)

        _emit_status("ready", filename, pct=100.0, done_bytes=total_downloaded, total_bytes=total_downloaded)
        _log(f"Ready to use: {filename} ({smoke_res.get('tok_per_s', 0)} tok/s).")
        return {
            "ok": True,
            "model_id": new_id,
            "filename": filename,
            "install_path": final_path,
            "sha256": actual_sha,
            "smoke": smoke_res,
        }
    except DownloadCancelled:
        _log("Download paused (progress saved — click Resume to continue).")
        return {
            "ok": False,
            "paused": True,
            "cancelled": True,
            "error": "Download paused (progress saved — click Resume to continue).",
        }
    except Exception as exc:
        _emit_status("failed", filename, pct=0.0, error=str(exc))
        return {"ok": False, "stage": "download", "error": str(exc)}


def activate_model_for_role(model_id: str, role: str) -> tuple[bool, str]:
    return assign_role(role, model_id)


def rollback_model_role(role: str) -> tuple[bool, str]:
    return rollback_role(role)
