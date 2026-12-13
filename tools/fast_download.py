"""Multi-connection HTTP Range downloader with live progress, unknown-size fallback & safe resume."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import threading
import time
from typing import Any, Callable
import urllib.request


class DownloadCancelled(RuntimeError):
    """Raised when an active download is paused/cancelled via cancel_event."""


def _probe_url(url: str, cancel_event: threading.Event | None = None) -> tuple[str, int]:
    """Resolve redirects and return (final_url, total_size or 0 if server omits size)."""
    last_err: Exception | None = None
    for attempt in range(6):
        if cancel_event is not None and cancel_event.is_set():
            raise DownloadCancelled("Download paused by user.")
        try:
            req = urllib.request.Request(
                url,
                headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=45) as resp:
                final_url = resp.geturl()
                content_range = resp.headers.get("Content-Range", "")
                if "/" in content_range:
                    total_str = content_range.split("/")[-1].strip()
                    if total_str.isdigit():
                        return final_url, int(total_str)
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    # Server ignored Range=0-0 and returned full length, or returned 1 byte without Content-Range
                    if getattr(resp, "status", 200) == 200 and int(cl) > 1:
                        return final_url, int(cl)
                # Server responded without Content-Range/Content-Length (chunked / unknown size)
                return final_url, 0
        except Exception as exc:
            last_err = exc
            delay = min(6.0, 1.2 * (attempt + 1))
            if cancel_event is not None:
                if cancel_event.wait(delay):
                    raise DownloadCancelled("Download paused by user.")
            else:
                time.sleep(delay)
    raise RuntimeError(f"Could not reach download URL {url}: {last_err}")


def _stream_unknown_size(
    url: str,
    abs_out: str,
    part_path: str,
    fname: str,
    emit: Callable[[dict[str, Any]], None],
    cancel_event: threading.Event | None,
) -> str:
    """Single-stream fallback when server omits total size (emits pct=None, real done_bytes)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    t0 = time.time()
    last_cb = 0.0
    done_bytes = 0
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(part_path, "wb") as fh:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    emit({
                        "status": "paused",
                        "filename": fname,
                        "pct": None,
                        "done_bytes": done_bytes,
                        "total_bytes": 0,
                        "done_mb": round(done_bytes / 1048576.0, 2),
                        "total_mb": 0.0,
                        "remaining_bytes": -1,
                        "remaining_mb": -1.0,
                        "speed_mbs": 0.0,
                        "eta_s": -1.0,
                    })
                    raise DownloadCancelled("Download paused by user.")
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done_bytes += len(chunk)
                now = time.time()
                if now - last_cb >= 0.25:
                    elapsed = max(0.05, now - t0)
                    emit({
                        "status": "downloading",
                        "filename": fname,
                        "pct": None,
                        "done_bytes": done_bytes,
                        "total_bytes": 0,
                        "done_mb": round(done_bytes / 1048576.0, 2),
                        "total_mb": 0.0,
                        "remaining_bytes": -1,
                        "remaining_mb": -1.0,
                        "speed_mbs": round((done_bytes / 1048576.0) / elapsed, 2),
                        "eta_s": -1.0,
                    })
                    last_cb = now
    except DownloadCancelled:
        raise
    os.replace(part_path, abs_out)
    elapsed = max(0.01, time.time() - t0)
    emit({
        "status": "complete",
        "filename": fname,
        "pct": 100.0,
        "done_bytes": done_bytes,
        "total_bytes": done_bytes,
        "done_mb": round(done_bytes / 1048576.0, 2),
        "total_mb": round(done_bytes / 1048576.0, 2),
        "remaining_bytes": 0,
        "remaining_mb": 0.0,
        "speed_mbs": round((done_bytes / 1048576.0) / elapsed, 2),
        "eta_s": 0.0,
    })
    return abs_out


def download_file(
    url: str,
    output_path: str,
    workers: int = 16,
    chunk_mb: float = 1.0,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> str:
    """Download a file using parallel HTTP Range requests with truthful progress, pause & resume."""
    abs_out = os.path.abspath(output_path)
    fname = os.path.basename(abs_out)
    os.makedirs(os.path.dirname(abs_out), exist_ok=True)
    part_path = abs_out + ".part"
    map_path = abs_out + ".chunks.json"

    def _emit(payload: dict[str, Any]) -> None:
        if progress_cb is None:
            return
        try:
            progress_cb(payload)
        except Exception:
            pass

    _emit({
        "status": "checking",
        "filename": fname,
        "pct": 0.0,
        "done_bytes": 0,
        "total_bytes": 0,
        "done_mb": 0.0,
        "total_mb": 0.0,
        "remaining_bytes": 0,
        "remaining_mb": 0.0,
        "speed_mbs": 0.0,
        "eta_s": -1.0,
    })

    try:
        final_url, total_size = _probe_url(url, cancel_event=cancel_event)
    except DownloadCancelled:
        _emit({
            "status": "paused",
            "filename": fname,
            "pct": 0.0,
            "done_bytes": 0,
            "total_bytes": 0,
            "done_mb": 0.0,
            "total_mb": 0.0,
            "remaining_bytes": 0,
            "remaining_mb": 0.0,
            "speed_mbs": 0.0,
            "eta_s": -1.0,
        })
        raise
    except Exception:
        if os.path.exists(part_path) and os.path.exists(map_path):
            with open(map_path, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
            if isinstance(meta.get("total_size"), int) and meta["total_size"] > 0:
                final_url, total_size = url, int(meta["total_size"])
            else:
                raise
        else:
            raise

    if total_size == 0:
        return _stream_unknown_size(final_url, abs_out, part_path, fname, _emit, cancel_event)

    if os.path.exists(abs_out) and os.path.getsize(abs_out) == total_size:
        print(f"Already complete: {abs_out} ({total_size} bytes)")
        _emit({
            "status": "complete",
            "filename": fname,
            "pct": 100.0,
            "done_bytes": total_size,
            "total_bytes": total_size,
            "done_mb": round(total_size / 1048576.0, 2),
            "total_mb": round(total_size / 1048576.0, 2),
            "remaining_bytes": 0,
            "remaining_mb": 0.0,
            "speed_mbs": 0.0,
            "eta_s": 0.0,
        })
        return abs_out

    chunk_size = max(262144, int(chunk_mb * 1024 * 1024))

    ranges: list[tuple[int, int]] = []
    pos = 0
    while pos < total_size:
        end = min(pos + chunk_size - 1, total_size - 1)
        ranges.append((pos, end))
        pos = end + 1

    done_indices: set[int] = set()
    if os.path.exists(part_path) and os.path.getsize(part_path) == total_size and os.path.exists(map_path):
        try:
            with open(map_path, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
            if meta.get("total_size") == total_size and meta.get("chunk_size") == chunk_size:
                done_indices = set(meta.get("done", []))
        except Exception:
            done_indices = set()

    if not done_indices:
        with open(part_path, "wb") as f:
            f.truncate(total_size)

    pending = [(idx, r) for idx, r in enumerate(ranges) if idx not in done_indices]
    already_bytes = sum((ranges[i][1] - ranges[i][0] + 1) for i in done_indices)
    if done_indices:
        print(f"Resuming {fname}: {len(done_indices)}/{len(ranges)} chunks done ({already_bytes / 1048576:.2f} MB)")

    write_lock = threading.Lock()
    chunk_progress: dict[int, int] = {}
    state = {"downloaded": 0, "last_print": 0.0, "last_cb": 0.0}
    t0 = time.time()

    def _build_payload(status: str, now: float) -> dict[str, Any]:
        in_flight = sum(chunk_progress.values())
        total_done = min(total_size, already_bytes + state["downloaded"] + in_flight)
        elapsed = max(0.05, now - t0)
        session_done = state["downloaded"] + in_flight
        speed_bps = session_done / elapsed
        speed_mbs = speed_bps / 1048576.0
        remaining = max(0, total_size - total_done)
        eta_s = (remaining / speed_bps) if speed_bps > 1024 else -1.0
        pct = (total_done / total_size) * 100.0 if total_size > 0 else 0.0
        return {
            "status": status,
            "filename": fname,
            "pct": round(min(100.0, pct), 2),
            "done_bytes": total_done,
            "total_bytes": total_size,
            "done_mb": round(total_done / 1048576.0, 2),
            "total_mb": round(total_size / 1048576.0, 2),
            "remaining_bytes": remaining,
            "remaining_mb": round(remaining / 1048576.0, 2),
            "speed_mbs": round(speed_mbs, 2),
            "eta_s": round(eta_s, 1) if eta_s >= 0 else -1.0,
        }

    def _save_chunk_map() -> None:
        with open(map_path, "w", encoding="utf-8") as mf:
            json.dump({"total_size": total_size, "chunk_size": chunk_size, "done": sorted(done_indices)}, mf)

    _emit(_build_payload("downloading", time.time()))

    with open(part_path, "r+b") as fh:
        def fetch_and_write(item: tuple[int, tuple[int, int]]) -> None:
            idx, (start, end) = item
            expected = end - start + 1
            target = final_url
            last_err: Exception | None = None
            for attempt in range(6):
                if cancel_event is not None and cancel_event.is_set():
                    raise DownloadCancelled("Download paused by user.")
                try:
                    req = urllib.request.Request(
                        target,
                        headers={"Range": f"bytes={start}-{end}", "User-Agent": "Mozilla/5.0"},
                    )
                    buf = bytearray()
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        while True:
                            if cancel_event is not None and cancel_event.is_set():
                                raise DownloadCancelled("Download paused by user.")
                            block = resp.read(65536)
                            if not block:
                                break
                            buf.extend(block)
                            emit_payload: dict[str, Any] | None = None
                            now = time.time()
                            with write_lock:
                                chunk_progress[idx] = len(buf)
                                if now - state["last_cb"] >= 0.25:
                                    emit_payload = _build_payload("downloading", now)
                                    state["last_cb"] = now
                            if emit_payload is not None:
                                _emit(emit_payload)

                    if len(buf) != expected:
                        raise IOError(f"Short read {len(buf)} != {expected}")

                    emit_payload = None
                    with write_lock:
                        fh.seek(start)
                        fh.write(bytes(buf))
                        done_indices.add(idx)
                        chunk_progress.pop(idx, None)
                        state["downloaded"] += len(buf)
                        now = time.time()
                        total_done = already_bytes + state["downloaded"]
                        if now - state["last_print"] >= 2.0 or total_done >= total_size:
                            elapsed = max(0.01, now - t0)
                            speed_kbs = (state["downloaded"] / 1024.0) / elapsed
                            pct = (total_done / total_size) * 100.0
                            print(f"  {pct:5.1f}% | {total_done/1048576:.2f}/{total_size/1048576:.2f} MB | {speed_kbs:.1f} KB/s", flush=True)
                            _save_chunk_map()
                            state["last_print"] = now
                        if now - state["last_cb"] >= 0.25 or total_done >= total_size:
                            emit_payload = _build_payload("downloading", now)
                            state["last_cb"] = now
                    if emit_payload is not None:
                        _emit(emit_payload)
                    return
                except DownloadCancelled:
                    with write_lock:
                        chunk_progress.pop(idx, None)
                    raise
                except Exception as exc:
                    with write_lock:
                        chunk_progress.pop(idx, None)
                    last_err = exc
                    target = url
                    delay = min(8.0, 1.2 * (attempt + 1))
                    if cancel_event is not None:
                        if cancel_event.wait(delay):
                            raise DownloadCancelled("Download paused by user.")
                    else:
                        time.sleep(delay)
            raise RuntimeError(f"Failed chunk {start}-{end}: {last_err}")

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
        try:
            futures = [pool.submit(fetch_and_write, item) for item in pending]
            for fut in concurrent.futures.as_completed(futures):
                if cancel_event is not None and cancel_event.is_set():
                    pool.shutdown(wait=True, cancel_futures=True)
                    raise DownloadCancelled("Download paused by user.")
                fut.result()
        except DownloadCancelled:
            pool.shutdown(wait=True, cancel_futures=True)
            with write_lock:
                _save_chunk_map()
                pause_payload = _build_payload("paused", time.time())
            _emit(pause_payload)
            raise
        finally:
            pool.shutdown(wait=True, cancel_futures=True)

    if cancel_event is not None and cancel_event.is_set():
        with write_lock:
            _save_chunk_map()
            pause_payload = _build_payload("paused", time.time())
        _emit(pause_payload)
        raise DownloadCancelled("Download paused by user.")

    if len(done_indices) != len(ranges):
        raise RuntimeError(f"Incomplete download: {len(done_indices)}/{len(ranges)} chunks")

    for attempt in range(15):
        try:
            os.replace(part_path, abs_out)
            break
        except PermissionError:
            if attempt == 14:
                raise
            time.sleep(1.0)
    if os.path.exists(map_path):
        os.remove(map_path)

    elapsed = max(0.01, time.time() - t0)
    avg_kbs = (state["downloaded"] / 1024.0) / elapsed
    print(f"Finished {fname} ({total_size} bytes) at {avg_kbs:.1f} KB/s avg", flush=True)
    _emit({
        "status": "complete",
        "filename": fname,
        "pct": 100.0,
        "done_bytes": total_size,
        "total_bytes": total_size,
        "done_mb": round(total_size / 1048576.0, 2),
        "total_mb": round(total_size / 1048576.0, 2),
        "remaining_bytes": 0,
        "remaining_mb": 0.0,
        "speed_mbs": round((state["downloaded"] / 1048576.0) / elapsed, 2),
        "eta_s": 0.0,
    })
    return abs_out


def main() -> None:
    parser = argparse.ArgumentParser(description="Fast parallel HTTP Range downloader.")
    parser.add_argument("url", help="Source URL")
    parser.add_argument("output_path", help="Destination file path")
    parser.add_argument("--workers", type=int, default=16, help="Number of parallel connections")
    parser.add_argument("--chunk-mb", type=float, default=1.0, help="Chunk size in MB")
    args = parser.parse_args()
    download_file(args.url, args.output_path, workers=args.workers, chunk_mb=args.chunk_mb)


if __name__ == "__main__":
    main()
