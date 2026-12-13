"""Centralized Dark & Light theme palettes, typography, and reading-width helpers."""

from __future__ import annotations

import tkinter as tk

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "BG_APP": "#0d1117",
        "BG_SIDEBAR": "#11161d",
        "BG_SURFACE": "#161b22",
        "BG_CARD": "#1c2128",
        "BG_HOVER": "#21262d",
        "BG_CODE": "#0b0f14",
        "BG_USER_BUBBLE": "#1a345e",
        "BORDER_SUBTLE": "#30363d",
        "ACCENT": "#3b82f6",
        "ACCENT_HOVER": "#2563eb",
        "SUCCESS": "#3fb950",
        "WARNING": "#d29922",
        "ERROR": "#f85149",
        "FG_PRIMARY": "#e6edf3",
        "FG_BODY": "#d0d7de",
        "FG_MUTED": "#8b949e",
        "FG_LINK": "#58a6ff",
        "CODE_INLINE": "#ffa657",
        "QUOTE_FG": "#a5b4fc",
    },
    "light": {
        "BG_APP": "#f6f8fa",
        "BG_SIDEBAR": "#eef1f5",
        "BG_SURFACE": "#ffffff",
        "BG_CARD": "#f0f3f7",
        "BG_HOVER": "#e2e7ee",
        "BG_CODE": "#f3f4f6",
        "BG_USER_BUBBLE": "#dbeafe",
        "BORDER_SUBTLE": "#d0d7de",
        "ACCENT": "#2563eb",
        "ACCENT_HOVER": "#1d4ed8",
        "SUCCESS": "#1a7f37",
        "WARNING": "#9a6700",
        "ERROR": "#cf222e",
        "FG_PRIMARY": "#1f2328",
        "FG_BODY": "#24292f",
        "FG_MUTED": "#57606a",
        "FG_LINK": "#0969da",
        "CODE_INLINE": "#953800",
        "QUOTE_FG": "#3730a3",
    },
}

BG_APP = PALETTES["dark"]["BG_APP"]
BG_SIDEBAR = PALETTES["dark"]["BG_SIDEBAR"]
BG_SURFACE = PALETTES["dark"]["BG_SURFACE"]
BG_CARD = PALETTES["dark"]["BG_CARD"]
BG_HOVER = PALETTES["dark"]["BG_HOVER"]
BG_CODE = PALETTES["dark"]["BG_CODE"]
BG_USER_BUBBLE = PALETTES["dark"]["BG_USER_BUBBLE"]
BORDER_SUBTLE = PALETTES["dark"]["BORDER_SUBTLE"]
ACCENT = PALETTES["dark"]["ACCENT"]
ACCENT_HOVER = PALETTES["dark"]["ACCENT_HOVER"]
SUCCESS = PALETTES["dark"]["SUCCESS"]
WARNING = PALETTES["dark"]["WARNING"]
ERROR = PALETTES["dark"]["ERROR"]
FG_PRIMARY = PALETTES["dark"]["FG_PRIMARY"]
FG_BODY = PALETTES["dark"]["FG_BODY"]
FG_MUTED = PALETTES["dark"]["FG_MUTED"]
FG_LINK = PALETTES["dark"]["FG_LINK"]

FONT_UI = "Segoe UI"
FONT_MONO = "Cascadia Code"
MAX_READING_PX = 860


def get_palette(theme_name: str = "dark") -> dict[str, str]:
    return PALETTES["light"] if str(theme_name).lower() == "light" else PALETTES["dark"]


def setup_chat_tags(text: tk.Text, theme_name: str = "dark") -> None:
    """Configure typographic hierarchy and Markdown tags for Dark or Light theme."""
    p = get_palette(theme_name)
    text.tag_config("ai_label", foreground=p["ACCENT"], font=(FONT_UI, 10, "bold"), spacing1=10, spacing3=2)
    text.tag_config("user_label", foreground=p["ACCENT"], font=(FONT_UI, 10, "bold"), justify=tk.LEFT, spacing1=10, spacing3=2)
    text.tag_config(
        "user_msg",
        foreground=p["FG_PRIMARY"],
        background=p["BG_USER_BUBBLE"],
        font=(FONT_UI, 12),
        lmargin1=14,
        lmargin2=14,
        rmargin=100,
        spacing1=8,
        spacing2=5,
        spacing3=8,
    )
    text.tag_config("ai_text", foreground=p["FG_BODY"], font=(FONT_UI, 12), spacing1=3, spacing2=6, spacing3=6)
    text.tag_config("ai_log", foreground=p["FG_MUTED"], font=(FONT_UI, 10), spacing1=2, spacing3=2)
    text.tag_config("success", foreground=p["SUCCESS"], font=(FONT_UI, 10), spacing1=2, spacing3=2)
    text.tag_config("error", foreground=p["ERROR"], font=(FONT_UI, 11), spacing1=4, spacing3=4)

    text.tag_config("md_h1", foreground=p["FG_PRIMARY"], font=(FONT_UI, 17, "bold"), spacing1=14, spacing3=6)
    text.tag_config("md_h2", foreground=p["FG_PRIMARY"], font=(FONT_UI, 15, "bold"), spacing1=12, spacing3=5)
    text.tag_config("md_h3", foreground=p["FG_PRIMARY"], font=(FONT_UI, 13, "bold"), spacing1=10, spacing3=4)
    text.tag_config("md_h4", foreground=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold"), spacing1=8, spacing3=3)
    text.tag_config("md_h5", foreground=p["FG_BODY"], font=(FONT_UI, 12, "bold"), spacing1=6, spacing3=2)
    text.tag_config("md_h6", foreground=p["FG_MUTED"], font=(FONT_UI, 11, "bold"), spacing1=6, spacing3=2)

    text.tag_config("md_bold", foreground=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold"))
    text.tag_config("md_italic", foreground=p["FG_BODY"], font=(FONT_UI, 12, "italic"))
    text.tag_config("md_bold_italic", foreground=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold italic"))
    text.tag_config("md_strike", foreground=p["FG_MUTED"], font=(FONT_UI, 12, "overstrike"))
    text.tag_config("md_code_inline", foreground=p["CODE_INLINE"], background=p["BG_CARD"], font=(FONT_MONO, 10))
    text.tag_config("md_quote", foreground=p["QUOTE_FG"], background=p["BG_SURFACE"], lmargin1=24, lmargin2=24, rmargin=24, spacing1=4, spacing3=4)
    text.tag_config("md_quote_actions", lmargin1=24, spacing1=0, spacing3=8)
    text.tag_config("md_hr", foreground=p["BORDER_SUBTLE"], font=(FONT_UI, 9), spacing1=6, spacing3=6)
    text.tag_config("md_table", foreground=p["FG_BODY"], background=p["BG_SURFACE"], font=(FONT_MONO, 10), spacing1=2, spacing2=2, spacing3=2)
    text.tag_config("md_link", foreground=p["FG_LINK"], font=(FONT_UI, 12, "underline"))

    for lvl in range(1, 5):
        indent = 18 + (lvl - 1) * 20
        text.tag_config(f"md_li_{lvl}", lmargin1=indent, lmargin2=indent + 14, spacing1=2, spacing2=4, spacing3=3)

    # Keep text selection clearly visible above all background-colored tags
    text.tag_config("sel", background="#2563eb", foreground="#ffffff")
    text.tag_raise("sel")


def extract_text_selection(widget: tk.Text, start: str = tk.SEL_FIRST, end: str = tk.SEL_LAST) -> str:
    """Extract selected text from a Tk Text widget, including copyable embedded sub-widgets."""
    chunks: list[str] = []
    try:
        for key, val, _idx in widget.dump(start, end, text=True, window=True):
            if key == "text":
                chunks.append(val)
            elif key == "window" and val:
                try:
                    sub = widget.nametowidget(val)
                    extra = getattr(sub, "copyable_text", "")
                    if extra:
                        chunks.append(str(extra))
                except Exception:
                    pass
    except tk.TclError:
        try:
            return widget.get(start, end)
        except tk.TclError:
            return ""
    if chunks:
        return "".join(chunks)
    try:
        return widget.get(start, end)
    except tk.TclError:
        return ""


def enable_readonly_text_copy(
    widget: tk.Text,
    *,
    root: tk.Misc | None = None,
    on_copied=None,
    copy_all_fn=None,
    theme_name: str = "dark",
) -> None:
    """Enable click-focus, highlight, Ctrl+C / Ctrl+A, and right-click Copy on read-only Tk Text."""
    widget.config(cursor="xterm", exportselection=True, selectbackground="#2563eb", selectforeground="#ffffff")
    widget.tag_config("sel", background="#2563eb", foreground="#ffffff")
    widget.tag_raise("sel")

    def _copy_text(txt: str) -> None:
        if not txt:
            return
        target = root or widget.winfo_toplevel()
        target.clipboard_clear()
        target.clipboard_append(txt)
        target.update_idletasks()
        if on_copied:
            on_copied(txt)

    def _copy_selection(_event=None) -> str:
        if widget.tag_ranges(tk.SEL):
            txt = extract_text_selection(widget, tk.SEL_FIRST, tk.SEL_LAST)
            _copy_text(txt)
        return "break"

    def _select_all(_event=None) -> str:
        widget.tag_add(tk.SEL, "1.0", "end-1c")
        widget.focus_set()
        return "break"

    def _on_click(_event=None) -> None:
        widget.focus_set()

    def _on_right_click(event) -> str:
        widget.focus_set()
        pal = get_palette(theme_name)
        old_menu = getattr(widget, "_copy_context_menu", None)
        if old_menu is not None:
            try:
                old_menu.destroy()
            except Exception:
                pass

        menu = tk.Menu(
            widget,
            tearoff=0,
            bg=pal["BG_CARD"],
            fg=pal["FG_PRIMARY"],
            activebackground=pal["ACCENT"],
            activeforeground="#ffffff",
            bd=0,
        )
        widget._copy_context_menu = menu  # type: ignore[attr-defined]

        has_sel = bool(widget.tag_ranges(tk.SEL))
        menu.add_command(
            label="Copy Selection  (Ctrl+C)",
            state=tk.NORMAL if has_sel else tk.DISABLED,
            command=lambda: _copy_selection(),
        )

        idx = widget.index(f"@{event.x},{event.y}")
        tags = widget.tag_names(idx)
        block_text = ""
        for btag in ("md_quote", "user_msg", "md_table"):
            if btag in tags:
                ranges = widget.tag_ranges(btag)
                for k in range(0, len(ranges), 2):
                    r_start, r_end = str(ranges[k]), str(ranges[k + 1])
                    if widget.compare(r_start, "<=", idx) and widget.compare(idx, "<=", r_end):
                        block_text = extract_text_selection(widget, r_start, r_end).strip()
                        break
                if block_text:
                    break
        if not block_text:
            block_text = widget.get(f"{idx} linestart", f"{idx} lineend").strip()

        menu.add_command(
            label="Copy Block / Line",
            state=tk.NORMAL if block_text else tk.DISABLED,
            command=lambda t=block_text: _copy_text(t),
        )
        menu.add_command(label="Select All  (Ctrl+A)", command=lambda: _select_all())
        if copy_all_fn is not None:
            menu.add_separator()
            menu.add_command(label="Copy Entire Conversation", command=copy_all_fn)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass
        return "break"

    widget.bind("<Button-1>", _on_click, add="+")
    widget.bind("<Control-c>", _copy_selection)
    widget.bind("<Control-C>", _copy_selection)
    widget.bind("<Control-Insert>", _copy_selection)
    widget.bind("<<Copy>>", _copy_selection)
    widget.bind("<Control-a>", _select_all)
    widget.bind("<Control-A>", _select_all)
    widget.bind("<Button-3>", _on_right_click)


def apply_reading_margins(text: tk.Text) -> None:
    """Keep chat text comfortably centered (~860px max width) on wide monitors."""
    w = text.winfo_width()
    if w <= 120:
        return
    pad = max(20, (w - MAX_READING_PX) // 2)
    text.configure(padx=pad)
