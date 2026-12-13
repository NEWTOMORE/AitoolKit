"""One-time hardware scan, manual overrides, resource profiles, VRAM fit estimator & on-demand metrics."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any

from storage.storage_manager import ensure_storage_layout

LLAMA_CLI_EXE = r"C:\AI_Toolkit\tools\llama_vulkan\llama-cli.exe"
LLAMA_SERVER_EXE = r"C:\AI_Toolkit\tools\llama_vulkan\llama-server.exe"
SD_CLI_EXE = r"C:\AI_Toolkit\tools\sd_vulkan\sd-cli.exe"
REALESRGAN_EXE = r"C:\AI_Toolkit\tools\realesrgan\realesrgan-ncnn-vulkan.exe"

RESOURCE_PROFILES: dict[str, dict[str, Any]] = {
    "Low Resource": {
        "cpu_threads": 4,
        "ctx_size": 2048,
        "max_output_tokens": 1024,
        "kv_quant": "q8_0",
        "flash_attn": "on",
        "gpu_layers": 99,
        "notes": "Lower CPU thread load & smaller 2K KV cache; preserves responsiveness while gaming/browsing.",
    },
    "Balanced": {
        "cpu_threads": 6,
        "ctx_size": 4096,
        "max_output_tokens": 1536,
        "kv_quant": "q8_0",
        "flash_attn": "on",
        "gpu_layers": 99,
        "notes": "Recommended for Ryzen 5 5500 (6C/12T) + Intel Arc A580 8GB + 16GB RAM.",
    },
    "Maximum Practical": {
        "cpu_threads": 10,
        "ctx_size": 8192,
        "max_output_tokens": 2048,
        "kv_quant": "q8_0",
        "flash_attn": "on",
        "gpu_layers": 99,
        "notes": "Higher context & batch threads; monitor RAM/VRAM if using models >5 GB.",
    },
}


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("sullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def _get_ram_info() -> dict[str, float]:
    st = _MEMORYSTATUSEX()
    st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return {
            "total_gb": round(st.ullTotalPhys / (1024 ** 3), 2),
            "available_gb": round(st.ullAvailPhys / (1024 ** 3), 2),
            "used_pct": float(st.dwMemoryLoad),
        }
    return {"total_gb": 16.0, "available_gb": 8.0, "used_pct": 50.0}


def _probe_vulkan_devices() -> list[dict[str, Any]]:
    """Probe Vulkan GPUs using bundled llama-cli.exe --list-devices for accurate >4GB VRAM reporting."""
    if not os.path.isfile(LLAMA_CLI_EXE):
        return []
    try:
        res = subprocess.run(
            [LLAMA_CLI_EXE, "--list-devices"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        devices: list[dict[str, Any]] = []
        for ln in out.splitlines():
            m = re.search(r"(Vulkan\d+)\s*:\s*(.+?)\s*\((\d+)\s*MiB,\s*(\d+)\s*MiB\s*free\)", ln)
            if m:
                total_mib = int(m.group(3))
                free_mib = int(m.group(4))
                devices.append({
                    "id": m.group(1),
                    "name": m.group(2).strip(),
                    "vram_total_mb": total_mib,
                    "vram_free_mb": free_mib,
                    "vram_total_gb": round(total_mib / 1024.0, 2),
                    "vram_free_gb": round(free_mib / 1024.0, 2),
                })
        return devices
    except Exception:
        return []


def _query_cim_hardware() -> dict[str, Any]:
    ps = (
        "$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors; "
        "$os = Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber; "
        "$gpu = Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,AdapterRAM; "
        "@{cpu=$cpu; os=$os; gpu=@($gpu)} | ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout.strip():
            return json.loads(res.stdout.strip())
    except Exception:
        pass
    return {}


def run_hardware_scan(*, force_refresh: bool = False) -> dict[str, Any]:
    """Run one-time hardware detection (or return cached hardware_profile.json unless forced)."""
    paths = ensure_storage_layout()
    hw_file = paths["hardware_file"]
    if not force_refresh and os.path.isfile(hw_file):
        try:
            with open(hw_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if isinstance(cached, dict) and cached.get("cpu_name"):
                return cached
        except Exception:
            pass

    cim = _query_cim_hardware()
    cpu = cim.get("cpu") or {}
    os_info = cim.get("os") or {}
    gpus = cim.get("gpu") or []
    if isinstance(gpus, dict):
        gpus = [gpus]

    ram = _get_ram_info()
    vk_devs = _probe_vulkan_devices()

    gpu_name = "Intel(R) Arc(TM) A580 Graphics"
    gpu_driver = ""
    for g in gpus:
        n = str(g.get("Name") or "")
        if "arc" in n.lower() or "intel" in n.lower() or not gpu_driver:
            gpu_name = n or gpu_name
            gpu_driver = str(g.get("DriverVersion") or "")

    vram_gb = 7.91
    vram_free_gb = 6.5
    vulkan_id = "Vulkan0"
    if vk_devs:
        primary_vk = vk_devs[0]
        vulkan_id = primary_vk["id"]
        gpu_name = primary_vk["name"] or gpu_name
        vram_gb = primary_vk["vram_total_gb"]
        vram_free_gb = primary_vk["vram_free_gb"]

    ort_providers: list[str] = []
    try:
        import onnxruntime as ort
        ort_providers = list(ort.get_available_providers())
    except Exception:
        pass

    du = shutil.disk_usage(r"C:\AI_Toolkit")
    drives = []
    for dl in ("C:\\", "D:\\", "E:\\"):
        if os.path.exists(dl):
            try:
                d_u = shutil.disk_usage(dl)
                drives.append({
                    "drive": dl,
                    "total_gb": round(d_u.total / (1024 ** 3), 1),
                    "free_gb": round(d_u.free / (1024 ** 3), 1),
                })
            except OSError:
                pass

    profile: dict[str, Any] = {
        "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cpu_name": str(cpu.get("Name") or "AMD Ryzen 5 5500").strip(),
        "cpu_cores": int(cpu.get("NumberOfCores") or 6),
        "cpu_threads": int(cpu.get("NumberOfLogicalProcessors") or (os.cpu_count() or 12)),
        "ram_total_gb": ram["total_gb"],
        "ram_available_gb": ram["available_gb"],
        "gpu_name": gpu_name,
        "gpu_driver": gpu_driver,
        "vram_dedicated_gb": vram_gb,
        "vram_free_gb_at_scan": vram_free_gb,
        "vulkan_device": vulkan_id,
        "vulkan_supported": bool(vk_devs),
        "cuda_supported": False,
        "directml_supported": "DmlExecutionProvider" in ort_providers,
        "ort_providers": ort_providers,
        "os_caption": str(os_info.get("Caption") or "Windows 11"),
        "os_version": str(os_info.get("Version") or ""),
        "os_build": str(os_info.get("BuildNumber") or ""),
        "storage_c_total_gb": round(du.total / (1024 ** 3), 1),
        "storage_c_free_gb": round(du.free / (1024 ** 3), 1),
        "drives": drives,
        "runtimes": {
            "llama_server": os.path.isfile(LLAMA_SERVER_EXE),
            "llama_cli": os.path.isfile(LLAMA_CLI_EXE),
            "sd_cli": os.path.isfile(SD_CLI_EXE),
            "realesrgan": os.path.isfile(REALESRGAN_EXE),
            "ollama_cli": bool(shutil.which("ollama")),
            "blender": bool(shutil.which("blender")) or os.path.isfile(r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe"),
            "python_exe": sys.executable,
        },
        "model_dirs": {
            "llm": r"C:\AI_Toolkit\models\ollama",
            "sd": r"C:\AI_Toolkit\models\sd",
            "3d": r"C:\AI_Toolkit\models\3d",
            "voice": r"C:\AI_Toolkit\models\voice",
        },
        "manual_overrides": {},
        "explanation": (
            f"Detected {cpu.get('Name', 'CPU').strip()} ({cpu.get('NumberOfCores', 6)}C/{cpu.get('NumberOfLogicalProcessors', 12)}T), "
            f"{ram['total_gb']} GB system RAM, and {gpu_name} with {vram_gb} GB dedicated VRAM via {vulkan_id}. "
            "No CUDA is present; primary GPU acceleration uses Vulkan and CPU fallback runs on Ryzen 5 5500."
        ),
    }

    # Preserve any previous manual overrides on refresh
    if os.path.isfile(hw_file):
        try:
            with open(hw_file, "r", encoding="utf-8") as f:
                old = json.load(f)
            if isinstance(old.get("manual_overrides"), dict) and old["manual_overrides"]:
                profile["manual_overrides"] = old["manual_overrides"]
                for k, v in old["manual_overrides"].items():
                    if v not in ("", None):
                        profile[k] = v
        except Exception:
            pass

    save_hardware_profile(profile)
    return profile


def save_hardware_profile(profile: dict[str, Any]) -> None:
    paths = ensure_storage_layout()
    hw_file = paths["hardware_file"]
    tmp = hw_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)
    os.replace(tmp, hw_file)


def apply_hardware_overrides(overrides: dict[str, Any]) -> dict[str, Any]:
    """Allow manual user corrections to detected hardware profile."""
    prof = run_hardware_scan(force_refresh=False)
    clean_ov = dict(prof.get("manual_overrides") or {})
    for k, v in overrides.items():
        if v is None or v == "":
            clean_ov.pop(k, None)
        else:
            clean_ov[k] = v
            prof[k] = v
    prof["manual_overrides"] = clean_ov
    save_hardware_profile(prof)
    return prof


def estimate_model_fit(
    file_size_gb: float,
    *,
    ctx_size: int = 4096,
    gpu_layers: int = 99,
    kv_quant: str = "q8_0",
    vram_gb: float | None = None,
    ram_gb: float | None = None,
    mmproj_gb: float = 0.0,
) -> dict[str, Any]:
    """Estimate realistic RAM + VRAM consumption after KV cache, Vulkan overhead & Windows desktop memory."""
    hw = run_hardware_scan(force_refresh=False)
    tot_vram = float(vram_gb if vram_gb is not None else hw.get("vram_dedicated_gb", 7.9))
    tot_ram = float(ram_gb if ram_gb is not None else hw.get("ram_total_gb", 16.0))
    usable_vram = max(1.0, tot_vram - 1.35)  # Windows desktop + display manager + other apps

    kv_factor = 0.55 if kv_quant == "q8_0" else (0.35 if kv_quant == "q4_0" else 1.0)
    # Approximate KV cache scale for 4B-9B models
    kv_gb = (ctx_size / 4096.0) * (0.55 if file_size_gb >= 4.0 else 0.32) * kv_factor
    runtime_overhead_gb = 0.45

    if gpu_layers == 0:
        est_ram = round(file_size_gb * 1.12 + kv_gb + 0.5, 2)
        verdict = "Comfortable CPU" if est_ram <= (tot_ram - 5.0) else ("Tight RAM" if est_ram <= (tot_ram - 2.5) else "Exceeds Safe RAM")
        return {
            "backend": "CPU",
            "est_vram_gb": 0.0,
            "est_ram_gb": est_ram,
            "usable_vram_gb": round(usable_vram, 2),
            "fits_vram_fully": False,
            "verdict": verdict,
            "recommended_ctx": 4096 if file_size_gb <= 2.6 else 2048,
            "notes": f"CPU-only (~{est_ram} GB of {tot_ram} GB RAM). Leaves GPU free.",
        }

    est_vram = round(file_size_gb * 1.06 + mmproj_gb + kv_gb + runtime_overhead_gb, 2)
    est_ram = round(0.55 + max(0.0, est_vram - usable_vram) * 1.15, 2)
    if est_vram <= usable_vram - 0.5:
        verdict = "Comfortable VRAM Fit"
        rec_ctx = 8192 if file_size_gb <= 4.2 else 4096
    elif est_vram <= tot_vram - 0.4:
        verdict = "Tight VRAM Fit"
        rec_ctx = 4096
    elif file_size_gb <= tot_vram - 0.5:
        verdict = "Partial GPU / Shared Spill"
        rec_ctx = 2048
    else:
        verdict = "Heavy RAM Spill (Slow)"
        rec_ctx = 2048

    return {
        "backend": "Vulkan0 (Intel Arc A580)",
        "est_vram_gb": est_vram,
        "est_ram_gb": est_ram,
        "usable_vram_gb": round(usable_vram, 2),
        "fits_vram_fully": est_vram <= usable_vram,
        "verdict": verdict,
        "recommended_ctx": rec_ctx,
        "notes": (
            f"Est. {est_vram} GB VRAM (safe usable ~{usable_vram:.1f} GB of {tot_vram:.1f} GB after Windows overhead) "
            f"+ ~{est_ram} GB RAM."
        ),
    }


def get_live_metrics(engine=None, *, probe_vram: bool = False) -> dict[str, Any]:
    """On-demand system & inference metrics snapshot (zero background polling)."""
    ram = _get_ram_info()
    cpu_pct: float | None = None
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average"],
            capture_output=True, text=True, timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        val = (res.stdout or "").strip()
        if val:
            cpu_pct = float(val)
    except Exception:
        cpu_pct = None

    vk_free_gb = None
    vk_total_gb = None
    if probe_vram:
        devs = _probe_vulkan_devices()
        if devs:
            vk_total_gb = devs[0]["vram_total_gb"]
            vk_free_gb = devs[0]["vram_free_gb"]

    eng_status = engine.get_status() if engine is not None else {"loaded": False}
    return {
        "ram_total_gb": ram["total_gb"],
        "ram_available_gb": ram["available_gb"],
        "ram_used_gb": round(ram["total_gb"] - ram["available_gb"], 2),
        "ram_used_pct": ram["used_pct"],
        "cpu_load_pct": cpu_pct,
        "gpu_temp_c": None,        # Intel Arc Windows driver does not expose GPU temp via standard Win32 CIM
        "gpu_power_w": None,
        "vram_total_gb": vk_total_gb,
        "vram_free_gb": vk_free_gb,
        "engine": eng_status,
    }
