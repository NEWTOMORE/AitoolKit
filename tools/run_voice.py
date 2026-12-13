"""Synthesize English, Hindi, Arabic & Bangla speech offline (Kokoro-ONNX, espeak-ng, and Indic Parler-TTS)."""

import argparse
import ctypes
from datetime import datetime
import os
import re
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fast_download import download_file

MODEL_DIR = r"C:\AI_Toolkit\models\voice"
OUTPUT_DIR = os.environ.get("AI_OUTPUT_DIR") or r"C:\Users\User X\Downloads"
MODEL_PATH = os.path.join(MODEL_DIR, "kokoro-v1.0.int8.onnx")
VOICES_PATH = os.path.join(MODEL_DIR, "voices-v1.0.bin")
STORY_VOICE_PY = r"C:\AI_Toolkit\tools\shared_env\Scripts\python.exe"
STORY_VOICE_SCRIPT = r"C:\AI_Toolkit\tools\run_story_voice.py"

MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx"
VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"

_BANGLA_RE = re.compile(r"[\u0980-\u09FF]")
_HINDI_RE = re.compile(r"[\u0900-\u097F]")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_HINDI_VOICES = ("hf_alpha", "hf_beta", "hm_omega", "hm_psi")


def ensure_kokoro_models() -> None:
    """Download Kokoro ONNX int8 model files via 16-connection downloader if missing."""
    os.makedirs(MODEL_DIR, exist_ok=True)
    if not os.path.exists(MODEL_PATH):
        download_file(MODEL_URL, MODEL_PATH, workers=16, chunk_mb=1.0)
    if not os.path.exists(VOICES_PATH):
        download_file(VOICES_URL, VOICES_PATH, workers=16, chunk_mb=1.0)


def clean_tts_text(text: str) -> str:
    """Strip Markdown/control clutter so TTS speaks cleanly without punctuation artifacts."""
    cleaned = (text or "").replace("\ufffd", "")
    cleaned = re.sub(r"[\u200b-\u200d\ufeff]", "", cleaned)
    cleaned = re.sub(r"```.*?```", " ", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"(?m)^\s{0,3}(?:#{1,6}\s*|[-*_]{3,}\s*)$", "", cleaned)
    cleaned = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = re.sub(r"(?<!\w)\*+|\*+(?!\w)", "", cleaned)
    cleaned = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", "", cleaned)
    cleaned = cleaned.replace("…", "...").replace("—", ", ").replace("–", ", ")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _split_long_piece(piece: str, max_chars: int) -> list[str]:
    """Break an oversized sentence cleanly on clauses or word boundaries <= max_chars."""
    if len(piece) <= max_chars:
        return [piece]
    subparts = [s.strip() for s in re.split(r"(?<=[,;:|،؛—-])\s+", piece) if s.strip()]
    out: list[str] = []
    for sub in subparts:
        if len(sub) <= max_chars:
            out.append(sub)
        else:
            words = sub.split()
            cur = ""
            for w in words:
                candidate = f"{cur} {w}".strip() if cur else w
                if len(candidate) <= max_chars:
                    cur = candidate
                else:
                    if cur:
                        out.append(cur)
                    cur = w[:max_chars]
            if cur:
                out.append(cur)
    return out


def _detect_script_tag(text: str) -> str:
    if _ARABIC_RE.search(text):
        return "ar"
    if _HINDI_RE.search(text):
        return "hi"
    return "en"


def split_into_chunks(text: str, max_chars: int = 350) -> list[str]:
    """Split multi-paragraph text across English (.!?), Indic (।), and Arabic (؟) boundaries without mixing scripts."""
    chunks: list[str] = []
    paragraphs = [p.strip() for p in re.split(r"\r?\n+", text or "") if p.strip()]
    for para in paragraphs:
        raw_sents = [s.strip() for s in re.split(r"(?<=[.!?।؟])\s+", para) if s.strip()]
        units: list[str] = []
        for s in raw_sents:
            units.extend(_split_long_piece(s, max_chars))

        current = ""
        cur_tag = ""
        for u in units:
            u_tag = _detect_script_tag(u)
            candidate = f"{current} {u}".strip() if current else u
            if current and u_tag == cur_tag and len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = u
                cur_tag = u_tag
        if current:
            chunks.append(current)
    return chunks


def _resample_audio(arr: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or arr.size == 0:
        return arr.astype(np.float32, copy=False)
    ratio = dst_sr / float(src_sr)
    new_len = max(1, int(round(arr.shape[0] * ratio)))
    x_old = np.linspace(0.0, 1.0, num=arr.shape[0], endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
    return np.interp(x_new, x_old, arr).astype(np.float32)


def synthesize_espeak(text: str, voice_code: str = "ar", speed: float = 1.0, target_sr: int = 24000) -> np.ndarray:
    """Synthesize offline speech (e.g., Arabic) using bundled espeak-ng.dll."""
    import espeakng_loader

    dll_path = espeakng_loader.get_library_path()
    data_path = espeakng_loader.get_data_path()
    lib = ctypes.CDLL(dll_path)

    lib.espeak_Initialize.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    lib.espeak_Initialize.restype = ctypes.c_int
    sr = lib.espeak_Initialize(1, 500, data_path.encode("utf-8"), 0)
    if sr <= 0:
        raise RuntimeError("Failed to initialize offline espeak-ng engine.")

    buf: list[np.ndarray] = []
    callback_t = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)

    def _cb(wav_ptr, num_samples, _events):
        if num_samples > 0 and wav_ptr:
            arr = np.ctypeslib.as_array(wav_ptr, shape=(num_samples,))
            buf.append(arr.astype(np.float32) / 32768.0)
        return 0

    cb_ref = callback_t(_cb)
    lib.espeak_SetSynthCallback.argtypes = [callback_t]
    lib.espeak_SetSynthCallback(cb_ref)
    lib.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
    lib.espeak_SetVoiceByName(voice_code.encode("utf-8"))

    # espeakRATE = 1, default 175 wpm
    wpm = max(80, min(360, int(round(165 * speed))))
    lib.espeak_SetParameter.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lib.espeak_SetParameter(1, wpm, 0)

    lib.espeak_Synth.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_int,
        ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p,
    ]
    raw = text.encode("utf-8")
    rc = lib.espeak_Synth(raw, len(raw) + 1, 0, 0, 0, 1, None, None)
    lib.espeak_Synchronize()
    if rc != 0 or not buf:
        return np.zeros(0, dtype=np.float32)
    merged = np.concatenate(buf)
    return _resample_audio(merged, sr, target_sr)


def _normalize_chunk(arr: np.ndarray, sr: int, target_rms: float = 0.095) -> np.ndarray:
    audio = np.asarray(arr, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        return audio
    audio = audio - float(np.mean(audio))
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-5:
        return np.zeros(0, dtype=np.float32)
    active = audio[np.abs(audio) >= (peak * 0.08)]
    rms = float(np.sqrt(np.mean(active * active))) if active.size > 0 else float(np.sqrt(np.mean(audio * audio)))
    if rms > 1e-5:
        audio = audio * min(target_rms / rms, 4.5)
    max_amp = float(np.max(np.abs(audio)))
    if max_amp > 0.90:
        audio = np.tanh(audio / max_amp * 1.15) / np.tanh(1.15) * 0.90
    fade = min(int(sr * 0.008), audio.size // 4)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        audio[:fade] *= ramp
        audio[-fade:] *= ramp[::-1]
    return audio.astype(np.float32, copy=False)


def delegate_story_voice(text: str) -> None:
    """Delegate Bangla or expressive narration requests to Indic Parler-TTS."""
    if not os.path.exists(STORY_VOICE_PY) or not os.path.exists(STORY_VOICE_SCRIPT):
        raise RuntimeError("Storytelling Voice AI (story_voice_env / run_story_voice.py) not found.")
    fd, tmp_txt = tempfile.mkstemp(prefix="story_delegate_", suffix=".txt")
    try:
        os.close(fd)
        with open(tmp_txt, "w", encoding="utf-8") as f:
            f.write(text)
        res = subprocess.run([
            STORY_VOICE_PY, STORY_VOICE_SCRIPT,
            "--file", tmp_txt,
            "--mood", "Storyteller (Dynamic)",
            "--narrator", "Auto (Female Narrator)",
        ])
        if res.returncode != 0:
            raise SystemExit(res.returncode)
    finally:
        try:
            os.remove(tmp_txt)
        except OSError:
            pass


def _resolve_chunk_route(chunk: str, default_voice: str, default_lang: str) -> tuple[str, str, str]:
    """Return (engine, voice, lang) for a chunk across Arabic, Hindi, and English."""
    if _ARABIC_RE.search(chunk):
        return ("espeak", "ar", "ar")
    if _HINDI_RE.search(chunk):
        v = default_voice if default_voice in _HINDI_VOICES else "hf_alpha"
        return ("kokoro", v, "hi")
    lang = "en-gb" if (default_voice.startswith("b") and default_lang == "en-us") else default_lang
    v = "af_heart" if default_voice in _HINDI_VOICES else default_voice
    return ("kokoro", v, lang)


def synthesize_multilingual(chunks: list[str], voice: str, speed: float, lang: str) -> tuple[np.ndarray, int]:
    """Run offline synthesis chunk-by-chunk across English, Hindi, and Arabic."""
    ensure_kokoro_models()
    kokoro = Kokoro(MODEL_PATH, VOICES_PATH)

    print(f"Synthesizing {len(chunks)} chunk(s) at {speed:.2f}x speed...", flush=True)
    segments: list[np.ndarray] = []
    sample_rate = 24000
    for idx, chunk in enumerate(chunks, start=1):
        engine, c_voice, c_lang = _resolve_chunk_route(chunk, voice, lang)
        print(f"  [{idx}/{len(chunks)}] [{c_lang}] ({len(chunk)} chars): {chunk[:60]}{'...' if len(chunk) > 60 else ''}", flush=True)
        if engine == "espeak":
            samples = _normalize_chunk(
                synthesize_espeak(chunk, voice_code="ar", speed=speed, target_sr=sample_rate),
                sample_rate,
            )
            if samples.size > 0:
                segments.append(samples)
        else:
            samples, sr = kokoro.create(chunk, voice=c_voice, speed=speed, lang=c_lang)
            arr = np.asarray(samples, dtype=np.float32)
            if sr != sample_rate:
                arr = _resample_audio(arr, sr, sample_rate)
            arr = _normalize_chunk(arr, sample_rate)
            if arr.size > 0:
                segments.append(arr)
        if idx < len(chunks) and segments:
            segments.append(np.zeros(int(sample_rate * 0.15), dtype=np.float32))

    if not segments:
        raise RuntimeError("Synthesis produced empty audio.")
    combined = np.concatenate(segments) if len(segments) > 1 else segments[0]
    return combined, sample_rate


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate speech offline (Kokoro-ONNX & Bangla VITS-ONNX).")
    parser.add_argument("prompt", nargs="*", help="Dialogue text if --text/--file are omitted")
    parser.add_argument("--text", default="", help="Dialogue text to speak")
    parser.add_argument("--file", default="", help="Path to a UTF-8 .txt script file to speak")
    parser.add_argument("--voice", default="af_heart", help="Voice preset (use 'bn_female' for Bangla offline)")
    parser.add_argument("--speed", type=float, default=1.0, help="Speech speed")
    parser.add_argument("--lang", default="en-us", help="Language code for Kokoro")
    args = parser.parse_args()

    if args.file:
        if not os.path.exists(args.file):
            raise SystemExit(f"[Error] Script file not found: {args.file}")
        with open(args.file, "r", encoding="utf-8-sig", errors="replace") as f:
            text = f.read().strip()
    else:
        text = args.text.strip() or " ".join(args.prompt).strip()

    text = clean_tts_text(text)
    if not text:
        raise SystemExit('Usage: ai-voice "Dialogue text"  OR  ai-voice --file script.txt --voice af_heart')

    has_bangla = bool(_BANGLA_RE.search(text))
    use_bangla = args.voice.startswith("bn_") or has_bangla

    if use_bangla:
        delegate_story_voice(text)
        return

    chunks = split_into_chunks(text, max_chars=350)
    if not chunks:
        raise SystemExit("[Error] No speakable text found.")

    combined, sample_rate = synthesize_multilingual(chunks, voice=args.voice, speed=args.speed, lang=args.lang)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(OUTPUT_DIR, f"ai_voice_{ts}.wav")
    sf.write(out_path, combined, sample_rate)
    print(f"Saved voice WAV to: {out_path}", flush=True)


if __name__ == "__main__":
    main()
