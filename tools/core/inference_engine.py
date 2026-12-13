"""Persistent single-instance llama-server.exe manager with SSE streaming and llama-cli fallback."""

from __future__ import annotations

import atexit
import base64
from collections import deque
import glob
import json
import mimetypes
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Iterator

LLAMA_SERVER_EXE = r"C:\AI_Toolkit\tools\llama_vulkan\llama-server.exe"
LLAMA_CLI_EXE = r"C:\AI_Toolkit\tools\llama_vulkan\llama-cli.exe"
MODEL_DIR = r"C:\AI_Toolkit\models\ollama"


def _pick_free_port(preferred: int = 18080) -> int:
    for port in (preferred, 18081, 18082, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return int(s.getsockname()[1])
            except OSError:
                continue
    return 18090


def find_matching_mmproj(model_path: str) -> str:
    """Find a family-compatible multimodal projector GGUF without mismatching architectures."""
    if not model_path:
        return ""
    base = os.path.basename(model_path).lower()
    search_dirs = []
    parent = os.path.dirname(os.path.abspath(model_path))
    if os.path.isdir(parent):
        search_dirs.append(parent)
    if os.path.isdir(MODEL_DIR) and os.path.abspath(MODEL_DIR) != parent:
        search_dirs.append(MODEL_DIR)

    candidates: list[str] = []
    for d in search_dirs:
        candidates.extend(glob.glob(os.path.join(d, "*mmproj*.gguf")))
    if not candidates:
        return ""

    # Strictly match model family so Gemma mmproj never attaches to Qwen or Llama
    if "gemma-4" in base or "gemma4" in base:
        fam = [c for c in candidates if "gemma-4" in os.path.basename(c).lower() or "gemma4" in os.path.basename(c).lower()]
        return sorted(fam, key=os.path.getsize, reverse=True)[0] if fam else ""
    if "gemma" in base:
        fam = [c for c in candidates if "gemma" in os.path.basename(c).lower()]
        return sorted(fam, key=os.path.getsize, reverse=True)[0] if fam else ""
    if "qwen3.5" in base:
        fam = [c for c in candidates if "qwen3.5" in os.path.basename(c).lower()]
        return sorted(fam, key=os.path.getsize, reverse=True)[0] if fam else ""
    if "qwen3-vl" in base or "qwen3vl" in base or "qwen2.5-vl" in base or "qwen" in base:
        fam = [c for c in candidates if "qwen" in os.path.basename(c).lower()]
        return sorted(fam, key=os.path.getsize, reverse=True)[0] if fam else ""

    # Exact stem prefix match if present
    stem = os.path.splitext(base)[0].split(".")[0]
    fam = [c for c in candidates if stem and stem in os.path.basename(c).lower()]
    return sorted(fam, key=os.path.getsize, reverse=True)[0] if fam else ""


def _strip_thinking(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<\|channel>thought.*?<channel\|>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"^\s*thought\s*\n.*?(?:\n\n|$)", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def _encode_image_data_uri(image_path: str) -> str:
    mime, _ = mimetypes.guess_type(image_path)
    if not mime or not mime.startswith("image/"):
        mime = "image/png"
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def attach_image_to_messages(messages: list[dict[str, Any]], image_path: str) -> list[dict[str, Any]]:
    """Attach a local image as an OpenAI-compatible image_url content part on the final user message."""
    if not image_path or not os.path.isfile(image_path):
        return messages
    data_uri = _encode_image_data_uri(image_path)
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            txt = str(out[i].get("content") or "")
            out[i]["content"] = [
                {"type": "text", "text": txt or "Describe this image."},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ]
            break
    return out


def stream_chat_via_server_url(
    server_url: str,
    messages: list[dict[str, Any]],
    *,
    temperature: float = 0.7,
    top_p: float = 0.9,
    top_k: int = 40,
    repeat_penalty: float = 1.15,
    max_tokens: int = 2048,
    seed: int = -1,
    stop: list[str] | None = None,
    image_path: str = "",
    cancel_event: threading.Event | None = None,
    timeout_s: float = 180.0,
) -> Iterator[dict[str, Any]]:
    """Stream SSE chat completion tokens from a running llama-server.exe endpoint."""
    import httpx

    payload_msgs = attach_image_to_messages(messages, image_path) if image_path else messages
    payload: dict[str, Any] = {
        "messages": payload_msgs,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": float(temperature),
        "top_p": float(top_p),
        "top_k": int(top_k),
        "repeat_penalty": float(repeat_penalty),
        "max_tokens": int(max_tokens),
    }
    if seed is not None and int(seed) >= 0:
        payload["seed"] = int(seed)
    if stop:
        payload["stop"] = list(stop)

    t0 = time.perf_counter()
    reply_parts: list[str] = []
    thought_parts: list[str] = []
    timings: dict[str, Any] = {}
    usage: dict[str, Any] = {}

    endpoint = server_url.rstrip("/") + "/v1/chat/completions"
    with httpx.Client(timeout=httpx.Timeout(connect=5.0, read=timeout_s, write=15.0, pool=5.0)) as client:
        with client.stream("POST", endpoint, json=payload) as resp:
            if resp.status_code != 200:
                err_body = resp.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"llama-server HTTP {resp.status_code}: {err_body[:400]}")

            in_think_tag = False
            for raw_line in resp.iter_lines():
                if cancel_event is not None and cancel_event.is_set():
                    break
                if not raw_line:
                    continue
                line = raw_line.strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    obj = json.loads(data_str)
                except Exception:
                    continue

                if isinstance(obj.get("timings"), dict):
                    timings.update(obj["timings"])
                if isinstance(obj.get("usage"), dict):
                    usage.update(obj["usage"])

                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}

                rc = delta.get("reasoning_content")
                if rc:
                    thought_parts.append(str(rc))
                    yield {"type": "thinking", "text": str(rc)}

                chunk = delta.get("content")
                if chunk:
                    s = str(chunk)
                    if "<think>" in s:
                        in_think_tag = True
                        s = s.replace("<think>", "")
                    if "</think>" in s:
                        before, after = s.split("</think>", 1)
                        if before:
                            thought_parts.append(before)
                            yield {"type": "thinking", "text": before}
                        in_think_tag = False
                        s = after
                    if not s:
                        continue
                    if in_think_tag:
                        thought_parts.append(s)
                        yield {"type": "thinking", "text": s}
                    else:
                        reply_parts.append(s)
                        yield {"type": "token", "text": s}

    elapsed = max(0.001, time.perf_counter() - t0)
    full_text = _strip_thinking("".join(reply_parts))
    completion_tokens = int(timings.get("predicted_n") or usage.get("completion_tokens") or 0)
    prompt_tokens = int(timings.get("prompt_n") or usage.get("prompt_tokens") or 0)
    pred_ms = float(timings.get("predicted_ms") or 0.0)
    prompt_ms = float(timings.get("prompt_ms") or 0.0)
    tok_per_s = float(timings.get("predicted_per_second") or ((completion_tokens / (pred_ms / 1000.0)) if pred_ms > 0 else (completion_tokens / elapsed if completion_tokens else 0.0)))
    prompt_tok_s = float(timings.get("prompt_per_second") or ((prompt_tokens / (prompt_ms / 1000.0)) if prompt_ms > 0 else 0.0))

    yield {
        "type": "done",
        "text": full_text,
        "thinking": "".join(thought_parts).strip(),
        "cancelled": bool(cancel_event is not None and cancel_event.is_set()),
        "metrics": {
            "tok_per_s": round(tok_per_s, 2),
            "prompt_tok_per_s": round(prompt_tok_s, 2),
            "completion_tokens": completion_tokens,
            "prompt_tokens": prompt_tokens,
            "elapsed_s": round(elapsed, 2),
        },
    }


def run_chat_cli_fallback(
    model: str,
    prompt_text: str,
    *,
    temp: float = 0.7,
    top_p: float = 0.9,
    top_k: int = 40,
    repeat_penalty: float = 1.15,
    seed: int = -1,
    system_prompt: str = "",
    image_path: str = "",
    audio_path: str = "",
    ctx_size: int = 4096,
    max_tokens: int = 2048,
    gpu_layers: int = 99,
    threads: int = 6,
    reasoning: str = "off",
) -> str:
    """Fallback single-turn inference via llama-cli.exe (required for audio input or standalone CLI)."""
    if not os.path.exists(LLAMA_CLI_EXE):
        raise RuntimeError(f"llama-cli.exe not found at {LLAMA_CLI_EXE}")

    mmproj = find_matching_mmproj(model) if (image_path or audio_path) else ""
    if (image_path or audio_path) and not mmproj:
        raise RuntimeError(f"No compatible multimodal projector (*mmproj*.gguf) found for {os.path.basename(model)}.")

    with tempfile.TemporaryDirectory() as tmpdir:
        prompt_path = os.path.join(tmpdir, "chat_prompt.txt")
        out_path = os.path.join(tmpdir, "chat_out.txt")
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(prompt_text)

        cmd = [
            LLAMA_CLI_EXE,
            "-m", model,
            "-ngl", str(int(gpu_layers)),
            "-t", str(max(1, int(threads))),
            "-c", str(int(ctx_size)),
            "-n", str(int(max_tokens)),
            "-st",
            "--simple-io",
            "--temp", f"{float(temp):.2f}",
            "--top-p", f"{float(top_p):.2f}",
            "--top-k", str(int(top_k)),
            "--repeat-penalty", f"{float(repeat_penalty):.2f}",
            "--repeat-last-n", "128",
            "--min-p", "0.05",
            "--no-display-prompt",
            "-f", prompt_path,
            "-o", out_path,
        ]
        if seed is not None and int(seed) >= 0:
            cmd.extend(["-s", str(int(seed))])
        if system_prompt:
            cmd.extend(["-sys", system_prompt])
        if "gemma" in os.path.basename(model).lower() or "qwen3" in os.path.basename(model).lower():
            cmd.extend(["--reasoning", reasoning if reasoning in ("on", "off", "auto") else "off"])
        if mmproj:
            cmd.extend(["-mm", mmproj])
            if image_path:
                cmd.extend(["--image", image_path])
            if audio_path:
                cmd.extend(["--audio", audio_path])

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
        reply = raw_out.rsplit("\nAssistant:", 1)[-1]
    elif "Assistant:" in raw_out:
        reply = raw_out.rsplit("Assistant:", 1)[-1]
    else:
        reply = re.sub(r"\[\s*Prompt:.*$", "", raw_out, flags=re.DOTALL)
        reply = re.sub(r"\bExiting\.\.\.\s*$", "", reply)

    return _strip_thinking(reply)


class LlamaInferenceEngine:
    """Manages one persistent llama-server.exe instance at a time for Intel Arc A580 & Ryzen 5 5500."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._stderr_tail: deque[str] = deque(maxlen=80)
        self._reader_thread: threading.Thread | None = None
        self._port: int = 18080
        self._url: str = ""
        self._config_sig: tuple | None = None
        self._model_path: str = ""
        self._mmproj_path: str = ""
        self._ctx_size: int = 4096
        self._gpu_layers: int = 99
        self._threads: int = 6
        self._load_time_s: float = 0.0
        self._last_metrics: dict[str, Any] = {}

    def _drain_logs(self, pipe) -> None:
        try:
            for line in pipe:
                txt = line.rstrip("\r\n")
                if txt:
                    self._stderr_tail.append(txt)
        except Exception:
            pass

    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            running = self.is_running()
            return {
                "loaded": running,
                "pid": self._proc.pid if running and self._proc else None,
                "url": self._url if running else "",
                "model_path": self._model_path if running else "",
                "model_name": os.path.basename(self._model_path) if running and self._model_path else "",
                "mmproj_path": self._mmproj_path if running else "",
                "ctx_size": self._ctx_size if running else 0,
                "gpu_layers": self._gpu_layers if running else 0,
                "threads": self._threads if running else 0,
                "load_time_s": self._load_time_s if running else 0.0,
                "last_metrics": dict(self._last_metrics),
                "backend": ("CPU" if self._gpu_layers == 0 else "Vulkan0 (Intel Arc A580)") if running else "Idle",
            }

    def unload(self) -> bool:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._config_sig = None
            self._url = ""
            if proc is None:
                return False
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=4.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
            except Exception:
                pass
            try:
                if proc.stdout is not None and not proc.stdout.closed:
                    proc.stdout.close()
            except Exception:
                pass
            return True

    def ensure_loaded(
        self,
        model_path: str,
        *,
        ctx_size: int = 4096,
        gpu_layers: int = 99,
        threads: int = 6,
        flash_attn: str = "on",
        kv_quant: str = "q8_0",
        mmproj_path: str = "",
        need_vision: bool = False,
        reasoning: str = "off",
        startup_timeout_s: float = 65.0,
    ) -> dict[str, Any]:
        if not os.path.isfile(model_path):
            return {"ok": False, "url": "", "error": f"Model file not found: {model_path}", "reloaded": False}
        if not os.path.isfile(LLAMA_SERVER_EXE):
            return {"ok": False, "url": "", "error": f"llama-server.exe not found at {LLAMA_SERVER_EXE}", "reloaded": False}

        resolved_mmproj = ""
        if need_vision:
            resolved_mmproj = mmproj_path if (mmproj_path and os.path.isfile(mmproj_path)) else find_matching_mmproj(model_path)
        sig = (
            os.path.abspath(model_path),
            int(ctx_size),
            int(gpu_layers),
            int(threads),
            str(flash_attn or "on"),
            str(kv_quant or ""),
            os.path.abspath(resolved_mmproj) if resolved_mmproj else "",
            str(reasoning or "off"),
        )

        with self._lock:
            if self.is_running() and self._config_sig == sig:
                # Quick health verify
                try:
                    with urllib.request.urlopen(self._url + "/health", timeout=2.0) as r:
                        if r.status == 200:
                            return {"ok": True, "url": self._url, "load_time_s": self._load_time_s, "reloaded": False}
                except Exception:
                    pass

            # Unload any previous model first (strict 1-large-model policy for 8GB VRAM)
            self.unload()
            self._stderr_tail.clear()
            port = _pick_free_port(18080)
            url = f"http://127.0.0.1:{port}"

            cmd = [
                LLAMA_SERVER_EXE,
                "-m", os.path.abspath(model_path),
                "--host", "127.0.0.1",
                "--port", str(port),
                "-c", str(max(512, int(ctx_size))),
                "-ngl", str(int(gpu_layers)),
                "-t", str(max(1, int(threads))),
                "-np", "1",
                "--no-webui",
                "--jinja",
                "--reasoning", reasoning if reasoning in ("on", "off", "auto") else "off",
            ]
            if flash_attn in ("on", "off", "auto"):
                cmd.extend(["-fa", flash_attn])
            if kv_quant in ("q8_0", "q4_0", "f16"):
                cmd.extend(["-ctk", kv_quant, "-ctv", kv_quant])
            if resolved_mmproj:
                cmd.extend(["-mm", os.path.abspath(resolved_mmproj)])
            else:
                cmd.append("--no-mmproj")

            t0 = time.perf_counter()
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            self._proc = proc
            if proc.stdout is not None:
                self._reader_thread = threading.Thread(target=self._drain_logs, args=(proc.stdout,), daemon=True)
                self._reader_thread.start()

            deadline = t0 + startup_timeout_s
            ready = False
            while time.perf_counter() < deadline:
                if proc.poll() is not None:
                    tail = "\n".join(list(self._stderr_tail)[-15:])
                    self._proc = None
                    return {
                        "ok": False,
                        "url": "",
                        "error": f"llama-server exited early (code {proc.returncode}): {tail}",
                        "reloaded": True,
                    }
                try:
                    with urllib.request.urlopen(url + "/health", timeout=1.5) as resp:
                        if resp.status == 200:
                            ready = True
                            break
                except urllib.error.HTTPError as he:
                    # 503 means server is alive and still loading model weights
                    if he.code == 503:
                        time.sleep(0.35)
                        continue
                except Exception:
                    pass
                time.sleep(0.35)

            if not ready:
                tail = "\n".join(list(self._stderr_tail)[-15:])
                self.unload()
                return {
                    "ok": False,
                    "url": "",
                    "error": f"Timed out waiting for llama-server /health after {startup_timeout_s}s. {tail}",
                    "reloaded": True,
                }

            load_s = round(time.perf_counter() - t0, 2)
            self._port = port
            self._url = url
            self._config_sig = sig
            self._model_path = os.path.abspath(model_path)
            self._mmproj_path = resolved_mmproj
            self._ctx_size = int(ctx_size)
            self._gpu_layers = int(gpu_layers)
            self._threads = int(threads)
            self._load_time_s = load_s
            return {"ok": True, "url": url, "load_time_s": load_s, "reloaded": True}

    def stream_chat(
        self,
        model_path: str,
        messages: list[dict[str, Any]],
        *,
        ctx_size: int = 4096,
        max_tokens: int = 2048,
        temperature: float = 0.7,
        top_p: float = 0.9,
        top_k: int = 40,
        repeat_penalty: float = 1.15,
        seed: int = -1,
        stop: list[str] | None = None,
        gpu_layers: int = 99,
        threads: int = 6,
        flash_attn: str = "on",
        kv_quant: str = "q8_0",
        mmproj_path: str = "",
        keep_vision_loaded: bool = False,
        reasoning: str = "off",
        image_path: str = "",
        cancel_event: threading.Event | None = None,
    ) -> Iterator[dict[str, Any]]:
        need_vis = bool((image_path and os.path.isfile(image_path)) or keep_vision_loaded)
        load_res = self.ensure_loaded(
            model_path,
            ctx_size=ctx_size,
            gpu_layers=gpu_layers,
            threads=threads,
            flash_attn=flash_attn,
            kv_quant=kv_quant,
            mmproj_path=mmproj_path,
            need_vision=need_vis,
            reasoning=reasoning,
        )
        if not load_res["ok"]:
            raise RuntimeError(load_res.get("error") or "Failed to load model in llama-server.")

        for ev in stream_chat_via_server_url(
            load_res["url"],
            messages,
            temperature=temperature,
            top_p=top_p,
            top_k=top_k,
            repeat_penalty=repeat_penalty,
            max_tokens=max_tokens,
            seed=seed,
            stop=stop,
            image_path=image_path,
            cancel_event=cancel_event,
        ):
            if ev["type"] == "done":
                ev["metrics"]["load_time_s"] = load_res.get("load_time_s", self._load_time_s)
                ev["metrics"]["reloaded"] = load_res.get("reloaded", False)
                self._last_metrics = dict(ev["metrics"])
            yield ev


_ENGINE_SINGLETON: LlamaInferenceEngine | None = None
_ENGINE_LOCK = threading.Lock()


def get_engine() -> LlamaInferenceEngine:
    global _ENGINE_SINGLETON
    with _ENGINE_LOCK:
        if _ENGINE_SINGLETON is None:
            _ENGINE_SINGLETON = LlamaInferenceEngine()
            atexit.register(_ENGINE_SINGLETON.unload)
        return _ENGINE_SINGLETON


def smoke_test_model(
    model_path: str,
    *,
    gpu_layers: int = 99,
    ctx_size: int = 2048,
    threads: int = 6,
    mmproj_path: str = "",
) -> dict[str, Any]:
    """Run a bounded live load + 24-token generation benchmark on an isolated port."""
    eng = LlamaInferenceEngine()
    try:
        load_res = eng.ensure_loaded(
            model_path,
            ctx_size=ctx_size,
            gpu_layers=gpu_layers,
            threads=threads,
            flash_attn="on",
            kv_quant="q8_0",
            mmproj_path=mmproj_path,
            need_vision=bool(mmproj_path),
            reasoning="off",
            startup_timeout_s=60.0,
        )
        if not load_res["ok"]:
            return {"ok": False, "error": load_res.get("error", "Load failed"), "load_time_s": 0.0, "tok_per_s": 0.0}

        final_ev: dict[str, Any] = {}
        for ev in stream_chat_via_server_url(
            load_res["url"],
            [{"role": "user", "content": "Reply with exactly: MODEL_OK 42"}],
            temperature=0.0,
            max_tokens=32,
        ):
            if ev["type"] == "done":
                final_ev = ev
        metrics = final_ev.get("metrics") or {}
        has_output = bool((final_ev.get("text") or "").strip() or (final_ev.get("thinking") or "").strip())
        return {
            "ok": has_output,
            "load_time_s": load_res.get("load_time_s", 0.0),
            "tok_per_s": metrics.get("tok_per_s", 0.0),
            "prompt_tok_per_s": metrics.get("prompt_tok_per_s", 0.0),
            "sample_output": (final_ev.get("text") or final_ev.get("thinking") or "")[:120],
            "error": "" if has_output else "Empty completion returned during smoke test.",
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "load_time_s": 0.0, "tok_per_s": 0.0}
    finally:
        eng.unload()
