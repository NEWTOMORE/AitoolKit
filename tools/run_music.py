"""Offline Multi-Track Music Studio (Instrumental + Optional Vocal/TTS Guide) & Honest Model Catalog."""

from __future__ import annotations

import argparse
from datetime import datetime
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np
import soundfile as sf

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

OUTPUT_DIR = os.environ.get("AI_OUTPUT_DIR") or r"C:\Users\User X\Downloads"
SAMPLE_RATE = 44100

STYLE_PRESETS: dict[str, dict] = {
    "Lo-Fi Chill": {"bpm": 82, "root": 220.0, "scale": [0, 3, 5, 7, 10, 12], "chords": [[0, 3, 7, 10], [5, 8, 12, 15], [3, 7, 10, 14], [7, 10, 14, 17]], "soft": True},
    "Cinematic Ambient": {"bpm": 74, "root": 196.0, "scale": [0, 2, 3, 7, 8, 12], "chords": [[0, 3, 7], [8, 12, 15], [5, 8, 12], [7, 10, 14]], "soft": True},
    "Upbeat Synth Pop": {"bpm": 118, "root": 261.63, "scale": [0, 2, 4, 7, 9, 12], "chords": [[0, 4, 7], [7, 11, 14], [9, 12, 16], [5, 9, 12]], "soft": False},
    "Dark Suspense": {"bpm": 92, "root": 164.81, "scale": [0, 1, 3, 6, 7, 10], "chords": [[0, 3, 6], [1, 5, 8], [6, 9, 12], [0, 3, 7]], "soft": True},
    "Acoustic Folk / Warm": {"bpm": 96, "root": 246.94, "scale": [0, 2, 4, 7, 9, 12], "chords": [[0, 4, 7], [5, 9, 12], [0, 4, 7], [7, 11, 14]], "soft": True},
}


def _midi_ratio(semi: float) -> float:
    return 2.0 ** (semi / 12.0)


def _adsr(length: int, sr: int, attack: float = 0.02, decay: float = 0.12, sustain: float = 0.65, release: float = 0.18) -> np.ndarray:
    if length <= 0:
        return np.zeros(0, dtype=np.float32)
    a = min(length, max(1, int(attack * sr)))
    d = min(max(0, length - a), max(1, int(decay * sr)))
    r = min(max(0, length - a - d), max(1, int(release * sr)))
    s = max(0, length - a - d - r)
    env = np.concatenate([
        np.linspace(0.0, 1.0, a, dtype=np.float32),
        np.linspace(1.0, sustain, d, dtype=np.float32) if d else np.zeros(0, dtype=np.float32),
        np.full(s, sustain, dtype=np.float32) if s else np.zeros(0, dtype=np.float32),
        np.linspace(sustain, 0.0, r, dtype=np.float32) if r else np.zeros(0, dtype=np.float32),
    ])
    if len(env) < length:
        env = np.pad(env, (0, length - len(env)))
    return env[:length]


def _synth_voice_wave(freq: float, length: int, sr: int, soft: bool = True) -> np.ndarray:
    t = np.arange(length, dtype=np.float32) / sr
    if soft:
        w = 0.65 * np.sin(2 * np.pi * freq * t) + 0.25 * np.sin(4 * np.pi * freq * t) + 0.10 * np.sin(6 * np.pi * freq * t)
    else:
        w = 0.55 * np.sin(2 * np.pi * freq * t) + 0.30 * np.tanh(1.8 * np.sin(2 * np.pi * freq * 2.0 * t)) + 0.15 * np.sin(6 * np.pi * freq * t)
    return w.astype(np.float32)


def generate_instrumental(
    *,
    style: str = "Lo-Fi Chill",
    duration_s: float = 16.0,
    bpm: int | None = None,
    seed: int = 42,
    include_drums: bool = True,
) -> tuple[np.ndarray, int]:
    """Synthesize a clean multi-track stereo instrumental (chords, bass, melody, drums, stereo delay)."""
    preset = STYLE_PRESETS.get(style, STYLE_PRESETS["Lo-Fi Chill"])
    tempo = int(bpm or preset["bpm"])
    root = float(preset["root"])
    scale = list(preset["scale"])
    chords = list(preset["chords"])
    soft = bool(preset["soft"])

    rng = np.random.default_rng(int(seed))
    sr = SAMPLE_RATE
    total_samples = int(max(4.0, min(120.0, float(duration_s))) * sr)
    beat_s = 60.0 / max(50, min(180, tempo))
    bar_s = beat_s * 4.0
    bar_len = int(bar_s * sr)

    left = np.zeros(total_samples, dtype=np.float32)
    right = np.zeros(total_samples, dtype=np.float32)

    # 1. Chord Pad + Bassline per bar
    pos = 0
    bar_idx = 0
    while pos < total_samples:
        seg_len = min(bar_len, total_samples - pos)
        chord = chords[bar_idx % len(chords)]
        pad = np.zeros(seg_len, dtype=np.float32)
        for semi in chord:
            f = root * _midi_ratio(semi)
            pad += _synth_voice_wave(f, seg_len, sr, soft=True) * (0.16 / len(chord))
        pad *= _adsr(seg_len, sr, attack=0.14, decay=0.25, sustain=0.72, release=0.30)

        # Warm bass an octave below root of chord
        bass_f = root * 0.5 * _midi_ratio(chord[0])
        bass = _synth_voice_wave(bass_f, seg_len, sr, soft=True) * 0.22
        bass *= _adsr(seg_len, sr, attack=0.02, decay=0.18, sustain=0.6, release=0.15)

        left[pos:pos + seg_len] += pad * 0.92 + bass
        right[pos:pos + seg_len] += pad * 1.05 + bass
        pos += bar_len
        bar_idx += 1

    # 2. Melodic Arpeggio / Lead
    step_s = beat_s * 0.5  # eighth-note steps
    step_len = int(step_s * sr)
    pos = 0
    step_idx = 0
    while pos < total_samples:
        if rng.random() > 0.22:
            note_semi = scale[int(rng.integers(0, len(scale)))] + 12
            note_dur = step_len * (2 if rng.random() < 0.35 else 1)
            seg_len = min(note_dur, total_samples - pos)
            f = root * _midi_ratio(note_semi)
            lead = _synth_voice_wave(f, seg_len, sr, soft=soft) * 0.14
            lead *= _adsr(seg_len, sr, attack=0.015, decay=0.10, sustain=0.45, release=0.14)
            pan = 0.35 + 0.3 * ((step_idx % 4) / 3.0)
            left[pos:pos + seg_len] += lead * (1.0 - pan * 0.5)
            right[pos:pos + seg_len] += lead * (0.5 + pan * 0.5)
        pos += step_len
        step_idx += 1

    # 3. Percussion (Kick, Snare, Hi-Hat)
    if include_drums:
        sub_len = int((beat_s * 0.5) * sr)
        t_kick = np.arange(min(int(0.18 * sr), sub_len), dtype=np.float32) / sr
        kick_freq = 120.0 * np.exp(-t_kick * 26.0) + 46.0
        kick = (np.sin(2 * np.pi * kick_freq * t_kick) * np.exp(-t_kick * 14.0) * 0.38).astype(np.float32)

        t_hat = np.arange(min(int(0.06 * sr), sub_len), dtype=np.float32) / sr
        hat = (rng.normal(0.0, 1.0, len(t_hat)).astype(np.float32) * np.exp(-t_hat * 55.0) * 0.07)

        t_snr = np.arange(min(int(0.14 * sr), sub_len), dtype=np.float32) / sr
        snare = (
            (rng.normal(0.0, 1.0, len(t_snr)).astype(np.float32) * 0.7 + np.sin(2 * np.pi * 185 * t_snr) * 0.3)
            * np.exp(-t_snr * 22.0) * 0.18
        ).astype(np.float32)

        pos = 0
        eighth = 0
        while pos < total_samples:
            beat_in_bar = eighth % 8
            if beat_in_bar in (0, 3, 4):
                klen = min(len(kick), total_samples - pos)
                left[pos:pos + klen] += kick[:klen]
                right[pos:pos + klen] += kick[:klen]
            if beat_in_bar in (2, 6):
                slen = min(len(snare), total_samples - pos)
                left[pos:pos + slen] += snare[:slen]
                right[pos:pos + slen] += snare[:slen]
            hlen = min(len(hat), total_samples - pos)
            left[pos:pos + hlen] += hat[:hlen] * 0.9
            right[pos:pos + hlen] += hat[:hlen] * 1.1
            pos += sub_len
            eighth += 1

    # 4. Subtle stereo slapback ambience + soft limiter
    delay_samples = int(0.24 * sr)
    if delay_samples < total_samples:
        left[delay_samples:] += right[:-delay_samples] * 0.16
        right[delay_samples:] += left[:-delay_samples] * 0.16

    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo)))
    if peak > 0.88:
        stereo = np.tanh(stereo / peak * 1.1) / np.tanh(1.1) * 0.88
    return stereo.astype(np.float32), sr


def _synthesize_vocal_overlay(lyrics: str, voice: str = "af_heart") -> tuple[np.ndarray, int] | None:
    """Use existing local Kokoro/Bangla TTS to render an optional spoken/lyric vocal guide track."""
    clean = (lyrics or "").strip()
    if not clean:
        return None
    tmp_dir = tempfile.mkdtemp(prefix="music_vox_")
    env = os.environ.copy()
    env["AI_OUTPUT_DIR"] = tmp_dir
    script = os.path.join(TOOLS_DIR, "run_story_voice.py" if any("\u0980" <= c <= "\u09ff" for c in clean) else "run_voice.py")
    cmd = [sys.executable, script, "--text", clean]
    if "run_voice.py" in script:
        cmd.extend(["--voice", voice])
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    if res.returncode != 0:
        return None
    wavs = [os.path.join(tmp_dir, fn) for fn in os.listdir(tmp_dir) if fn.lower().endswith(".wav")]
    if not wavs:
        return None
    data, sr = sf.read(wavs[0], dtype="float32")
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    return data.astype(np.float32), int(sr)


def produce_music_track(
    *,
    prompt: str = "",
    style: str = "Lo-Fi Chill",
    duration_s: float = 16.0,
    bpm: int | None = None,
    lyrics: str = "",
    voice: str = "af_heart",
    seed: int = 42,
    out_dir: str = "",
) -> dict:
    """Create a complete stereo WAV track (instrumental + optional vocal overlay) locally."""
    target_dir = out_dir or os.environ.get("AI_OUTPUT_DIR") or OUTPUT_DIR
    os.makedirs(target_dir, exist_ok=True)

    # Infer style from prompt if style was left default
    low_p = (prompt or "").lower()
    chosen_style = style
    if "suspense" in low_p or "horror" in low_p or "dark" in low_p:
        chosen_style = "Dark Suspense"
    elif "pop" in low_p or "upbeat" in low_p or "happy" in low_p:
        chosen_style = "Upbeat Synth Pop"
    elif "cinematic" in low_p or "epic" in low_p or "ambient" in low_p:
        chosen_style = "Cinematic Ambient"
    elif "acoustic" in low_p or "folk" in low_p or "warm" in low_p:
        chosen_style = "Acoustic Folk / Warm"

    vox = _synthesize_vocal_overlay(lyrics, voice=voice) if lyrics.strip() else None
    eff_dur = float(duration_s)
    if vox is not None:
        v_data, v_sr = vox
        v_dur = len(v_data) / float(v_sr)
        eff_dur = max(eff_dur, v_dur + 2.5)

    stereo, sr = generate_instrumental(style=chosen_style, duration_s=eff_dur, bpm=bpm, seed=seed)
    has_vocals = False
    if vox is not None:
        v_data, v_sr = vox
        if v_sr != sr:
            x_old = np.linspace(0.0, 1.0, len(v_data), endpoint=False)
            x_new = np.linspace(0.0, 1.0, max(1, int(round(len(v_data) * sr / v_sr))), endpoint=False)
            v_data = np.interp(x_new, x_old, v_data).astype(np.float32)
        start = min(len(stereo) - 1, int(1.0 * sr))
        end = min(len(stereo), start + len(v_data))
        seg = v_data[: max(0, end - start)]
        if seg.size > 0:
            # Subtle ducking of backing instrumental while vocal plays
            stereo[start:start + len(seg), 0] = stereo[start:start + len(seg), 0] * 0.58 + seg * 0.85
            stereo[start:start + len(seg), 1] = stereo[start:start + len(seg), 1] * 0.58 + seg * 0.85
            has_vocals = True

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(target_dir, f"ai_music_{ts}.wav")
    sf.write(out_path, stereo, sr)
    return {
        "ok": True,
        "path": out_path,
        "style": chosen_style,
        "duration_s": round(len(stereo) / float(sr), 2),
        "sample_rate": sr,
        "has_vocals": has_vocals,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline Multi-Track Music & Vocal-Guide Generator")
    parser.add_argument("prompt", nargs="*", help="Mood or music prompt")
    parser.add_argument("--style", default="Lo-Fi Chill", choices=list(STYLE_PRESETS.keys()))
    parser.add_argument("--duration", type=float, default=16.0)
    parser.add_argument("--bpm", type=int, default=0)
    parser.add_argument("--lyrics", default="")
    parser.add_argument("--voice", default="af_heart")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    res = produce_music_track(
        prompt=" ".join(args.prompt),
        style=args.style,
        duration_s=args.duration,
        bpm=args.bpm or None,
        lyrics=args.lyrics,
        voice=args.voice,
        seed=args.seed,
    )
    print(f"Generated {res['style']} track ({res['duration_s']}s, vocals={res['has_vocals']})")
    print(f"Saved music WAV to: {res['path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
