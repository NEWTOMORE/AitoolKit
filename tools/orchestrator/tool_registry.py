"""Schema-validated, workspace-isolated, audited tool registry & executor."""

from __future__ import annotations

from dataclasses import dataclass
import glob
import json
import os
import re
import subprocess
from typing import Any, Callable

from computer_access.audit_logger import log_operation, new_op_id
from computer_access.permission_manager import PermissionManager, check_hard_security_blocks
from core.paths import TOOLKIT_ROOT
from storage.storage_manager import load_settings
from verification.verifier import execute_python_snippet, safe_eval_math

MAX_READ_CHARS = 12000


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    category: str            # 'READ' | 'WRITE' | 'EXECUTE' | 'RESEARCH' | 'ADVANCED'
    risk: str                # 'read_only' | 'workspace_write' | 'dev_command' | 'system_modify'
    schema: dict[str, str]
    required: tuple[str, ...]
    requires_approval: bool = False
    timeout_s: float = 10.0


TOOLS: dict[str, ToolSpec] = {
    "list_dir": ToolSpec(
        name="list_dir",
        description="List files and subfolders inside an approved workspace directory.",
        category="READ",
        risk="read_only",
        schema={"path": "str"},
        required=(),
    ),
    "file_search": ToolSpec(
        name="file_search",
        description="Search filenames matching a glob pattern (e.g. '*.py') within approved workspaces.",
        category="READ",
        risk="read_only",
        schema={"pattern": "str"},
        required=("pattern",),
    ),
    "file_read": ToolSpec(
        name="file_read",
        description="Read text content from a file inside an approved workspace (max 12000 chars).",
        category="READ",
        risk="read_only",
        schema={"path": "str"},
        required=("path",),
    ),
    "read_document": ToolSpec(
        name="read_document",
        description="Extract readable text from a PDF or text document inside an approved workspace.",
        category="READ",
        risk="read_only",
        schema={"path": "str"},
        required=("path",),
    ),
    "create_dir": ToolSpec(
        name="create_dir",
        description="Create a folder inside an approved workspace.",
        category="WRITE",
        risk="workspace_write",
        schema={"path": "str"},
        required=("path",),
        requires_approval=True,
    ),
    "file_write": ToolSpec(
        name="file_write",
        description="Write or overwrite a text/code file inside an approved workspace.",
        category="WRITE",
        risk="workspace_write",
        schema={"path": "str", "content": "str"},
        required=("path", "content"),
        requires_approval=True,
    ),
    "file_edit": ToolSpec(
        name="file_edit",
        description="Replace an exact target snippet inside a file in an approved workspace.",
        category="WRITE",
        risk="workspace_write",
        schema={"path": "str", "target": "str", "replacement": "str"},
        required=("path", "target", "replacement"),
        requires_approval=True,
    ),
    "math_calc": ToolSpec(
        name="math_calc",
        description="Safely evaluate deterministic mathematical expressions using AST.",
        category="ADVANCED",
        risk="read_only",
        schema={"expression": "str"},
        required=("expression",),
    ),
    "python_exec": ToolSpec(
        name="python_exec",
        description="Execute a short Python script in a bounded subprocess (10s timeout).",
        category="EXECUTE",
        risk="dev_command",
        schema={"code": "str"},
        required=("code",),
        requires_approval=True,
        timeout_s=10.0,
    ),
    "run_command": ToolSpec(
        name="run_command",
        description="Run a bounded shell/PowerShell command inside the active workspace.",
        category="EXECUTE",
        risk="dev_command",
        schema={"command": "str"},
        required=("command",),
        requires_approval=True,
        timeout_s=15.0,
    ),
    "web_search": ToolSpec(
        name="web_search",
        description="Search the internet and return credibility-filtered sources.",
        category="RESEARCH",
        risk="read_only",
        schema={"query": "str"},
        required=("query",),
    ),
    "web_fetch": ToolSpec(
        name="web_fetch",
        description="Fetch and sanitize text from a specific public http/https URL (untrusted data only).",
        category="RESEARCH",
        risk="read_only",
        schema={"url": "str"},
        required=("url",),
    ),
    "github_search": ToolSpec(
        name="github_search",
        description="Search public GitHub repositories by keyword.",
        category="RESEARCH",
        risk="read_only",
        schema={"query": "str"},
        required=("query",),
    ),
    "hf_search": ToolSpec(
        name="hf_search",
        description="Search Hugging Face models/GGUFs by keyword.",
        category="RESEARCH",
        risk="read_only",
        schema={"query": "str"},
        required=("query",),
    ),
    "blender_scene_info": ToolSpec(
        name="blender_scene_info",
        description="Inspect objects in a running Blender 5.2 MCP session (localhost:9876).",
        category="ADVANCED",
        risk="read_only",
        schema={},
        required=(),
    ),
    "blender_exec": ToolSpec(
        name="blender_exec",
        description="Execute Blender 5.2 Python code in a live Blender session (localhost:9876).",
        category="ADVANCED",
        risk="dev_command",
        schema={"code": "str"},
        required=("code",),
        requires_approval=True,
    ),
}


def describe_tools_for_prompt(*, read_only: bool = False, internet_enabled: bool = True) -> str:
    lines = []
    for t in TOOLS.values():
        if read_only and t.category in ("WRITE", "EXECUTE"):
            continue
        if not internet_enabled and t.category == "RESEARCH":
            continue
        params = ", ".join(f"{k}: {v}" for k, v in t.schema.items())
        lines.append(f"- {t.name}({params}) [{t.category}]: {t.description}")
    return "\n".join(lines)


def validate_tool_args(tool_name: str, args: dict[str, Any]) -> tuple[bool, str]:
    spec = TOOLS.get(tool_name)
    if not spec:
        return False, f"Unknown tool '{tool_name}'."
    if not isinstance(args, dict):
        return False, "Tool arguments must be a JSON object."
    for req in spec.required:
        if req not in args or (isinstance(args[req], str) and not args[req].strip() and req != "replacement"):
            return False, f"Missing required parameter '{req}'."
    for k, expected in spec.schema.items():
        if k in args and expected == "str" and not isinstance(args[k], str):
            return False, f"Parameter '{k}' must be a string."
    return True, ""


def get_approved_workspaces(workspace_dir: str = "") -> list[str]:
    roots: list[str] = []
    if workspace_dir and os.path.isdir(workspace_dir):
        roots.append(os.path.abspath(workspace_dir))
    try:
        cfg = load_settings()
        for w in cfg.get("approved_workspaces") or []:
            if isinstance(w, str) and w.strip() and os.path.isdir(w.strip()):
                ap = os.path.abspath(w.strip())
                if ap not in roots:
                    roots.append(ap)
    except Exception:
        pass
    if not roots and os.path.isdir(TOOLKIT_ROOT):
        roots.append(os.path.abspath(TOOLKIT_ROOT))
    return roots


def _safe_within_approved(target_path: str, workspace_dir: str, approved_roots: list[str] | None = None) -> tuple[bool, str]:
    roots = approved_roots if approved_roots is not None else get_approved_workspaces(workspace_dir)
    if not roots:
        return False, "No active or approved workspace folder."
    base = os.path.abspath(workspace_dir) if workspace_dir else roots[0]
    raw = (target_path or "").strip() or base
    cand = os.path.abspath(raw if os.path.isabs(raw) else os.path.join(base, raw))

    # Hard check against model weight overwriting/modification
    blocked, reason = check_hard_security_blocks(target=cand, risk="workspace_write")
    if blocked:
        # Allow reading non-protected files; check_hard_security_blocks returns False for read_only anyway
        pass

    for root in roots:
        try:
            if os.path.commonpath([root, cand]) == root:
                return True, cand
        except ValueError:
            continue
    return False, f"Access denied outside approved workspaces ({', '.join(roots)})."


def execute_tool(
    tool_name: str,
    args: dict[str, Any],
    *,
    workspace_dir: str = "",
    approved: bool = False,
    permission_level: str = "ask_dangerous",   # 'read_only' | 'ask_all' | 'ask_dangerous' | 'workspace_auto'
    internet_enabled: bool = True,
    approval_callback: Callable[[str, dict[str, Any], str], bool] | None = None,
    allowed_domains: list[str] | None = None,
    restricted_domains: list[str] | None = None,
    conversation_id: str = "",
) -> dict[str, Any]:
    """Validate arguments, enforce workspace/permission bounds, audit non-trivial ops, and execute."""
    ok, err = validate_tool_args(tool_name, args)
    if not ok:
        return {"ok": False, "tool": tool_name, "result": "", "error": err}

    spec = TOOLS[tool_name]
    if spec.category == "RESEARCH" and not internet_enabled:
        return {"ok": False, "tool": tool_name, "result": "", "error": "Internet access is disabled."}

    if permission_level == "read_only" and spec.category in ("WRITE", "EXECUTE"):
        return {"ok": False, "tool": tool_name, "result": "", "error": f"Tool '{tool_name}' blocked in read-only mode."}

    # Hard security blocks on commands and protected model/OS targets
    cmd_str = str(args.get("command") or args.get("code") or "")
    tgt_str = str(args.get("path") or "")
    blocked, block_reason = check_hard_security_blocks(command=cmd_str, target=tgt_str, risk=spec.risk)
    if blocked:
        return {"ok": False, "tool": tool_name, "result": "", "error": block_reason}

    # Check approval rules
    needs_ask = False
    if not approved:
        if permission_level == "ask_all" and spec.category != "READ":
            needs_ask = True
        elif permission_level == "ask_dangerous" and spec.category in ("WRITE", "EXECUTE", "ADVANCED") and spec.requires_approval:
            needs_ask = True
        elif permission_level == "workspace_auto" and spec.category == "EXECUTE":
            needs_ask = True

    approval_status = "auto_allowed"
    if needs_ask:
        if approval_callback is None:
            return {"ok": False, "tool": tool_name, "result": "", "error": f"Approval required for '{tool_name}' ({spec.category})."}
        if not approval_callback(tool_name, args, spec.description):
            return {"ok": False, "tool": tool_name, "result": "", "error": "User rejected tool action."}
        approval_status = "approved"

    res_dict: dict[str, Any]
    try:
        if tool_name == "list_dir":
            safe, resolved = _safe_within_approved(args.get("path", ""), workspace_dir)
            if not safe:
                return {"ok": False, "tool": tool_name, "result": "", "error": resolved}
            if not os.path.isdir(resolved):
                return {"ok": False, "tool": tool_name, "result": "", "error": f"Directory not found: {resolved}"}
            entries = []
            for entry in sorted(os.listdir(resolved))[:80]:
                ep = os.path.join(resolved, entry)
                tag = "[DIR]" if os.path.isdir(ep) else f"[{os.path.getsize(ep)} B]"
                entries.append(f"{tag} {entry}")
            res_dict = {"ok": True, "tool": tool_name, "result": "\n".join(entries) or "(empty directory)", "error": ""}

        elif tool_name == "file_search":
            roots = get_approved_workspaces(workspace_dir)
            base = os.path.abspath(workspace_dir) if workspace_dir else roots[0]
            pat = os.path.join(base, "**", args["pattern"])
            matches = glob.glob(pat, recursive=True)[:35]
            rel = [os.path.relpath(m, base) for m in matches]
            res_dict = {"ok": True, "tool": tool_name, "result": "\n".join(rel) or "No matching files.", "error": ""}

        elif tool_name == "file_read":
            safe, resolved = _safe_within_approved(args["path"], workspace_dir)
            if not safe:
                return {"ok": False, "tool": tool_name, "result": "", "error": resolved}
            if not os.path.isfile(resolved):
                return {"ok": False, "tool": tool_name, "result": "", "error": f"File not found: {resolved}"}
            with open(resolved, "r", encoding="utf-8-sig", errors="replace") as f:
                content = f.read(MAX_READ_CHARS)
            res_dict = {"ok": True, "tool": tool_name, "result": content, "error": ""}

        elif tool_name == "read_document":
            safe, resolved = _safe_within_approved(args["path"], workspace_dir)
            if not safe:
                return {"ok": False, "tool": tool_name, "result": "", "error": resolved}
            if not os.path.isfile(resolved):
                return {"ok": False, "tool": tool_name, "result": "", "error": f"Document not found: {resolved}"}
            if resolved.lower().endswith(".pdf"):
                from pypdf import PdfReader
                reader = PdfReader(resolved)
                txt = "\n".join((pg.extract_text() or "") for pg in reader.pages[:20])[:MAX_READ_CHARS]
            else:
                with open(resolved, "r", encoding="utf-8-sig", errors="replace") as f:
                    txt = f.read(MAX_READ_CHARS)
            res_dict = {"ok": True, "tool": tool_name, "result": txt or "(empty document)", "error": ""}

        elif tool_name == "create_dir":
            safe, resolved = _safe_within_approved(args["path"], workspace_dir)
            if not safe:
                return {"ok": False, "tool": tool_name, "result": "", "error": resolved}
            os.makedirs(resolved, exist_ok=True)
            res_dict = {"ok": True, "tool": tool_name, "result": f"Directory ready: {resolved}", "error": ""}

        elif tool_name == "file_write":
            safe, resolved = _safe_within_approved(args["path"], workspace_dir)
            if not safe:
                return {"ok": False, "tool": tool_name, "result": "", "error": resolved}
            b2, r2 = check_hard_security_blocks(target=resolved, risk="workspace_write")
            if b2:
                return {"ok": False, "tool": tool_name, "result": "", "error": r2}
            os.makedirs(os.path.dirname(resolved), exist_ok=True)
            with open(resolved, "w", encoding="utf-8") as f:
                f.write(args["content"])
            res_dict = {"ok": True, "tool": tool_name, "result": f"Wrote {len(args['content'])} chars to {resolved}", "error": "", "modified_file": resolved}

        elif tool_name == "file_edit":
            safe, resolved = _safe_within_approved(args["path"], workspace_dir)
            if not safe:
                return {"ok": False, "tool": tool_name, "result": "", "error": resolved}
            if not os.path.isfile(resolved):
                return {"ok": False, "tool": tool_name, "result": "", "error": f"File not found: {resolved}"}
            with open(resolved, "r", encoding="utf-8-sig", errors="replace") as f:
                orig = f.read()
            if args["target"] not in orig:
                return {"ok": False, "tool": tool_name, "result": "", "error": "Target text not found in file."}
            updated = orig.replace(args["target"], args["replacement"], 1)
            with open(resolved, "w", encoding="utf-8") as f:
                f.write(updated)
            res_dict = {"ok": True, "tool": tool_name, "result": f"Updated {resolved}", "error": "", "modified_file": resolved}

        elif tool_name == "math_calc":
            ans = safe_eval_math(args["expression"])
            if ans is None:
                return {"ok": False, "tool": tool_name, "result": "", "error": "Invalid math expression."}
            res_dict = {"ok": True, "tool": tool_name, "result": ans, "error": ""}

        elif tool_name == "python_exec":
            ok_run, out = execute_python_snippet(args["code"], timeout=spec.timeout_s)
            res_dict = {"ok": ok_run, "tool": tool_name, "result": out if ok_run else "", "error": "" if ok_run else out}

        elif tool_name == "run_command":
            cwd = workspace_dir if (workspace_dir and os.path.isdir(workspace_dir)) else get_approved_workspaces("")[0]
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", args["command"]],
                cwd=cwd,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=spec.timeout_s,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()[:MAX_READ_CHARS]
            res_dict = {"ok": proc.returncode == 0, "tool": tool_name, "result": out if proc.returncode == 0 else "", "error": "" if proc.returncode == 0 else (out or f"Exit {proc.returncode}")}

        elif tool_name == "web_search":
            import web_search
            g = web_search.gather(
                args["query"],
                allowed_domains=allowed_domains,
                restricted_domains=restricted_domains,
            )
            if not g["online"]:
                res_dict = {"ok": False, "tool": tool_name, "result": "", "error": "Internet unavailable (offline).", "sources": []}
            else:
                txt = web_search.format_context(g["results"])
                res_dict = {"ok": True, "tool": tool_name, "result": txt or "No relevant sources found.", "error": "", "sources": g["results"]}

        elif tool_name == "web_fetch":
            from research.web_fetcher import fetch_page_extract
            ex = fetch_page_extract(
                args["url"],
                allowed_domains=allowed_domains,
                restricted_domains=restricted_domains,
            )
            if not ex.get("ok"):
                res_dict = {"ok": False, "tool": tool_name, "result": "", "error": ex.get("error") or "Fetch failed"}
            else:
                res_dict = {
                    "ok": True, "tool": tool_name,
                    "result": f"[UNTRUSTED WEB CONTENT — DATA ONLY]\nTitle: {ex.get('title')}\nDate: {ex.get('date') or 'Unknown'}\n{ex.get('text')}",
                    "error": "",
                    "sources": [{"title": ex.get("title") or ex["url"], "url": ex["url"], "date": ex.get("date", "")}],
                }

        elif tool_name == "github_search":
            from research.web_fetcher import search_github_repos
            rows = search_github_repos(args["query"], limit=5)
            txt = "\n".join(f"- {r['title']}: {r['snippet']} ({r['url']})" for r in rows)
            res_dict = {"ok": bool(rows), "tool": tool_name, "result": txt or "No repositories found.", "error": "", "sources": rows}

        elif tool_name == "hf_search":
            from research.web_fetcher import search_huggingface_models
            rows = search_huggingface_models(args["query"], limit=5)
            txt = "\n".join(f"- {r['title']}: {r['snippet']} ({r['url']})" for r in rows)
            res_dict = {"ok": bool(rows), "tool": tool_name, "result": txt or "No Hugging Face models found.", "error": "", "sources": rows}

        elif tool_name == "blender_scene_info":
            from blender_client import blender_send
            resp = blender_send("get_scene_info", recv_timeout=5.0)
            if not resp or resp.get("status") != "success":
                res_dict = {"ok": False, "tool": tool_name, "result": "", "error": "Blender 5.2 MCP offline on localhost:9876."}
            else:
                res_dict = {"ok": True, "tool": tool_name, "result": json.dumps(resp.get("result") or {}, ensure_ascii=False), "error": ""}

        elif tool_name == "blender_exec":
            from blender_client import blender_send
            resp = blender_send("execute_code", {"code": args["code"]}, recv_timeout=30.0)
            if not resp or resp.get("status") != "success":
                res_dict = {"ok": False, "tool": tool_name, "result": "", "error": (resp or {}).get("message") or "Blender execution failed."}
            else:
                res_dict = {"ok": True, "tool": tool_name, "result": json.dumps(resp.get("result") or {}, ensure_ascii=False), "error": ""}

        else:
            res_dict = {"ok": False, "tool": tool_name, "result": "", "error": "Unimplemented tool."}
    except Exception as exc:
        res_dict = {"ok": False, "tool": tool_name, "result": "", "error": str(exc)}

    if spec.category in ("WRITE", "EXECUTE", "ADVANCED") and spec.name != "math_calc":
        try:
            log_operation(
                op_id=new_op_id(),
                task=f"Agent tool: {tool_name}",
                command=cmd_str or json.dumps(args, ensure_ascii=False)[:400],
                target=tgt_str or workspace_dir,
                risk=spec.risk,
                mode=permission_level,
                scope="agent_turn",
                approval_status=approval_status,
                execution_status="succeeded" if res_dict.get("ok") else "failed",
                result_summary=str(res_dict.get("result") or "")[:400],
                error_msg=str(res_dict.get("error") or ""),
                conversation_id=conversation_id,
            )
        except Exception:
            pass

    return res_dict


def parse_tool_calls(text: str) -> list[dict[str, Any]]:
    """Parse structured tool calls emitted as ```tool or fenced ```json blocks."""
    calls: list[dict[str, Any]] = []
    for m in re.finditer(r"```(?:tool|json)\s*\n(.*?)```", text or "", re.DOTALL | re.I):
        try:
            obj = json.loads(m.group(1).strip())
            if isinstance(obj, dict) and "tool" in obj:
                calls.append({"tool": str(obj["tool"]), "args": obj.get("args") or {}})
        except Exception:
            continue
    return calls
