"""Local Speech-to-Text (STT) & Audio Analysis via Gemma 4 E4B Audio or optional faster-whisper."""

from __future__ import annotations

import argparse
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)


def has_faster_whisper() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def transcribe_audio(
    audio_path: str,
    *,
    task: str = "transcribe",   # 'transcribe' | 'summarize' | 'analyze'
    language: str = "auto",
    backend: str = "auto",      # 'auto' | 'gemma' | 'faster_whisper'
) -> dict:
    """Transcribe or analyze an audio file locally without inventing unverified results."""
    if not audio_path or not os.path.isfile(audio_path):
        return {"ok": False, "backend": "", "text": "", "error": f"Audio file not found: {audio_path}"}

    use_fw = (backend == "faster_whisper") or (backend == "auto" and task == "transcribe" and has_faster_whisper())
    if use_fw:
        if not has_faster_whisper():
            return {
                "ok": False,
                "backend": "faster_whisper",
                "text": "",
                "error": "faster-whisper is not installed. Use Gemma Audio backend or install faster-whisper separately.",
            }
        try:
            from faster_whisper import WhisperModel
            model = WhisperModel("base", device="cpu", compute_type="int8")
            kw = {} if language == "auto" else {"language": language}
            segments, info = model.transcribe(audio_path, **kw)
            lines = [f"[{s.start:.1f}s -> {s.end:.1f}s] {s.text.strip()}" for s in segments]
            return {
                "ok": True,
                "backend": f"faster-whisper (base int8 CPU, lang={info.language})",
                "text": "\n".join(lines),
                "error": "",
            }
        except Exception as exc:
            return {"ok": False, "backend": "faster_whisper", "text": "", "error": str(exc)}

    # Default installed multimodal audio path: Gemma 4 E4B + mmproj via llama-cli
    try:
        import run_chat
        from core.inference_engine import find_matching_mmproj, get_engine

        chat_model = run_chat.find_chat_model("gemma")
        if not chat_model:
            return {"ok": False, "backend": "gemma", "text": "", "error": "Gemma multimodal model not found."}
        mm = find_matching_mmproj(chat_model)
        if not mm:
            return {"ok": False, "backend": "gemma", "text": "", "error": "Gemma audio/vision mmproj GGUF not found."}

        # Free VRAM before launching llama-cli multimodal audio pass
        get_engine().unload()
        if task == "analyze":
            prompt = "Listen carefully to this audio. Describe what you hear (speech, tone, background audio, language) and provide an accurate transcription."
        elif task == "summarize":
            prompt = "Listen to this audio, transcribe the key points, and summarize what was said."
        else:
            lang_hint = f" in {language}" if language and language != "auto" else ""
            prompt = f"Transcribe all spoken words in this audio accurately{lang_hint}."

        txt = run_chat.run_chat(
            chat_model,
            prompt,
            temp=0.1,
            system_prompt="You are an accurate offline audio transcriber and analyzer.",
            audio_path=audio_path,
            ctx_size=4096,
            max_tokens=1024,
        )
        return {"ok": bool(txt.strip()), "backend": "Gemma 4 E4B Multimodal Audio (Vulkan0)", "text": txt.strip(), "error": ""}
    except Exception as exc:
        return {"ok": False, "backend": "gemma", "text": "", "error": str(exc)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline Audio Transcription & Analysis")
    parser.add_argument("audio_path", help="Path to .wav/.mp3/.ogg/.flac/.m4a")
    parser.add_argument("--task", choices=["transcribe", "summarize", "analyze"], default="transcribe")
    parser.add_argument("--lang", default="auto")
    parser.add_argument("--backend", choices=["auto", "gemma", "faster_whisper"], default="auto")
    args = parser.parse_args()

    res = transcribe_audio(args.audio_path, task=args.task, language=args.lang, backend=args.backend)
    if not res["ok"]:
        print(f"[Error] {res['error']}")
        return 1
    print(f"[{res['backend']}]\n{res['text']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
