"""Multi-turn local Vulkan multimodal chat runner with intelligence, context, memory & streaming harness."""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from core.context_manager import build_incremental_summary, resolve_context
from core.inference_engine import (
    LLAMA_CLI_EXE,
    find_matching_mmproj,
    run_chat_cli_fallback,
    stream_chat_via_server_url,
)
from core.instructions import GLOBAL_SYSTEM_INSTRUCTIONS
from core.paths import OLLAMA_MODEL_DIR as MODEL_DIR
from core.prompt_engine import build_turn_prompts
from memory.conversation_store import (
    append_message,
    get_active_state,
    get_conversation,
    get_messages,
    update_active_state,
)
from memory.memory_manager import extract_and_store, get_project_continuity, retrieve_relevant
from memory.memory_storage import add_or_update_memory
from orchestrator.tool_registry import execute_tool, parse_tool_calls
from research.live_info import (
    extract_weather_location,
    fetch_weather,
    get_local_datetime_summary,
    needs_time_context,
    needs_weather,
)
from research.source_filter import detect_source_notes
from storage.storage_manager import check_storage_budget, ensure_storage_layout, load_settings
from verification.verifier import (
    check_python_syntax,
    evaluate_math_prompt,
    strip_inline_citations_prose_only,
    verify_citations,
)

LLAMA_EXE = LLAMA_CLI_EXE
DEFAULT_SYSTEM_PROMPT = GLOBAL_SYSTEM_INSTRUCTIONS


def find_chat_model(preferred: str = "") -> str | None:
    """Return preferred GGUF or Gemma/Heretic GGUF for general chat (excluding mmproj files)."""
    if preferred and os.path.exists(preferred):
        return preferred
    models = [
        m for m in glob.glob(os.path.join(MODEL_DIR, "*.gguf"))
        if "mmproj" not in os.path.basename(m).lower()
    ]
    if not models:
        return None
    if preferred:
        by_name = [m for m in models if preferred.lower() in os.path.basename(m).lower()]
        if by_name:
            return by_name[0]
    heretic = [
        m for m in models
        if "heretic" in os.path.basename(m).lower() or "gemma" in os.path.basename(m).lower()
    ]
    pool = heretic if heretic else models
    pool.sort(key=os.path.getsize, reverse=True)
    return pool[0]


def find_mmproj_model(model_path: str = "") -> str | None:
    """Return family-matching multimodal projector GGUF if installed."""
    if model_path:
        m = find_matching_mmproj(model_path)
        return m or None
    mmprojs = glob.glob(os.path.join(MODEL_DIR, "*mmproj*.gguf"))
    if not mmprojs:
        return None
    mmprojs.sort(key=os.path.getsize, reverse=True)
    return mmprojs[0]


def run_chat(
    model: str,
    prompt_text: str,
    temp: float = 0.7,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    image_path: str = "",
    audio_path: str = "",
    ctx_size: int = 4096,
    max_tokens: int = 1536,
    top_p: float = 0.9,
    top_k: int = 40,
    repeat_penalty: float = 1.15,
    seed: int = -1,
    gpu_layers: int = 99,
    threads: int = 6,
    reasoning: str = "off",
) -> str:
    """Run one chat turn via llama-cli.exe fallback (preserving backwards-compatible signature)."""
    return run_chat_cli_fallback(
        model,
        prompt_text,
        temp=temp,
        top_p=top_p,
        top_k=top_k,
        repeat_penalty=repeat_penalty,
        seed=seed,
        system_prompt=system_prompt,
        image_path=image_path,
        audio_path=audio_path,
        ctx_size=ctx_size,
        max_tokens=max_tokens,
        gpu_layers=gpu_layers,
        threads=threads,
        reasoning=reasoning,
    )


def _extract_history_and_latest(raw_prompt: str) -> tuple[list[dict], str]:
    marker = "Latest message from user:\n"
    if marker not in raw_prompt:
        return [], raw_prompt
    head, latest = raw_prompt.rsplit(marker, 1)
    history: list[dict] = []
    for chunk in head.split("\n\n"):
        c = chunk.strip()
        if c.startswith("[You]:"):
            history.append({"role": "user", "content": c[6:].strip()})
        elif c.startswith("[User]:"):
            history.append({"role": "user", "content": c[7:].strip()})
        elif c.startswith("[AI]:"):
            history.append({"role": "assistant", "content": c[5:].strip()})
        elif c.startswith("[Assistant]:"):
            history.append({"role": "assistant", "content": c[12:].strip()})
    return history, latest.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run local Vulkan/CPU multimodal chat turn with full harness.")
    parser.add_argument("prompt", nargs="*", help="Prompt text if --prompt-file is omitted")
    parser.add_argument("--prompt-file", default="", help="UTF-8 file containing prompt")
    parser.add_argument("--image", default="", help="Optional image path for multimodal vision")
    parser.add_argument("--audio", default="", help="Optional audio path for multimodal listening")
    parser.add_argument("--temp", type=float, default=None, help="Sampling temperature")
    parser.add_argument("--top-p", type=float, default=None, help="Top-P nucleus sampling")
    parser.add_argument("--top-k", type=int, default=None, help="Top-K sampling")
    parser.add_argument("--repeat-penalty", type=float, default=None, help="Repetition penalty")
    parser.add_argument("--seed", type=int, default=None, help="RNG seed (-1 for random)")
    parser.add_argument("--ctx-size", type=int, default=0, help="Context size override")
    parser.add_argument("--max-tokens", type=int, default=0, help="Max output tokens override")
    parser.add_argument("--gpu-layers", type=int, default=None, help="GPU layers (0 for CPU-only, 99 for Vulkan0)")
    parser.add_argument("--threads", type=int, default=0, help="CPU threads")
    parser.add_argument("--system", default="", help="Optional system prompt override")
    parser.add_argument("--behavior-preset", default="", help="Behavior preset name")
    parser.add_argument("--web", choices=["auto", "off", "force", "always"], default="auto")
    parser.add_argument("--force-web", action="store_true", help="Force web search for this message")
    parser.add_argument("--max-images", type=int, default=None, help="Max web images to attach")
    parser.add_argument("--disable-images", action="store_true", help="Disable web image retrieval")
    parser.add_argument("--query", default="", help="Latest user message")
    parser.add_argument("--project-dir", default="", help="Active project folder")
    parser.add_argument("--conversation-id", default="", help="Persistent SQLite conversation ID")
    parser.add_argument("--model", default="", help="Preferred model filename/path")
    parser.add_argument("--computer-context-file", default="", help="Verified local computer operation result file")
    parser.add_argument("--skip-user-save", action="store_true", help="User message already saved by GUI")
    parser.add_argument("--temporary", action="store_true", help="Temporary privacy chat (no DB or memory persistence)")
    parser.add_argument("--no-memory", action="store_true", help="Disable persistent memory for this turn")
    parser.add_argument("--reasoning", choices=["off", "auto", "on"], default="off")
    parser.add_argument("--server-url", default="", help="Optional running llama-server.exe base URL")
    parser.add_argument("--stream-json", action="store_true", help="Emit [TokenJSON: ...] lines for real-time GUI streaming")
    args = parser.parse_args()

    if args.prompt_file:
        if not os.path.exists(args.prompt_file):
            print(f"[Error] Prompt file not found: {args.prompt_file}")
            return 1
        with open(args.prompt_file, "r", encoding="utf-8-sig", errors="replace") as f:
            raw_prompt = f.read().strip()
    else:
        raw_prompt = " ".join(args.prompt).strip()

    if not raw_prompt:
        print('Usage: run_chat.py --prompt-file chat.txt  OR  run_chat.py "Hello"')
        return 1

    model = find_chat_model(args.model.strip())
    if not model:
        print(f"[No model found] Place a GGUF model in {MODEL_DIR}")
        return 1

    paths = ensure_storage_layout(model)
    settings = load_settings(model)

    temp = float(args.temp if args.temp is not None else settings.get("temperature", 0.7))
    top_p = float(args.top_p if args.top_p is not None else settings.get("top_p", 0.9))
    top_k = int(args.top_k if args.top_k is not None else settings.get("top_k", 40))
    repeat_penalty = float(args.repeat_penalty if args.repeat_penalty is not None else settings.get("repeat_penalty", 1.15))
    seed = int(args.seed if args.seed is not None else settings.get("seed", -1))
    gpu_layers = int(args.gpu_layers if args.gpu_layers is not None else settings.get("gpu_layers", 99))
    threads = int(args.threads or settings.get("cpu_threads", 6))
    ctx_override = int(args.ctx_size or settings.get("ctx_size", 0))
    max_out_override = int(args.max_tokens or settings.get("max_output_tokens", 0))
    behavior_preset = args.behavior_preset or str(settings.get("behavior_preset") or "Standard Assistant")
    memory_enabled = bool(settings.get("memory_enabled", True)) and not args.temporary and not args.no_memory

    parsed_hist, latest_user = _extract_history_and_latest(raw_prompt)
    user_query = args.query.strip() or latest_user
    project_dir = args.project_dir.strip()
    conv_id = "" if args.temporary else args.conversation_id.strip()

    active_state: dict = {}
    rolling_summary = ""
    summary_msg_count = 0
    history_msgs = parsed_hist
    if conv_id:
        conv_row = get_conversation(conv_id)
        if conv_row:
            active_state = get_active_state(conv_id)
            rolling_summary = conv_row.get("rolling_summary") or ""
            summary_msg_count = int(conv_row.get("summary_msg_count") or 0)
            db_msgs = get_messages(conv_id, limit=24)
            if args.skip_user_save and db_msgs and db_msgs[-1]["role"] == "user":
                history_msgs = db_msgs[:-1]
            else:
                history_msgs = db_msgs

    if memory_enabled:
        add_or_update_memory(
            "user_info",
            "User PC specs: AMD Ryzen 5 5500 CPU, Intel Arc A580 8GB GPU, 16GB DDR4 RAM, 512GB NVMe SSD, Windows 11.",
            topic_key="pc_hardware_specs",
            source_type="user_provided",
            importance=9,
        )

    ctx_state = resolve_context(
        user_query,
        history_msgs,
        active_state,
        active_project=project_dir,
        selected_model=os.path.basename(model),
    )
    resolved_query = ctx_state.get("resolved_query") or user_query
    if ctx_state.get("is_followup"):
        print(f"[Activity: Resolved follow-up -> {resolved_query[:70]}]", flush=True)
    elif ctx_state.get("topic_shifted"):
        print("[Activity: Detected new topic]", flush=True)

    memories: list[dict] = []
    project_ctx = ""
    if memory_enabled:
        memories = retrieve_relevant(resolved_query, project_dir=project_dir, limit=6)
        project_ctx = get_project_continuity(project_dir) if project_dir else ""
        if memories or project_ctx:
            print(f"[Activity: Retrieved {len(memories)} memory item(s)]", flush=True)

    verified_math = evaluate_math_prompt(user_query)
    if verified_math:
        print("[Activity: Verified math via deterministic calculator]", flush=True)

    tool_blocks: list[str] = []
    if args.computer_context_file and os.path.exists(args.computer_context_file):
        with open(args.computer_context_file, "r", encoding="utf-8-sig", errors="replace") as cf:
            cc_txt = cf.read().strip()
        if cc_txt:
            tool_blocks.append(cc_txt)

    if needs_time_context(user_query) or needs_weather(user_query):
        tool_blocks.append(get_local_datetime_summary())
        print("[Activity: Checked local system date & time]", flush=True)

    web_sources: list[dict] = []
    web_images: list[str] = []
    web_ctx = ""
    web_notes = ""
    offline_notice = ""
    has_private_att = bool(args.image or args.audio or "Attached " in latest_user)

    if needs_weather(user_query):
        wx_loc = extract_weather_location(user_query, settings.get("weather_location", ""))
        if not wx_loc:
            tool_blocks.append(
                "Weather location notice: No default weather city is configured in Settings and none was named. "
                "Ask the user one short question for their city/location (never guess or invent weather)."
            )
        else:
            print(f"[Activity: Fetching live weather for {wx_loc}...]", flush=True)
            wx = fetch_weather(wx_loc)
            if wx["ok"]:
                tool_blocks.append(wx["summary"])
                web_sources.append({"title": f"Open-Meteo Weather: {wx['location']}", "url": wx["source_url"]})
            else:
                tool_blocks.append(f"Weather unavailable: {wx['error']}")
    else:
        import web_search
        web_mode = "always" if args.web in ("force", "always") else args.web
        should_search = web_search.should_search_web(
            user_query,
            resolved_query,
            mode=web_mode,
            has_private_attachment=has_private_att,
            manual_force=args.force_web,
        )
        if should_search:
            try:
                max_imgs = int(args.max_images if args.max_images is not None else settings.get("image_search_count", 1))
                img_enabled = bool(settings.get("image_search_enabled", True)) and not args.disable_images
                deadline_s = float(settings.get("web_timeout_s") or 6.5)
                page_to = float(settings.get("web_page_timeout_s") or 3.5)
                max_src = int(settings.get("web_max_sources") or 5)
                max_kb = int(settings.get("web_max_download_kb") or 350)
                allowed_d = list(settings.get("web_allowed_domains") or [])
                restricted_d = list(settings.get("web_restricted_domains") or [])

                print(f"[Activity: Researching '{resolved_query[:50]}'...]", flush=True)
                g = web_search.gather(
                    resolved_query,
                    max_results=max_src,
                    max_images=max_imgs,
                    deadline=deadline_s,
                    page_timeout_s=page_to,
                    max_download_kb=max_kb,
                    allowed_domains=allowed_d,
                    restricted_domains=restricted_d,
                    image_search_enabled=img_enabled,
                    has_attachment=has_private_att,
                )
                if not g["online"]:
                    offline_notice = g.get("offline_notice") or web_search.OFFLINE_NOTICE_TEXT
                    print("[Activity: Offline — answering with local knowledge & memory]", flush=True)
                else:
                    web_sources = g["results"]
                    web_images = g["images"]
                    web_notes = g.get("notes") or detect_source_notes(web_sources)
                    web_ctx = web_search.format_context(web_sources)
                    print(
                        f"[Activity: Kept {len(web_sources)} credible source(s), {len(web_images)} photo(s)]",
                        flush=True,
                    )
            except Exception as exc:
                print(f"[Activity: Web skipped ({exc.__class__.__name__})]", flush=True)

    system_prompt, built_prompt, task_type, diag = build_turn_prompts(
        latest_user,
        model_name=os.path.basename(model),
        model_path=model,
        history=history_msgs,
        active_state=ctx_state,
        rolling_summary=rolling_summary,
        memories=memories,
        project_context=project_ctx,
        verified_math=verified_math,
        tool_results_text="\n\n".join(tool_blocks),
        web_context=web_ctx,
        has_attachment=has_private_att,
        has_image=bool(args.image),
        custom_system=args.system,
        behavior_preset=behavior_preset,
        resolved_query=resolved_query,
        ctx_size=ctx_override,
        max_output_tokens=max_out_override,
        offline_notice=offline_notice,
        web_notes=web_notes,
    )
    diag["web_query"] = resolved_query if web_sources else ""
    diag["web_sources"] = [{"title": s.get("title", ""), "url": s.get("url", "")} for s in web_sources]
    print(
        f"[Activity: Task routed -> {task_type} | Context {diag['total_prompt_tokens']}/{diag['context_window']} tok ({diag['usage_pct']}%)]",
        flush=True,
    )
    if diag.get("trimmed_notice"):
        print(f"[Activity: {diag['trimmed_notice']}]", flush=True)

    # Persist lightweight diagnostics snapshot (excluding verbose chat_messages array)
    try:
        diag_save = {k: v for k, v in diag.items() if k != "chat_messages"}
        diag_path = os.path.join(paths["config"], "last_diagnostics.json")
        with open(diag_path, "w", encoding="utf-8") as df:
            json.dump(diag_save, df, indent=2, ensure_ascii=False)
    except Exception:
        pass

    metrics: dict = {}
    if args.server_url.strip() and not args.audio.strip():
        reply_acc = ""
        for ev in stream_chat_via_server_url(
            args.server_url.strip(),
            diag["chat_messages"],
            temperature=temp,
            top_p=top_p,
            top_k=top_k,
            repeat_penalty=repeat_penalty,
            max_tokens=diag["max_output_tokens"],
            seed=seed,
            image_path=args.image.strip(),
        ):
            if ev["type"] == "token" and args.stream_json:
                print(f"[TokenJSON: {json.dumps(ev['text'], ensure_ascii=False)}]", flush=True)
            elif ev["type"] == "done":
                reply_acc = ev.get("text") or ""
                metrics = ev.get("metrics") or {}
        reply = reply_acc
    else:
        if not os.path.exists(LLAMA_EXE):
            print(f"[Error] llama-cli.exe not found at {LLAMA_EXE}")
            return 1
        reply = run_chat(
            model,
            built_prompt,
            temp=temp,
            top_p=top_p,
            top_k=top_k,
            repeat_penalty=repeat_penalty,
            seed=seed,
            system_prompt=system_prompt,
            image_path=args.image.strip(),
            audio_path=args.audio.strip(),
            ctx_size=diag["context_window"],
            max_tokens=diag["max_output_tokens"],
            gpu_layers=gpu_layers,
            threads=threads,
            reasoning=args.reasoning,
        )

    tool_calls = parse_tool_calls(reply)
    if tool_calls:
        tool_outputs: list[str] = []
        for tc in tool_calls[:2]:
            res = execute_tool(
                tc["tool"],
                tc["args"],
                workspace_dir=project_dir,
                internet_enabled=(args.web != "off"),
                conversation_id=conv_id,
            )
            print(f"[Activity: Executed tool {tc['tool']} -> ok={res['ok']}]", flush=True)
            tool_outputs.append(f"Tool {tc['tool']}: {json.dumps(res, ensure_ascii=False)}")
        if tool_outputs:
            _, built2, _, diag2 = build_turn_prompts(
                latest_user,
                model_name=os.path.basename(model),
                model_path=model,
                history=history_msgs,
                active_state=ctx_state,
                memories=memories,
                verified_math=verified_math,
                tool_results_text="\n".join(tool_outputs),
                web_context=web_ctx,
                resolved_query=resolved_query,
                ctx_size=ctx_override,
                max_output_tokens=max_out_override,
                behavior_preset=behavior_preset,
            )
            if args.server_url.strip() and not args.audio.strip():
                for ev in stream_chat_via_server_url(
                    args.server_url.strip(),
                    diag2["chat_messages"],
                    temperature=temp,
                    top_p=top_p,
                    top_k=top_k,
                    repeat_penalty=repeat_penalty,
                    max_tokens=diag2["max_output_tokens"],
                    seed=seed,
                ):
                    if ev["type"] == "done":
                        reply = ev.get("text") or reply
                        metrics = ev.get("metrics") or metrics
            else:
                reply = run_chat(
                    model, built2, temp=temp, system_prompt=system_prompt,
                    ctx_size=diag2["context_window"], max_tokens=diag2["max_output_tokens"],
                    gpu_layers=gpu_layers, threads=threads,
                )

    if args.web != "off" and web_sources:
        reply = verify_citations(reply, len(web_sources))
    elif "[" in reply:
        reply = verify_citations(reply, 0)

    py_blocks = re.findall(r"```python\s*\n(.*?)```", reply, re.DOTALL | re.IGNORECASE)
    for idx, code in enumerate(py_blocks, 1):
        ok, err = check_python_syntax(code)
        print(f"[Activity: Verified Python block #{idx} {'syntax OK' if ok else err}]", flush=True)

    if conv_id:
        budget_ok, budget_warn = check_storage_budget(len(reply.encode("utf-8")) + 1024, model)
        if budget_ok:
            if not args.skip_user_save:
                append_message(conv_id, "user", latest_user, attachment_path=args.image or args.audio or "", model_name=os.path.basename(model))
            append_message(
                conv_id,
                "assistant",
                reply,
                metadata={"task_type": task_type, "sources": diag["web_sources"], "metrics": metrics},
                model_name=os.path.basename(model),
            )
            all_msgs = get_messages(conv_id, limit=60)
            new_sum, new_cnt = build_incremental_summary(rolling_summary, all_msgs, summary_msg_count)
            update_active_state(conv_id, ctx_state, rolling_summary=new_sum, summary_msg_count=new_cnt)
        elif budget_warn:
            print(f"[Activity: {budget_warn}]", flush=True)

    if memory_enabled:
        saved = extract_and_store(user_query, reply, project_dir=project_dir, model_name=os.path.basename(model))
        if saved:
            print(f"[Activity: Saved {len(saved)} memory update(s)]", flush=True)

    wants_inline_cites = bool(re.search(r"\b(cite|citation|where\s+did\s+you\s+get|inline\s+sources)\b", user_query, re.I))
    if not wants_inline_cites:
        reply = strip_inline_citations_prose_only(reply)

    print(f"[Model: {os.path.basename(model)}]", flush=True)
    if not args.stream_json:
        print(reply, flush=True)
    else:
        print(f"[FinalReplyJSON: {json.dumps(reply, ensure_ascii=False)}]", flush=True)
    if metrics:
        metrics["context_tokens"] = diag["total_prompt_tokens"]
        metrics["context_window"] = diag["context_window"]
        metrics["usage_pct"] = diag["usage_pct"]
        print(f"[MetricsJSON: {json.dumps(metrics, ensure_ascii=False)}]", flush=True)
    for p in web_images:
        print(f"[WebImage: {p}]", flush=True)
    if web_sources:
        compact_sources = [{"title": s.get("title", ""), "url": s.get("url", "")} for s in web_sources if s.get("url")]
        if compact_sources:
            print(f"[SourcesJSON: {json.dumps(compact_sources, ensure_ascii=False)}]", flush=True)
    return 0


if __name__ == "__main__":
    _code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(_code)
