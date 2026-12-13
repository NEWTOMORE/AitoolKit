"""Compact expandable activity indicator bar separating harness logs from responses."""

from __future__ import annotations

import tkinter as tk

from .theme import (
    BG_CARD,
    BG_SURFACE,
    BORDER_SUBTLE,
    FG_MUTED,
    FG_PRIMARY,
    FONT_UI,
    enable_readonly_text_copy,
)


class ActivityBar(tk.Frame):
    """Collapsible inline activity summary pill ('▸ Activity (4 steps)')."""

    def __init__(self, master: tk.Text) -> None:
        super().__init__(master, bg=BG_SURFACE, highlightbackground=BORDER_SUBTLE, highlightthickness=1)
        self.steps: list[str] = []
        self._expanded = False
        self.copyable_text = ""

        self.toggle_btn = tk.Button(
            self,
            text="▸ Activity (0)",
            command=self._toggle,
            bg=BG_CARD,
            fg=FG_MUTED,
            activebackground=BG_SURFACE,
            activeforeground=FG_PRIMARY,
            bd=0,
            padx=10,
            pady=4,
            font=(FONT_UI, 9),
            cursor="hand2",
            anchor="w",
        )
        self.toggle_btn.pack(fill=tk.X)

        self.detail_box = tk.Text(
            self,
            bg=BG_SURFACE,
            fg=FG_MUTED,
            font=(FONT_UI, 9),
            wrap=tk.WORD,
            bd=0,
            highlightthickness=0,
            padx=12,
            pady=6,
            height=1,
            width=72,
            state=tk.DISABLED,
        )
        enable_readonly_text_copy(self.detail_box, root=master.winfo_toplevel())

    def add_step(self, step: str) -> None:
        clean = step.strip()
        if clean:
            self.steps.append(clean)
            arrow = "▾" if self._expanded else "▸"
            latest = self.steps[-1]
            self.toggle_btn.config(text=f"{arrow} Activity ({len(self.steps)}): {latest}")
            body = "\n".join(f"• {s}" for s in self.steps)
            self.copyable_text = body + "\n"
            self.detail_box.config(state=tk.NORMAL, height=min(8, max(1, len(self.steps))))
            self.detail_box.delete("1.0", tk.END)
            self.detail_box.insert("1.0", body)
            self.detail_box.config(state=tk.DISABLED)

    def _toggle(self) -> None:
        self._expanded = not self._expanded
        arrow = "▾" if self._expanded else "▸"
        latest = self.steps[-1] if self.steps else ""
        suffix = f": {latest}" if latest else ""
        self.toggle_btn.config(text=f"{arrow} Activity ({len(self.steps)}){suffix}")
        if self._expanded and self.steps:
            self.detail_box.pack(fill=tk.X)
        else:
            self.detail_box.pack_forget()
