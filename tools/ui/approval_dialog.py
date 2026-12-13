"""Command Preview & Approval Modal + Computer Operation Audit History Dialog."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from computer_access.audit_logger import list_audit_logs
from .theme import FONT_MONO, FONT_UI, get_palette


class CommandApprovalDialog(tk.Toplevel):
    """Modal preview dialog for REVIEW / DEFAULT / AUTO / TURBO sensitive operations."""

    def __init__(self, parent: tk.Tk, op, mode: str, scope: str, theme_name: str = "dark") -> None:
        super().__init__(parent)
        self.pal = get_palette(theme_name)
        self.title("Computer Access — Permission Request")
        self.configure(bg=self.pal["BG_APP"])
        self.geometry("680x480")
        self.minsize(560, 400)
        self.transient(parent)

        self.result_action = "reject"   # 'approve' | 'reject' | 'cancel'
        self.result_command = op.command

        p = self.pal
        hdr = tk.Frame(self, bg=p["BG_SURFACE"], padx=16, pady=12)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Computer Operation Approval Required", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold")).pack(anchor="w")
        tk.Label(hdr, text=f"Mode: {mode}   ·   Scope: {scope}   ·   Risk: {op.risk}", bg=p["BG_SURFACE"], fg=p["WARNING"], font=(FONT_UI, 9, "bold")).pack(anchor="w", pady=(2, 0))

        body = tk.Frame(self, bg=p["BG_APP"], padx=16, pady=10)
        body.pack(fill=tk.BOTH, expand=True)

        info_lines = [
            ("What:", op.description),
            ("Why:", op.why),
            ("Target:", op.target or "Local Windows 11"),
            ("Effects:", op.effect_summary),
            ("Admin Required:", "Yes (UAC may prompt)" if op.requires_admin else "No (Standard user)"),
            ("Reversible:", "Yes" if op.reversible else "No — review carefully before approving"),
        ]
        for k, v in info_lines:
            r = tk.Frame(body, bg=p["BG_APP"])
            r.pack(fill=tk.X, pady=2)
            tk.Label(r, text=k, width=15, anchor="w", bg=p["BG_APP"], fg=p["FG_MUTED"], font=(FONT_UI, 9, "bold")).pack(side=tk.LEFT)
            tk.Label(r, text=v, anchor="w", justify=tk.LEFT, wraplength=480, bg=p["BG_APP"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT, fill=tk.X, expand=True)

        tk.Label(body, text="Exact Command / Operation (editable before approving):", bg=p["BG_APP"], fg=p["FG_MUTED"], font=(FONT_UI, 9, "bold")).pack(anchor="w", pady=(10, 4))
        self.cmd_box = tk.Text(
            body, height=6, bg=p["BG_CODE"], fg=p["FG_PRIMARY"], insertbackground=p["FG_PRIMARY"],
            font=(FONT_MONO, 10), bd=0, highlightthickness=1, highlightbackground=p["BORDER_SUBTLE"], padx=10, pady=8,
        )
        self.cmd_box.pack(fill=tk.BOTH, expand=True)
        self.cmd_box.insert("1.0", op.command or "")

        btns = tk.Frame(self, bg=p["BG_APP"], padx=16, pady=12)
        btns.pack(fill=tk.X)
        tk.Button(btns, text="✓ Approve & Run", command=self._approve, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=14, pady=7, font=(FONT_UI, 9, "bold"), cursor="hand2").pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(btns, text="✕ Reject Command", command=self._reject, bg="#5a1d24", fg="#ffffff", bd=0, padx=14, pady=7, font=(FONT_UI, 9, "bold"), cursor="hand2").pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(btns, text="Cancel Task", command=self._cancel, bg=p["BG_CARD"], fg=p["FG_MUTED"], bd=0, padx=12, pady=7, font=(FONT_UI, 9), cursor="hand2").pack(side=tk.RIGHT)

        self.protocol("WM_DELETE_WINDOW", self._reject)
        self.grab_set()
        self.focus_set()

    def _approve(self) -> None:
        self.result_action = "approve"
        self.result_command = self.cmd_box.get("1.0", tk.END).strip()
        self.destroy()

    def _reject(self) -> None:
        self.result_action = "reject"
        self.destroy()

    def _cancel(self) -> None:
        self.result_action = "cancel"
        self.destroy()


class AuditHistoryDialog(tk.Toplevel):
    """Computer Operation History viewer displaying real audited actions."""

    def __init__(self, parent: tk.Tk, theme_name: str = "dark") -> None:
        super().__init__(parent)
        self.pal = get_palette(theme_name)
        self.title("Computer Operation Audit History")
        self.configure(bg=self.pal["BG_APP"])
        self.geometry("860x520")
        self.transient(parent)

        hdr = tk.Frame(self, bg=self.pal["BG_SURFACE"], padx=14, pady=10)
        hdr.pack(fill=tk.X)
        tk.Label(hdr, text="Computer Operation History (Local Audit Log)", bg=self.pal["BG_SURFACE"], fg=self.pal["FG_PRIMARY"], font=(FONT_UI, 11, "bold")).pack(side=tk.LEFT)
        tk.Button(hdr, text="↻ Refresh", command=self.reload, bg=self.pal["BG_CARD"], fg=self.pal["FG_BODY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.RIGHT)

        cols = ("time", "mode", "risk", "approval", "status", "task", "target")
        self.tree = ttk.Treeview(self, columns=cols, show="headings", height=16)
        for col, title, w in (
            ("time", "Time (UTC)", 135), ("mode", "Mode", 70), ("risk", "Risk", 105),
            ("approval", "Approval", 120), ("status", "Result", 85), ("task", "Task", 200), ("target", "Target", 130),
        ):
            self.tree.heading(col, text=title)
            self.tree.column(col, width=w, anchor="w")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=12, pady=(10, 6))

        self.detail = tk.Text(self, height=6, bg=self.pal["BG_CODE"], fg=self.pal["FG_BODY"], font=(FONT_MONO, 9), bd=0, padx=10, pady=8, state=tk.DISABLED)
        self.detail.pack(fill=tk.X, padx=12, pady=(0, 12))
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        self._rows: list[dict] = []
        self.reload()
        self.grab_set()

    def reload(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._rows = list_audit_logs(limit=150)
        for idx, r in enumerate(self._rows):
            self.tree.insert(
                "", tk.END, iid=str(idx),
                values=(r["timestamp"][:19], r["mode"], r["risk"], r["approval_status"], r["execution_status"], r["task"][:48], r["target"][:40]),
            )

    def _on_select(self, _e=None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        r = self._rows[int(sel[0])]
        txt = f"Command: {r['command']}\nStatus: {r['execution_status']} | Reversible: {bool(r['reversible'])}\nOutput/Error:\n{r['result_summary'] or r['error_msg']}"
        self.detail.config(state=tk.NORMAL)
        self.detail.delete("1.0", tk.END)
        self.detail.insert(tk.END, txt)
        self.detail.config(state=tk.DISABLED)
