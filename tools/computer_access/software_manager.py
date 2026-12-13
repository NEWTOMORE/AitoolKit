"""Safe software download verification, official publisher registry, ambiguity & 8GB VRAM advisor."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from urllib.parse import urlparse

from core.paths import TOOLKIT_ROOT

TRUSTED_DOMAINS: dict[str, str] = {
    "ollama.com": "Ollama Inc. (Official Website)",
    "github.com/ollama/ollama": "Ollama Official GitHub Repository",
    "github.com/ggml-org/llama.cpp": "llama.cpp Official GitHub Repository",
    "huggingface.co/meta-llama": "Meta Llama Official Hugging Face Org",
    "huggingface.co/bartowski": "Bartowski Verified GGUF Releases (Hugging Face)",
    "huggingface.co/mradermacher": "mradermacher Quantized GGUF Releases (Hugging Face)",
    "www.python.org": "Python Software Foundation (Official)",
    "python.org": "Python Software Foundation (Official)",
    "www.blender.org": "Blender Foundation (Official)",
    "blender.org": "Blender Foundation (Official)",
    "git-scm.com": "Git for Windows (Official)",
}

UNTRUSTED_PORTALS = (
    "softonic.", "uptodown.", "filehippo.", "download.cnet.", "cnet.", "getintopc.",
    "filehorse.", "malavida.", "softpedia.", "cracks", "repack", "mediafire.com", "mega.nz",
)

OFFICIAL_SOFTWARE_CATALOG: dict[str, dict] = {
    "ollama": {
        "name": "Ollama for Windows",
        "publisher": "Ollama Inc.",
        "url": "https://ollama.com/download/OllamaSetup.exe",
        "official_page": "https://ollama.com/download/windows",
        "winget_id": "Ollama.Ollama",
        "approx_size_mb": 750,
        "notes": "Runs local GGUF/Ollama models on Windows 11.",
    },
    "llama.cpp": {
        "name": "llama.cpp (Windows Release)",
        "publisher": "ggml-org (Official GitHub)",
        "url": "https://github.com/ggml-org/llama.cpp/releases",
        "official_page": "https://github.com/ggml-org/llama.cpp/releases",
        "approx_size_mb": 85,
        "notes": "AI Toolkit already includes llama_vulkan/llama-cli.exe locally.",
    },
}


def check_software_ambiguity(request_text: str) -> str:
    """Return a concise 1-question clarification if requested software is ambiguous (e.g. 'Add Llama')."""
    low = (request_text or "").lower()
    if re.search(r"\b(add|install|download|get)\s+llama\b", low) and not re.search(
        r"(llama\.cpp|ollama|llama[\s-]?(?:3|2|4)|8b|3b|1b|70b|gguf|model)", low
    ):
        return (
            "By **Llama**, do you mean:\n"
            "1. **Ollama** (runtime app for running models),\n"
            "2. **llama.cpp** (local C++ inference engine — already bundled in AI Toolkit's `llama_vulkan`), or\n"
            "3. A **Llama GGUF model** sized for your **Intel Arc A580 8GB** (e.g. `Llama-3.1-8B-Instruct-Q4_K_M`, ~4.9 GB, or `Llama-3.2-3B-Instruct-Q4_K_M`, ~2.0 GB)?"
        )
    return ""


def advise_model_for_8gb_vram(model_family: str = "Llama") -> dict:
    """Recommend practical quantizations for Intel Arc A580 8GB + 16GB RAM + existing Gemma 4 E4B."""
    free_gb = shutil.disk_usage(TOOLKIT_ROOT).free / (1024 ** 3)
    return {
        "hardware": "Ryzen 5 5500 · Intel Arc A580 8GB VRAM · 16GB RAM",
        "free_ssd_gb": round(free_gb, 1),
        "recommended": [
            {
                "name": f"{model_family} 3.1 8B Instruct (Q4_K_M GGUF)",
                "size_gb": 4.9,
                "vram_fit": "Tight but fits inside 8GB VRAM with 4K–8K context (~6.2 GB VRAM)",
                "source": "huggingface.co/bartowski (verified GGUF quantization)",
            },
            {
                "name": f"{model_family} 3.2 3B Instruct (Q4_K_M / Q6_K GGUF)",
                "size_gb": 2.1,
                "vram_fit": "Fast, comfortable 8GB VRAM headroom (~3.2 GB VRAM)",
                "source": "huggingface.co/bartowski (verified GGUF quantization)",
            },
        ],
        "warning": "70B or unquantized F16 8B (~16GB) models exceed your 8GB VRAM and will spill heavily into 16GB system RAM.",
    }


def evaluate_download_source(url: str = "", raw_request: str = "") -> dict:
    """Assess domain credibility and block random/untrusted download portals."""
    low_req = (raw_request or "").lower()
    if not url:
        for portal in UNTRUSTED_PORTALS:
            if portal.rstrip(".") in low_req:
                return {
                    "trusted": False,
                    "publisher": "Unverified third-party portal",
                    "reason": f"'{portal.rstrip('.')}' is an unverified download portal, not an official publisher.",
                }
        if re.search(r"\b(random\s+(?:download\s+)?website|mirror|crack(?:ed)?|repack)\b", low_req):
            return {
                "trusted": False,
                "publisher": "Unknown / Untrusted website",
                "reason": "Random websites, unofficial mirrors, and repacks cannot be verified for authenticity.",
            }
        return {
            "trusted": False,
            "publisher": "Unknown",
            "reason": "No verified official publisher URL was identified.",
        }

    try:
        parsed = urlparse(url)
        host_path = f"{parsed.netloc}{parsed.path}".lower().lstrip("www.")
        host = parsed.netloc.lower()
    except Exception:
        return {"trusted": False, "publisher": "Invalid URL", "reason": "Malformed download URL."}

    for portal in UNTRUSTED_PORTALS:
        if portal in host:
            return {
                "trusted": False,
                "publisher": host,
                "reason": f"Refused untrusted portal/mirror '{host}'. Prefer official developer site or GitHub.",
            }

    for pattern, pub in TRUSTED_DOMAINS.items():
        pat_l = pattern.lower().lstrip("www.")
        if host_path.startswith(pat_l) or host.endswith(pat_l):
            return {"trusted": True, "publisher": pub, "reason": "Verified official/trusted source."}

    return {
        "trusted": False,
        "publisher": host or "Unknown",
        "reason": f"'{host}' is not on the verified official publisher list; cannot confirm authenticity automatically.",
    }


def verify_downloaded_file(filepath: str, expected_sha256: str = "") -> dict:
    """Compute SHA-256 and check Windows Authenticode signature for downloaded executables."""
    if not os.path.isfile(filepath):
        return {"ok": False, "sha256": "", "signature_status": "Missing", "error": "File not found."}

    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    sha = h.hexdigest()

    if expected_sha256 and sha.lower() != expected_sha256.strip().lower():
        return {"ok": False, "sha256": sha, "signature_status": "HashMismatch", "error": "SHA-256 checksum mismatch."}

    sig_status = "N/A"
    signer = ""
    if filepath.lower().endswith((".exe", ".msi", ".msix", ".ps1", ".dll")):
        try:
            ps_cmd = (
                f"$s = Get-AuthenticodeSignature -LiteralPath '{filepath.replace(chr(39), chr(39)*2)}'; "
                f"Write-Output ($s.Status.ToString() + '|' + ($s.SignerCertificate.Subject))"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True, text=True, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            parts = (res.stdout or "").strip().split("|", 1)
            sig_status = parts[0] if parts and parts[0] else "Unknown"
            signer = parts[1] if len(parts) > 1 else ""
        except Exception as exc:
            sig_status = f"CheckError: {exc}"

    return {"ok": True, "sha256": sha, "signature_status": sig_status, "signer": signer}
