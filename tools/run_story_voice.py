"""Fluent local Bangla, English & Hindi Voice Studio (TinyTTS-Bengali ONNX + Kokoro-ONNX, 24 kHz)."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import os
import re
import sys
import time
import warnings

import numpy as np
import soundfile as sf

warnings.filterwarnings("ignore")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from fast_download import download_file

VOICE_MODEL_DIR = r"C:\AI_Toolkit\models\voice"
BN_MODEL_DIR = os.path.join(VOICE_MODEL_DIR, "indic_tiny_bengali")
BN_REPO_ID = "sulabhkatiyar/indic-tiny-tts-bengali"
KOKORO_MODEL_PATH = os.path.join(VOICE_MODEL_DIR, "kokoro-v1.0.int8.onnx")
KOKORO_VOICES_PATH = os.path.join(VOICE_MODEL_DIR, "voices-v1.0.bin")
KOKORO_MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx"
KOKORO_VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"
OUTPUT_DIR = os.environ.get("AI_OUTPUT_DIR") or r"C:\Users\User X\Downloads"
SAMPLE_RATE = 24000

_BANGLA_RE = re.compile(r"[\u0980-\u09FF]")
_HINDI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_ALPHA_RE = re.compile(r"[A-Za-z0-9\u0980-\u09FF\u0900-\u097F]")

# Narrator presets: (bangla_voice, english_kokoro_voice, hindi_kokoro_voice)
NARRATORS: dict[str, tuple[str, str, str]] = {
    "Auto (Female Narrator)": ("female", "af_heart", "hf_alpha"),
    "Auto (Male Narrator)": ("male", "am_michael", "hm_omega"),
    "Bangla Female (Natural)": ("female", "af_bella", "hf_beta"),
    "Bangla Male (Deep)": ("male", "am_adam", "hm_psi"),
    "English Female (Warm)": ("female", "af_heart", "hf_alpha"),
    "English Male (Presentation)": ("male", "bm_george", "hm_omega"),
    "Hindi Female (Clear)": ("female", "af_sarah", "hf_alpha"),
    "Hindi Male (Steady)": ("male", "am_onyx", "hm_omega"),
}

_LEGACY_NARRATORS: dict[str, str] = {
    "auto": "Auto (Female Narrator)",
    "auto (by language)": "Auto (Female Narrator)",
    "female": "Auto (Female Narrator)",
    "male": "Auto (Male Narrator)",
    "tapan": "Bangla Male (Deep)",
    "tapan (bangla male)": "Bangla Male (Deep)",
    "aditi": "Bangla Female (Natural)",
    "aditi (bangla female)": "Bangla Female (Natural)",
    "sita": "Bangla Female (Natural)",
    "sita (bangla female crisp)": "Bangla Female (Natural)",
    "rohit": "Hindi Male (Steady)",
    "rohit (hindi male)": "Hindi Male (Steady)",
    "aman": "Hindi Male (Steady)",
    "divya": "Hindi Female (Clear)",
    "divya (hindi female)": "Hindi Female (Clear)",
    "rani": "Hindi Female (Clear)",
}

# Fixed mood delivery presets: (speed_multiplier, pause_multiplier)
MOOD_PACING: dict[str, tuple[float, float]] = {
    "Storyteller (Warm)": (0.96, 1.05),
    "Storyteller (Suspense)": (0.90, 1.30),
    "Storyteller (Happy)": (1.04, 0.90),
    "Storyteller (Sad)": (0.89, 1.35),
    "Storyteller (Calm)": (0.94, 1.12),
}

_SUSPENSE_CUE_RE = re.compile(
    r"(?:\.{3}|…|\?|"
    r"ভয়|ভয়|অন্ধকার|রাত|নিঃশ্বাস|ফিসফিস|রহস্য|আতঙ্ক|ছায়া|ছায়া|মৃত্যু|রক্ত|ভূত|চিৎকার|শব্দ|কর্কশ|ঠান্ডা|হঠাৎ|"
    r"डर|अंधेरा|रात|सांस|फुसफुस|रहस्य|आतंक|साया|मौत|खून|भूत|चीख|आवाज|ठंडा|अचानक|"
    r"\b(?:dark|night|shadow|whisper|fear|horror|blood|dead|scream|cold|silence|creak|breath|ghost|mystery|suddenly)\b)",
    re.I,
)
_SAD_CUE_RE = re.compile(
    r"(?:কান্না|দুঃখ|কষ্ট|অশ্রু|বিদায়|বিদায়|একা|হারিয়ে|হারিয়ে|শোক|বেদনা|"
    r"रो|दुख|आंसू|अलविदा|अकेला|खो|शोक|दर्द|"
    r"\b(?:cry|tears|sorrow|grief|sad|lonely|alone|lost|goodbye|pain|weep|mourning)\b)",
    re.I,
)
_HAPPY_CUE_RE = re.compile(
    r"(?:!|হাসি|আনন্দ|খুশি|উৎসব|আলো|সুখ|ভালোবাসা|"
    r"हंसी|खुशी|आनंद|उत्सव|रोशनी|प्यार|"
    r"\b(?:laugh|smile|joy|happy|bright|celebrate|cheer|love|excited|wonderful)\b)",
    re.I,
)
_EXPLAIN_CUE_RE = re.compile(
    r"(?:কারণ|অর্থাৎ|উদাহরণস্বরূপ|প্রথমত|দ্বিতীয়ত|দ্বিতীয়ত|তৃতীয়ত|তৃতীয়ত|সংক্ষেপে|"
    r"क्योंकि|अर्थात|उदाहरण|सबसे पहले|"
    r"\b(?:first|second|third|therefore|because|for example|in summary|let's|today we|note that|chapter|slide)\b)",
    re.I,
)


@dataclass(frozen=True)
class DeliveryUnit:
    text: str
    kind: str          # narration | dialogue | beat | heading | list_item
    pause_after: float
    is_ellipsis: bool = False


def clean_tts_text(text: str) -> str:
    """Clean Markdown/artifacts while keeping paragraph breaks, quotes, and punctuation timing."""
    cleaned = (text or "").replace("\ufffd", "")
    cleaned = re.sub(r"[\u200b-\u200d\ufeff]", "", cleaned)
    cleaned = re.sub(r"```.*?```", " ", cleaned, flags=re.DOTALL)
    cleaned = re.sub(r"(?m)^\s{0,3}[-*_]{3,}\s*$", "", cleaned)
    cleaned = cleaned.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = re.sub(r"(?<!\w)\*+|\*+(?!\w)", "", cleaned)
    cleaned = re.sub(r"\[\d+(?:\s*,\s*\d+)*\]", "", cleaned)
    cleaned = cleaned.replace("…", "...")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\r\n?", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _split_mixed_phrase(text: str) -> list[str]:
    """Split bilingual parenthetical or colon phrases (e.g., 'গল্পের নাম: The Black Bargain') cleanly."""
    parts: list[str] = []
    # Split parenthetical pure-English phrases inside Bangla/Hindi text so each speaks in its native voice
    tokens = re.split(r"(\([^()\n]{2,}\))", text)
    for tok in tokens:
        t = tok.strip()
        if not t:
            continue
        inner = t[1:-1].strip() if (t.startswith("(") and t.endswith(")")) else t
        if ":" in inner and _BANGLA_RE.search(inner) and _LATIN_RE.search(inner):
            left, right = inner.split(":", 1)
            if left.strip():
                parts.append(left.strip())
            if right.strip():
                parts.append(right.strip())
        elif inner:
            parts.append(inner)
    return parts


def _split_long_clause(sentence: str, max_chars: int = 175) -> list[str]:
    if len(sentence) <= max_chars:
        return [sentence]
    subparts = [p.strip() for p in re.split(r"(?<=[,;:|])\s+", sentence) if p.strip()]
    out: list[str] = []
    cur = ""
    for sub in subparts:
        if len(sub) <= max_chars:
            cand = f"{cur} {sub}".strip() if cur else sub
            if len(cand) <= max_chars:
                cur = cand
            else:
                if cur:
                    out.append(cur)
                cur = sub
        else:
            if cur:
                out.append(cur)
                cur = ""
            buf = ""
            for w in sub.split():
                cand = f"{buf} {w}".strip() if buf else w
                if len(cand) <= max_chars:
                    buf = cand
                else:
                    if buf:
                        out.append(buf)
                    buf = w[:max_chars]
            if buf:
                out.append(buf)
    if cur:
        out.append(cur)
    return out


def _pause_for_end(segment: str, is_dialogue: bool = False) -> float:
    s = segment.rstrip()
    if s.endswith(("?", "!")):
        base = 0.58
    elif s.endswith(("।", ".")):
        base = 0.44
    elif s.endswith((",", ";", ":")):
        base = 0.24
    else:
        base = 0.36
    return max(base, 0.52) if is_dialogue else base


def parse_delivery_units(text: str) -> list[DeliveryUnit]:
    """Break stories, explanations, speeches, and presentations into human-paced delivery units."""
    units: list[DeliveryUnit] = []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]

    for p_idx, para in enumerate(paragraphs):
        raw_lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        for l_idx, raw_line in enumerate(raw_lines):
            is_heading = raw_line.startswith("#")
            is_list = bool(re.match(r"^(?:[-•*]|\d+[.)])\s+", raw_line))
            line = re.sub(r"^#{1,6}\s*", "", raw_line)
            line = re.sub(r"^(?:[-•*]|\d+[.)])\s+", "", line).strip()
            if not line:
                continue

            kind_default = "heading" if is_heading else ("list_item" if is_list else "narration")
            # Separate quoted dialogue from surrounding narration so each gets a human turn pause
            quote_parts = re.split(r'("[^"\n]{2,}")', line)
            line_units: list[DeliveryUnit] = []

            for qp in quote_parts:
                qp = qp.strip()
                if not qp:
                    continue
                is_dialogue = qp.startswith('"') and qp.endswith('"')
                inner = qp[1:-1].strip() if is_dialogue else qp
                if not inner:
                    continue

                for phrase in _split_mixed_phrase(inner):
                    # Split on suspense ellipses (...) and em-dashes (—) while keeping deliberate beats
                    beat_parts = re.split(r"\s*(?:\.\.\.|—|–)\s*", phrase)
                    for b_idx, bp in enumerate(beat_parts):
                        bp = bp.strip()
                        if not bp or not _ALPHA_RE.search(bp):
                            continue
                        is_mid_ellipsis = b_idx < len(beat_parts) - 1
                        sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", bp) if s.strip()]
                        for s_idx, sent in enumerate(sentences):
                            clauses = _split_long_clause(sent, max_chars=175)
                            for c_idx, cl in enumerate(clauses):
                                cl = cl.strip()
                                if not cl or not _ALPHA_RE.search(cl):
                                    continue
                                is_last_clause = c_idx == len(clauses) - 1
                                is_last_sent = s_idx == len(sentences) - 1
                                if not is_last_clause:
                                    pause = 0.22
                                elif is_last_sent and is_mid_ellipsis:
                                    pause = 0.36
                                else:
                                    pause = _pause_for_end(cl, is_dialogue=is_dialogue)
                                line_units.append(
                                    DeliveryUnit(
                                        text=cl,
                                        kind="dialogue" if is_dialogue else ("beat" if (is_last_sent and is_mid_ellipsis) else kind_default),
                                        pause_after=pause,
                                        is_ellipsis=bool(is_last_sent and is_mid_ellipsis),
                                    )
                                )

            if not line_units:
                continue

            # Upgrade pause at end of line/heading/bullet/paragraph like a human presenter
            is_last_line = l_idx == len(raw_lines) - 1
            is_last_para = p_idx == len(paragraphs) - 1
            last = line_units[-1]
            if is_last_para and is_last_line:
                end_pause = 0.0
            elif is_last_line:
                end_pause = max(last.pause_after, 0.82)
            elif is_heading or is_list:
                end_pause = max(last.pause_after, 0.58)
            else:
                end_pause = max(last.pause_after, 0.48)
            line_units[-1] = DeliveryUnit(
                text=last.text,
                kind=last.kind,
                pause_after=end_pause,
                is_ellipsis=last.is_ellipsis,
            )
            units.extend(line_units)

    return units


def resolve_narrator(narrator_arg: str, text: str) -> tuple[str, tuple[str, str, str]]:
    raw = (narrator_arg or "").strip()
    if raw in NARRATORS:
        return raw, NARRATORS[raw]
    mapped = _LEGACY_NARRATORS.get(raw.lower())
    if mapped:
        return mapped, NARRATORS[mapped]
    return "Auto (Female Narrator)", NARRATORS["Auto (Female Narrator)"]


def detect_unit_delivery(unit: DeliveryUnit, mood: str, base_speed: float) -> tuple[str, float, float]:
    """Return (tone_tag, effective_speed, pause_after_s) for a delivery unit."""
    if mood != "Storyteller (Dynamic)":
        spd_mul, pause_mul = MOOD_PACING.get(mood, (0.96, 1.05))
        tag = mood.replace("Storyteller (", "").rstrip(")").lower()
        return tag, max(0.70, min(1.45, base_speed * spd_mul)), unit.pause_after * pause_mul

    if unit.is_ellipsis or _SUSPENSE_CUE_RE.search(unit.text):
        return "suspense", max(0.70, min(1.40, base_speed * 0.91)), unit.pause_after * 1.25
    if _SAD_CUE_RE.search(unit.text):
        return "sad", max(0.70, min(1.40, base_speed * 0.89)), unit.pause_after * 1.30
    if _HAPPY_CUE_RE.search(unit.text):
        return "happy", max(0.75, min(1.45, base_speed * 1.04)), unit.pause_after * 0.88
    if unit.kind == "dialogue":
        return "dialogue", max(0.72, min(1.45, base_speed * 0.97)), unit.pause_after * 1.15
    if unit.kind in ("heading", "list_item") or _EXPLAIN_CUE_RE.search(unit.text):
        return "present", max(0.72, min(1.45, base_speed * 0.96)), unit.pause_after * 1.15
    return "warm", max(0.72, min(1.45, base_speed * 0.96)), unit.pause_after


def detect_unit_language(text: str) -> str:
    if _BANGLA_RE.search(text):
        return "bn"
    if _HINDI_RE.search(text):
        return "hi"
    return "en"


def trim_and_normalize(arr: np.ndarray, sr: int = SAMPLE_RATE, target_rms: float = 0.095) -> np.ndarray:
    """Trim dead edge silence and stabilize chunk loudness so human pauses & volume stay uniform."""
    audio = np.asarray(arr, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        return audio

    audio = audio - float(np.mean(audio))
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-4:
        return np.zeros(0, dtype=np.float32)

    # Trim dead leading/trailing air (>20ms pad preserved) so human pauses are exact
    thresh = max(0.004, peak * 0.025)
    idx = np.where(np.abs(audio) >= thresh)[0]
    if idx.size > 0:
        pad = int(sr * 0.02)
        start = max(0, int(idx[0]) - pad)
        end = min(audio.size, int(idx[-1]) + pad + 1)
        audio = audio[start:end]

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


def _load_bangla_engine():
    from huggingface_hub import snapshot_download

    if not os.path.exists(os.path.join(BN_MODEL_DIR, "onnx", "vocoder.onnx")):
        print("Downloading fast Bengali ONNX narrator (first time only, ~87 MB)...", flush=True)
        snapshot_download(
            BN_REPO_ID,
            local_dir=BN_MODEL_DIR,
            ignore_patterns=["*.safetensors", "assets/*", "samples/*"],
        )
    if BN_MODEL_DIR not in sys.path:
        sys.path.insert(0, BN_MODEL_DIR)
    from indic_tiny_tts import TinyTTSOnnx

    threads = max(1, min(6, os.cpu_count() or 6))
    tts = TinyTTSOnnx.from_pretrained(BN_MODEL_DIR, threads=threads)
    tts.n_timesteps = 8
    return tts


def _load_kokoro_engine():
    from kokoro_onnx import Kokoro

    os.makedirs(VOICE_MODEL_DIR, exist_ok=True)
    if not os.path.exists(KOKORO_MODEL_PATH):
        download_file(KOKORO_MODEL_URL, KOKORO_MODEL_PATH, workers=16, chunk_mb=1.0)
    if not os.path.exists(KOKORO_VOICES_PATH):
        download_file(KOKORO_VOICES_URL, KOKORO_VOICES_PATH, workers=16, chunk_mb=1.0)
    return Kokoro(KOKORO_MODEL_PATH, KOKORO_VOICES_PATH)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fluent Bangla, English & Hindi Voice Narrator (ONNX, 24 kHz).")
    parser.add_argument("prompt", nargs="*", help="Story, speech, or explanation text")
    parser.add_argument("--text", default="", help="Input text")
    parser.add_argument("--file", default="", help="UTF-8 .txt/.md script file")
    parser.add_argument("--mood", default="Storyteller (Dynamic)", help="Mood preset (Dynamic, Warm, Suspense, Happy, Sad, Calm)")
    parser.add_argument("--narrator", default="Auto (Female Narrator)", help="Locked narrator preset")
    parser.add_argument("--speed", type=float, default=1.0, help="Base speech speed (0.70 - 1.50)")
    parser.add_argument("--seed", type=int, default=0, help="Fixed seed for consistent Bangla voice")
    parser.add_argument("--style", default="", help="Unused compatibility flag")
    parser.add_argument("--device", default="cpu", help="Unused compatibility flag")
    args = parser.parse_args()

    if args.file and os.path.exists(args.file):
        with open(args.file, "r", encoding="utf-8-sig", errors="replace") as f:
            raw_text = f.read().strip()
    else:
        raw_text = args.text.strip() or " ".join(args.prompt).strip()

    cleaned = clean_tts_text(raw_text)
    if not cleaned:
        print('Usage: ai-story-voice --mood "Storyteller (Dynamic)" "অনেক দিন আগে..."')
        return 1

    units = parse_delivery_units(cleaned)
    if not units:
        print("[Error] No speakable text found.")
        return 1

    narrator_label, (bn_voice, en_voice, hi_voice) = resolve_narrator(args.narrator, cleaned)
    langs_needed = {detect_unit_language(u.text) for u in units}

    print(
        f"Fluent Voice Studio (24 kHz ONNX)  ·  Narrator: {narrator_label}  ·  Mood: {args.mood}",
        flush=True,
    )
    bn_tts = _load_bangla_engine() if "bn" in langs_needed else None
    kokoro = _load_kokoro_engine() if ("en" in langs_needed or "hi" in langs_needed) else None

    print(f"Delivering {len(units)} human-paced unit(s)...", flush=True)
    segments: list[np.ndarray] = []
    t_all = time.perf_counter()

    for idx, u in enumerate(units, 1):
        lang = detect_unit_language(u.text)
        tone_tag, eff_speed, pause_s = detect_unit_delivery(u, args.mood, float(args.speed))
        print(
            f"  [{idx}/{len(units)}] [{lang}/{tone_tag}] ({len(u.text)} chars): {u.text[:56]}{'...' if len(u.text) > 56 else ''}",
            flush=True,
        )
        if lang == "bn":
            assert bn_tts is not None
            wav = bn_tts.synthesize(u.text, voice=bn_voice, speed=eff_speed, seed=args.seed)
        elif lang == "hi":
            assert kokoro is not None
            wav, sr_k = kokoro.create(u.text, voice=hi_voice, speed=eff_speed, lang="hi")
            if sr_k != SAMPLE_RATE:
                x_old = np.linspace(0.0, 1.0, len(wav), endpoint=False)
                x_new = np.linspace(0.0, 1.0, max(1, int(round(len(wav) * SAMPLE_RATE / sr_k))), endpoint=False)
                wav = np.interp(x_new, x_old, wav)
        else:
            assert kokoro is not None
            en_lang = "en-gb" if en_voice.startswith("b") else "en-us"
            wav, sr_k = kokoro.create(u.text, voice=en_voice, speed=eff_speed, lang=en_lang)
            if sr_k != SAMPLE_RATE:
                x_old = np.linspace(0.0, 1.0, len(wav), endpoint=False)
                x_new = np.linspace(0.0, 1.0, max(1, int(round(len(wav) * SAMPLE_RATE / sr_k))), endpoint=False)
                wav = np.interp(x_new, x_old, wav)

        norm_wav = trim_and_normalize(wav, SAMPLE_RATE)
        if norm_wav.size > 0:
            segments.append(norm_wav)
            if pause_s > 0.0 and idx < len(units):
                segments.append(np.zeros(int(round(pause_s * SAMPLE_RATE)), dtype=np.float32))

    if not segments:
        print("[Error] Narration produced empty audio.")
        return 1

    combined = np.concatenate(segments) if len(segments) > 1 else segments[0]
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(OUTPUT_DIR, f"ai_story_voice_{ts}.wav")
    sf.write(out_path, combined, SAMPLE_RATE)
    dur_s = len(combined) / SAMPLE_RATE
    print(f"Generated {dur_s:.1f}s fluent audio in {time.perf_counter() - t_all:.1f}s", flush=True)
    print(f"Saved voice WAV to: {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
