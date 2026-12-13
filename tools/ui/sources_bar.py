"""Collapsible bottom Sources drawer matching Section 24."""

from __future__ import annotations

import tkinter as tk
from urllib.parse import urlparse
import webbrowser

from .theme import FONT_UI, get_palette


def _publisher_name(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower().lstrip("www.")
        if not host:
            return "Source"
        root = host.split(".")[0]
        known = {
            "en": "Wikipedia", "wikipedia": "Wikipedia", "gamespot": "GameSpot",
            "ign": "IGN", "pcgamer": "PC Gamer", "eurogamer": "Eurogamer",
            "videocardz": "VideoCardz", "rockstargames": "Rockstar Games",
            "playstation": "PlayStation", "xbox": "Xbox", "blender": "Blender",
            "docs": "Official Docs", "open-meteo": "Open-Meteo",
        }
        return known.get(root, host)
    except Exception:
        return "Source"


class SourcesBar(tk.Frame):
    """Collapsed-by-default expandable '▸ Sources (N)' widget at the bottom of an AI response."""

    def __init__(self, master: tk.Text, sources: list[dict], theme_name: str = "dark") -> None:
        pal = get_palette(theme_name)
        super().__init__(master, bg=pal["BG_SURFACE"], highlightbackground=pal["BORDER_SUBTLE"], highlightthickness=1)
        self.pal = pal
        self.expanded = False

        # Deduplicate cleanly by URL
        seen: set[str] = set()
        self.sources: list[dict] = []
        for s in sources or []:
            u = str(s.get("url") or "").strip()
            if u and u not in seen:
                seen.add(u)
                self.sources.append({"title": str(s.get("title") or u).strip(), "url": u})
        self.copyable_text = "\n".join(f"- {s['title']}: {s['url']}" for s in self.sources)

        self.toggle_btn = tk.Button(
            self,
            text=f"▸ Sources ({len(self.sources)})",
            command=self._toggle,
            bg=pal["BG_CARD"],
            fg=pal["FG_MUTED"],
            activebackground=pal["BG_HOVER"],
            activeforeground=pal["FG_PRIMARY"],
            bd=0,
            padx=10,
            pady=4,
            font=(FONT_UI, 9, "bold"),
            cursor="hand2",
            anchor="w",
        )
        self.toggle_btn.pack(fill=tk.X)

        self.list_frame = tk.Frame(self, bg=pal["BG_SURFACE"], padx=10, pady=6)
        for s in self.sources:
            pub = _publisher_name(s["url"])
            row = tk.Frame(self.list_frame, bg=pal["BG_SURFACE"])
            row.pack(fill=tk.X, pady=2)
            row_txt = f"• {pub} — {s['title'][:80]}"
            row_lbl = tk.Label(
                row, text=row_txt,
                bg=pal["BG_SURFACE"], fg=pal["FG_BODY"], font=(FONT_UI, 9), anchor="w", cursor="xterm",
            )
            row_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
            row_lbl.bind(
                "<Button-3>",
                lambda ev, u=s["url"], t=f"{s['title']} — {s['url']}": self._popup_source_menu(ev, u, t),
            )
            tk.Button(
                row, text="Open source ↗",
                command=lambda u=s["url"]: webbrowser.open(u),
                bg=pal["BG_CARD"], fg=pal["FG_LINK"], bd=0, padx=8, pady=2, font=(FONT_UI, 8, "bold"), cursor="hand2",
            ).pack(side=tk.RIGHT, padx=(6, 0))
            cbtn = tk.Button(
                row, text="⧉ Copy",
                bg=pal["BG_CARD"], fg=pal["FG_MUTED"], bd=0, padx=7, pady=2, font=(FONT_UI, 8), cursor="hand2",
            )
            cbtn.config(command=lambda u=s["url"], b=cbtn: self._copy_text(u, b, "⧉ Copy"))
            cbtn.pack(side=tk.RIGHT, padx=(6, 0))

    def _copy_text(self, text: str, btn: tk.Button | None = None, restore: str = "⧉ Copy") -> None:
        if not text:
            return
        top = self.winfo_toplevel()
        top.clipboard_clear()
        top.clipboard_append(text)
        top.update_idletasks()
        if btn is not None and btn.winfo_exists():
            orig_fg = btn.cget("fg")
            btn.config(text="✓", fg=self.pal["SUCCESS"])
            self.after(1400, lambda: btn.config(text=restore, fg=orig_fg) if btn.winfo_exists() else None)

    def _popup_source_menu(self, event, url: str, full_text: str) -> None:
        pal = self.pal
        menu = tk.Menu(
            self, tearoff=0, bg=pal["BG_CARD"], fg=pal["FG_PRIMARY"],
            activebackground=pal["ACCENT"], activeforeground="#ffffff", bd=0,
        )
        menu.add_command(label="Copy URL", command=lambda: self._copy_text(url))
        menu.add_command(label="Copy Title & URL", command=lambda: self._copy_text(full_text))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    def _toggle(self) -> None:
        self.expanded = not self.expanded
        arrow = "▾" if self.expanded else "▸"
        self.toggle_btn.config(text=f"{arrow} Sources ({len(self.sources)})")
        if self.expanded:
            self.list_frame.pack(fill=tk.X)
        else:
            self.list_frame.pack_forget()
