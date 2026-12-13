"""Structured Windows 11 Computer Access Manager with preview, approval, timeouts & audit logging."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
import shutil
import subprocess
from typing import Callable

from .audit_logger import log_operation, new_op_id
from .permission_manager import PermissionManager

MAX_OUTPUT_CHARS = 12000


@dataclass
class ComputerOperation:
    op_id: str = field(default_factory=new_op_id)
    description: str = ""
    why: str = ""
    command: str = ""
    kind: str = "powershell"  # 'powershell' | 'mkdir' | 'read_file' | 'write_file' | 'disk_info' | 'launch_app' | 'winget_install'
    target: str = ""
    risk: str = "read_only"
    requires_admin: bool = False
    reversible: bool = True
    effect_summary: str = "Read-only inspection"
    permission_status: str = "pending"
    execution_status: str = "pending"
    result: str = ""
    error: str = ""
    edited_command: str = ""


class ComputerAccessManager:
    """Executes verified, user-authorized local computer operations on Windows 11."""

    def __init__(
        self,
        *,
        mode: str = "DEFAULT",
        scope: str = "this_command",
        workspace_dir: str = "",
        conversation_id: str = "",
        approval_callback: Callable[[ComputerOperation], tuple[str, str]] | None = None,
    ) -> None:
        self.perms = PermissionManager(mode=mode, scope=scope)
        self.workspace_dir = workspace_dir
        self.conversation_id = conversation_id
        self.task_id = new_op_id()
        self.approval_callback = approval_callback
        self.active_proc: subprocess.Popen | None = None
        self.cancelled = False

    def new_task(self) -> None:
        self.task_id = new_op_id()
        self.cancelled = False
        self.perms.clear_grants("this_task:")

    def _scope_ids(self) -> dict[str, str]:
        return {
            "this_task": self.task_id,
            "this_conversation": self.conversation_id or "session",
            "selected_workspace": self.workspace_dir,
        }

    def run_operation(self, op: ComputerOperation, timeout_s: float = 20.0) -> ComputerOperation:
        """Evaluate permissions -> preview/approve if needed -> execute -> verify -> log."""
        if self.cancelled:
            op.permission_status = "cancelled"
            op.execution_status = "cancelled"
            op.error = "Task cancelled by user."
            return op

        sig = f"{op.kind}:{op.risk}:{op.target}"
        decision, reason = self.perms.evaluate(
            risk=op.risk,
            command=op.command,
            target=op.target,
            workspace_dir=self.workspace_dir,
            op_signature=sig,
            scope_ids=self._scope_ids(),
        )

        if decision == "block":
            op.permission_status = "blocked"
            op.execution_status = "blocked"
            op.error = reason
            self._audit(op)
            return op

        if decision == "ask":
            if not self.approval_callback:
                op.permission_status = "denied_no_ui"
                op.execution_status = "skipped"
                op.error = f"Approval required ({reason}) but no interactive approval handler is active."
                self._audit(op)
                return op

            action, updated_cmd = self.approval_callback(op)
            # action in ('approve', 'reject', 'cancel')
            if action == "cancel":
                self.cancelled = True
                op.permission_status = "cancelled"
                op.execution_status = "cancelled"
                op.error = "Task cancelled by user."
                self._audit(op)
                return op
            if action != "approve":
                op.permission_status = "rejected"
                op.execution_status = "skipped"
                op.error = "Operation rejected by user."
                self._audit(op)
                return op

            if updated_cmd and updated_cmd.strip() != op.command.strip():
                # Re-validate edited command against hard security blocks!
                re_dec, re_reason = self.perms.evaluate(
                    risk=op.risk, command=updated_cmd, target=op.target, workspace_dir=self.workspace_dir
                )
                if re_dec == "block":
                    op.permission_status = "blocked"
                    op.execution_status = "blocked"
                    op.error = re_reason
                    self._audit(op)
                    return op
                op.edited_command = updated_cmd.strip()
                op.command = op.edited_command

            op.permission_status = f"approved ({self.perms.scope})"
            sid = self._scope_ids().get(self.perms.scope, "")
            if sid:
                self.perms.record_grant(sig, self.perms.scope, sid)
        else:
            op.permission_status = f"auto_allowed ({self.perms.mode})"

        # Execute structured operation
        try:
            self._execute(op, timeout_s=timeout_s)
        except Exception as exc:
            op.execution_status = "failed"
            op.error = str(exc)

        self._audit(op)
        return op

    def _execute(self, op: ComputerOperation, timeout_s: float) -> None:
        if op.kind == "disk_info":
            lines = []
            for drive in ("C:\\", "D:\\", "E:\\"):
                if os.path.exists(drive):
                    u = shutil.disk_usage(drive)
                    free_gb = u.free / (1024 ** 3)
                    total_gb = u.total / (1024 ** 3)
                    used_gb = u.used / (1024 ** 3)
                    lines.append(f"{drive} — Free: {free_gb:.1f} GB / Total: {total_gb:.1f} GB (Used: {used_gb:.1f} GB)")
            op.result = "\n".join(lines) if lines else "No drives detected."
            op.execution_status = "succeeded"
            return

        if op.kind == "mkdir":
            target = os.path.abspath(op.target)
            os.makedirs(target, exist_ok=True)
            if os.path.isdir(target):
                op.result = f"Verified folder exists: {target}"
                op.execution_status = "succeeded"
            else:
                op.execution_status = "failed"
                op.error = f"Folder creation could not be verified: {target}"
            return

        if op.kind == "read_file":
            target = os.path.abspath(op.target)
            if not os.path.isfile(target):
                op.execution_status = "failed"
                op.error = f"File not found: {target}"
                return
            with open(target, "r", encoding="utf-8-sig", errors="replace") as f:
                op.result = f.read(MAX_OUTPUT_CHARS)
            op.execution_status = "succeeded"
            return

        if op.kind == "launch_app":
            app = op.target or op.command
            subprocess.Popen(["cmd", "/c", "start", "", app], shell=False)
            op.result = f"Launched application: {app}"
            op.execution_status = "succeeded"
            return

        # Default: PowerShell bounded execution
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", op.command],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        self.active_proc = proc
        try:
            out, _ = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            proc.kill()
            op.execution_status = "failed"
            op.error = f"Timed out after {timeout_s}s."
            return
        finally:
            self.active_proc = None

        clipped = (out or "").strip()[:MAX_OUTPUT_CHARS]
        op.result = clipped
        if proc.returncode == 0:
            op.execution_status = "succeeded"
        else:
            op.execution_status = "failed"
            op.error = clipped or f"Command exited with code {proc.returncode}"

    def _audit(self, op: ComputerOperation) -> None:
        try:
            log_operation(
                op_id=op.op_id,
                task=op.description,
                command=op.command,
                target=op.target,
                risk=op.risk,
                mode=self.perms.mode,
                scope=self.perms.scope,
                approval_status=op.permission_status,
                execution_status=op.execution_status,
                result_summary=op.result,
                error_msg=op.error,
                reversible=op.reversible,
                conversation_id=self.conversation_id,
            )
        except Exception:
            pass
