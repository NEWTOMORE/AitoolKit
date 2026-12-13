"""Permission modes (REVIEW, DEFAULT, AUTO, TURBO), scopes, and hard security guardrails."""

from __future__ import annotations

import os
import re

MODES = ("REVIEW", "DEFAULT", "AUTO", "TURBO")
SCOPES = ("this_command", "this_task", "this_conversation", "selected_workspace")

RISK_LEVELS = (
    "read_only",        # inspect disk, system info, list dir, read file
    "workspace_write",  # create folder / write file inside allowed user/workspace dir
    "dev_command",      # safe python / git / status / build commands in workspace
    "gui_action",       # launch/focus supported app or read-only GUI action
    "download_install", # download verified software/model or install/uninstall
    "system_modify",    # system config / delete files / external directory modification
    "destructive",      # recursive deletes outside temp, dangerous operations
    "blocked",          # hard-denied everywhere (even in TURBO)
)

# Hard blocks enforced in ALL modes including TURBO
_HARD_DENY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(format(\.com)?|diskpart|clear-disk|remove-partition|initialize-disk)\b", re.I),
     "Disk formatting and repartitioning commands are strictly blocked."),
    (re.compile(r"\b(set-mppreference|disable-.*defender|netsh\s+advfirewall\s+set.*off|EnableLUA)\b", re.I),
     "Disabling Windows Defender, firewall, or UAC security protections is strictly blocked."),
    (re.compile(r"\b(irm|iwr|invoke-restmethod|invoke-webrequest|curl|wget)\b.*\|\s*(iex|invoke-expression|powershell|pwsh|cmd|sh)\b", re.I),
     "Download-and-execute piping (e.g. irm | iex) is strictly blocked for security."),
    (re.compile(r"\b(remove-item|del|erase|rd|rmdir|ri)\b.*(\bC:\\Windows\b|\bC:\\Program Files|\b%USERPROFILE%\b|\bUsers\\[^\\]+\s*$|/s\s+/q\s+C:\\)", re.I),
     "Bulk deletion of Windows system directories or your entire user profile is strictly blocked."),
    (re.compile(r"\b(shutdown|restart-computer|stop-computer|bcdedit|reg\s+delete\s+HKLM)\b", re.I),
     "Irreversible system power/boot/HKLM registry deletion commands are blocked."),
]

_PROTECTED_PATH_PREFIXES = (
    os.path.abspath(r"C:\Windows").lower(),
    os.path.abspath(r"C:\Program Files").lower(),
    os.path.abspath(r"C:\Program Files (x86)").lower(),
)
_USER_HOME = os.path.abspath(os.path.expanduser("~")).lower()
_MODEL_EXTS = (".gguf", ".safetensors", ".onnx", ".bin")


def check_hard_security_blocks(command: str = "", target: str = "", risk: str = "") -> tuple[bool, str]:
    """Return (is_blocked, reason). Applies in ALL modes including TURBO."""
    cmd = (command or "").strip()
    for pat, msg in _HARD_DENY_PATTERNS:
        if pat.search(cmd):
            return True, msg

    if target:
        norm_t = os.path.abspath(target).lower().rstrip("\\")
        if norm_t in ("c:", "c:\\", _USER_HOME) or norm_t in _PROTECTED_PATH_PREFIXES:
            if risk in ("workspace_write", "system_modify", "destructive"):
                return True, f"Modifying or deleting protected root/home directory '{target}' is blocked."
        for pfx in _PROTECTED_PATH_PREFIXES:
            if norm_t.startswith(pfx + "\\") and risk in ("workspace_write", "system_modify", "destructive"):
                return True, f"Modifying protected OS folder '{target}' is blocked."
        if norm_t.endswith(_MODEL_EXTS) and risk in ("workspace_write", "system_modify", "destructive"):
            if "AI_Toolkit\\models" in norm_t or "models\\" in norm_t:
                return True, f"Overwriting or deleting existing AI model file '{os.path.basename(target)}' is blocked."

    # Never expose raw .env/secrets via read/command heuristics
    if re.search(r"\b(api[_-]?key|secret|password|token)\b", cmd, re.I) and re.search(r"\b(get-content|type|cat|echo|select-string)\b", cmd, re.I):
        return True, "Inspecting files explicitly targeting passwords/API keys/secrets is blocked."

    return False, ""


class PermissionManager:
    """Evaluates REVIEW/DEFAULT/AUTO/TURBO + scoped session grants safely."""

    def __init__(self, mode: str = "DEFAULT", scope: str = "this_command") -> None:
        self.mode = mode if mode in MODES else "DEFAULT"
        self.scope = scope if scope in SCOPES else "this_command"
        # Scoped transient approvals: set of (scope_key, op_signature)
        self._grants: set[tuple[str, str]] = set()

    def set_mode(self, mode: str) -> None:
        if mode in MODES:
            self.mode = mode

    def set_scope(self, scope: str) -> None:
        if scope in SCOPES:
            self.scope = scope

    def clear_grants(self, scope_prefix: str = "") -> None:
        if not scope_prefix:
            self._grants.clear()
        else:
            self._grants = {g for g in self._grants if not g[0].startswith(scope_prefix)}

    def record_grant(self, op_signature: str, scope: str, scope_id: str) -> None:
        if scope == "this_command":
            return  # never stored beyond single immediate execution
        key = f"{scope}:{scope_id}"
        self._grants.add((key, op_signature))

    def _has_grant(self, op_signature: str, scope_id_map: dict[str, str]) -> bool:
        for sc in ("this_task", "this_conversation", "selected_workspace"):
            sid = scope_id_map.get(sc, "")
            if sid and (f"{sc}:{sid}", op_signature) in self._grants:
                return True
        return False

    def evaluate(
        self,
        *,
        risk: str,
        command: str = "",
        target: str = "",
        workspace_dir: str = "",
        op_signature: str = "",
        scope_ids: dict[str, str] | None = None,
    ) -> tuple[str, str]:
        """Return (decision, reason) where decision is 'allow' | 'ask' | 'block'."""
        blocked, block_reason = check_hard_security_blocks(command=command, target=target, risk=risk)
        if blocked or risk == "blocked":
            return "block", block_reason or "Operation violates mandatory security guardrails."

        # Check workspace containment cleanly
        in_workspace = False
        if target and workspace_dir:
            try:
                ws = os.path.abspath(workspace_dir)
                cand = os.path.abspath(target)
                in_workspace = os.path.commonpath([ws, cand]) == ws
            except ValueError:
                in_workspace = False

        if op_signature and scope_ids and self._has_grant(op_signature, scope_ids):
            if risk not in ("destructive", "download_install", "system_modify"):
                return "allow", f"Approved within active scope ({self.scope})."

        if self.mode == "REVIEW":
            return "ask", "REVIEW mode requires explicit approval before every computer command."

        if self.mode == "DEFAULT":
            if risk == "read_only":
                return "allow", "Read-only inspection is permitted in DEFAULT mode."
            return "ask", f"DEFAULT mode requires approval for '{risk}' operations."

        if self.mode == "AUTO":
            if risk in ("read_only", "dev_command") or (risk == "workspace_write" and in_workspace):
                return "allow", "Low-risk workspace/inspection operation permitted in AUTO mode."
            return "ask", f"AUTO mode requires approval for '{risk}' outside approved low-risk actions."

        if self.mode == "TURBO":
            if risk in ("read_only", "dev_command", "gui_action"):
                return "allow", "Low-risk operation permitted in TURBO mode."
            if risk == "workspace_write" and (in_workspace or target):
                return "allow", "Workspace write permitted in TURBO mode."
            return "ask", f"TURBO mode still requires explicit approval for '{risk}' (installs/destructive/system changes)."

        return "ask", "Approval required."
