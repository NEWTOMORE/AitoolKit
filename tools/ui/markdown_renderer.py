"""Sanitized streaming-capable Markdown + Pygments code renderer for Tkinter Text."""

from __future__ import annotations

import re
import tkinter as tk
import webbrowser

from markdown_it import MarkdownIt
from pygments import lex
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.token import Token

from .theme import (
    BORDER_SUBTLE,
    FG_BODY,
    FONT_MONO,
    FONT_UI,
    enable_readonly_text_copy,
    get_palette,
)

_MD = MarkdownIt("gfm-like", {"html": False, "linkify": False, "breaks": True}).enable("table").enable("strikethrough")

_PYGMENTS_COLORS = {
    Token.Keyword: "#ff7b72",
    Token.Name.Function: "#d2a8ff",
    Token.Name.Class: "#ffa657",
    Token.String: "#a5d6ff",
    Token.Number: "#79c0ff",
    Token.Comment: "#8b949e",
    Token.Operator: "#ff7b72",
    Token.Name.Builtin: "#ffa657",
}

_SUPERSCRIPTS = str.maketrans("0123456789+-=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾")


def format_readable_math(text: str) -> str:
    """Convert common LaTeX math notation into clean readable Unicode without raw backslashes."""
    out = text
    out = re.sub(r"\$\$(.*?)\$\$", r"\n\1\n", out, flags=re.DOTALL)
    out = re.sub(r"(?<!\$)\$([^$\n]+?)\$(?!\$)", r"\1", out)
    out = re.sub(r"\\text\{([^{}]+)\}", r"\1", out)
    out = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"(\1)/(\2)", out)
    out = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", out)
    for src, dst in (
        (r"\times", "×"), (r"\cdot", "·"), (r"\div", "÷"), (r"\pm", "±"),
        (r"\pi", "π"), (r"\theta", "θ"), (r"\alpha", "α"), (r"\beta", "β"), (r"\tau", "τ"),
        (r"\le", "≤"), (r"\ge", "≥"), (r"\neq", "≠"), (r"\approx", "≈"),
        (r"\infty", "∞"), (r"\rightarrow", "→"), (r"\to", "→"),
    ):
        out = out.replace(src, dst)
    out = re.sub(r"\^([0-9]+)", lambda m: m.group(1).translate(_SUPERSCRIPTS), out)
    return out


def _tag_color_for_token(tok) -> str:
    cur = tok
    while cur:
        if cur in _PYGMENTS_COLORS:
            return _PYGMENTS_COLORS[cur]
        cur = cur.parent
    return FG_BODY


class CodeBlockWidget(tk.Frame):
    """Dark syntax-highlighted code block card with language badge and Copy button."""

    def __init__(self, master: tk.Text, code: str, lang: str, copy_fn, theme_name: str = "dark") -> None:
        pal = get_palette(theme_name)
        super().__init__(master, bg=pal["BG_CODE"], highlightbackground=pal["BORDER_SUBTLE"], highlightthickness=1)
        self.copyable_text = "\n" + code.rstrip("\n") + "\n"
        header = tk.Frame(self, bg=pal["BG_CARD"], height=28)
        header.pack(fill=tk.X)
        tk.Label(
            header, text=(lang or "code").upper(), bg=pal["BG_CARD"], fg=pal["FG_MUTED"],
            font=(FONT_UI, 8, "bold"), padx=10, pady=4,
        ).pack(side=tk.LEFT)
        btn = tk.Button(
            header, text="⧉ Copy Code", bg=pal["BG_CARD"], fg=pal["FG_MUTED"],
            activebackground=pal["BORDER_SUBTLE"], activeforeground=pal["FG_PRIMARY"],
            bd=0, padx=10, pady=3, font=(FONT_UI, 8), cursor="hand2",
        )
        btn.config(command=lambda: copy_fn(code, btn, "⧉ Copy Code"))
        btn.pack(side=tk.RIGHT)

        lines = code.rstrip("\n").splitlines() or [""]
        h_scroll = tk.Scrollbar(self, orient=tk.HORIZONTAL)
        box = tk.Text(
            self, bg=pal["BG_CODE"], fg=pal["FG_BODY"], bd=0, padx=12, pady=10,
            font=(FONT_MONO, 10), height=min(24, max(2, len(lines))),
            width=82, wrap=tk.NONE, relief=tk.FLAT, xscrollcommand=h_scroll.set,
        )
        box.pack(fill=tk.X, expand=True)
        if any(len(ln) > 78 for ln in lines):
            h_scroll.config(command=box.xview)
            h_scroll.pack(fill=tk.X)

        try:
            lexer = get_lexer_by_name(lang) if lang else TextLexer()
        except Exception:
            lexer = TextLexer()

        for tok, val in lex(code.rstrip("\n"), lexer):
            color = _tag_color_for_token(tok)
            tname = f"tok_{color}"
            box.tag_config(tname, foreground=color)
            box.insert(tk.END, val, tname)
        box.config(state=tk.DISABLED)
        enable_readonly_text_copy(box, root=master.winfo_toplevel(), theme_name=theme_name)
        box.tag_raise("sel")


class MarkdownRenderer:
    """Render sanitized GFM Markdown directly into a Tkinter Text widget."""

    def __init__(self, text_widget: tk.Text, copy_fn, theme_name: str = "dark") -> None:
        self.text = text_widget
        self.copy_fn = copy_fn
        self.theme_name = theme_name
        self._link_counter = 0

    def _insert_inline(self, children, base_tags: tuple[str, ...]) -> None:
        if not children:
            return
        stack: list[str] = list(base_tags)
        active_url: str | None = None

        for tok in children:
            t = tok.type
            if t == "text":
                self._emit_text(format_readable_math(tok.content), tuple(stack), active_url)
            elif t == "softbreak":
                self.text.insert(tk.END, "\n", tuple(stack))
            elif t == "hardbreak":
                self.text.insert(tk.END, "\n", tuple(stack))
            elif t == "code_inline":
                self.text.insert(tk.END, f" {tok.content} ", tuple(stack) + ("md_code_inline",))
            elif t == "strong_open":
                stack.append("md_bold_italic" if "md_italic" in stack else "md_bold")
            elif t == "strong_close":
                stack = [x for x in stack if x not in ("md_bold", "md_bold_italic")]
            elif t == "em_open":
                stack.append("md_bold_italic" if "md_bold" in stack else "md_italic")
            elif t == "em_close":
                stack = [x for x in stack if x not in ("md_italic", "md_bold_italic")]
            elif t == "s_open":
                stack.append("md_strike")
            elif t == "s_close":
                stack = [x for x in stack if x != "md_strike"]
            elif t == "link_open":
                active_url = str(tok.attrGet("href") or "")
                if active_url.startswith(("http://", "https://")):
                    self._link_counter += 1
                    ltag = f"md_url_{self._link_counter}"
                    self.text.tag_config(ltag, foreground="#58a6ff", font=(FONT_UI, 12, "underline"))
                    self.text.tag_raise("sel")
                    self.text.tag_bind(ltag, "<Button-1>", lambda _e, u=active_url: webbrowser.open(u))
                    self.text.tag_bind(ltag, "<Enter>", lambda _e: self.text.config(cursor="hand2"))
                    self.text.tag_bind(ltag, "<Leave>", lambda _e: self.text.config(cursor="xterm"))
                    stack.append(ltag)
            elif t == "link_close":
                active_url = None
                stack = [x for x in stack if not x.startswith("md_url_")]

    def _emit_text(self, content: str, tags: tuple[str, ...], active_url: str | None) -> None:
        if active_url or not re.search(r"https?://\S+", content):
            self.text.insert(tk.END, content, tags)
            return
        pos = 0
        for m in re.finditer(r"https?://[^\s\)\]>]+", content):
            if m.start() > pos:
                self.text.insert(tk.END, content[pos:m.start()], tags)
            url = m.group(0)
            self._link_counter += 1
            ltag = f"md_url_{self._link_counter}"
            self.text.tag_config(ltag, foreground="#58a6ff", font=(FONT_UI, 12, "underline"))
            self.text.tag_raise("sel")
            self.text.tag_bind(ltag, "<Button-1>", lambda _e, u=url: webbrowser.open(u))
            self.text.tag_bind(ltag, "<Enter>", lambda _e: self.text.config(cursor="hand2"))
            self.text.tag_bind(ltag, "<Leave>", lambda _e: self.text.config(cursor="xterm"))
            self.text.insert(tk.END, url, tags + (ltag,))
            pos = m.end()
        if pos < len(content):
            self.text.insert(tk.END, content[pos:], tags)

    def render(self, markdown_text: str, *, streaming: bool = False) -> None:
        """Parse and insert sanitized Markdown into self.text at tk.END."""
        tokens = _MD.parse(markdown_text or "")
        i = 0
        list_stack: list[tuple[str, int]] = []  # ('ul'|'ol', counter)
        quote_depth = 0
        quote_start_idx: str | None = None
        heading_tag: str | None = None

        while i < len(tokens):
            tok = tokens[i]
            t = tok.type

            if t == "heading_open":
                lvl = min(6, max(1, int(tok.tag[1:])))
                heading_tag = f"md_h{lvl}"
            elif t == "heading_close":
                heading_tag = None
                self.text.insert(tk.END, "\n")
            elif t == "bullet_list_open":
                list_stack.append(("ul", 0))
            elif t == "bullet_list_close":
                if list_stack:
                    list_stack.pop()
                if not list_stack:
                    self.text.insert(tk.END, "\n")
            elif t == "ordered_list_open":
                start = int(tok.attrGet("start") or 1)
                list_stack.append(("ol", start - 1))
            elif t == "ordered_list_close":
                if list_stack:
                    list_stack.pop()
                if not list_stack:
                    self.text.insert(tk.END, "\n")
            elif t == "list_item_open":
                if list_stack:
                    kind, num = list_stack[-1]
                    depth = min(4, len(list_stack))
                    ltag = f"md_li_{depth}"
                    if kind == "ol":
                        num += 1
                        list_stack[-1] = (kind, num)
                        bullet = f"{num}. "
                    else:
                        glyphs = ("• ", "◦ ", "▪ ", "– ")
                        bullet = glyphs[depth - 1]
                    self.text.insert(tk.END, bullet, ("ai_text", ltag))
            elif t == "list_item_close":
                pass
            elif t == "blockquote_open":
                if quote_depth == 0:
                    quote_start_idx = self.text.index("end-1c")
                quote_depth += 1
            elif t == "blockquote_close":
                quote_depth = max(0, quote_depth - 1)
                if quote_depth == 0 and quote_start_idx is not None:
                    quote_txt = self.text.get(quote_start_idx, "end-1c").strip()
                    quote_start_idx = None
                    if quote_txt and not streaming:
                        pal = get_palette(self.theme_name)
                        qbar = tk.Frame(self.text, bg=pal["BG_APP"])
                        qbar.copyable_text = ""  # type: ignore[attr-defined]
                        qbtn = tk.Button(
                            qbar,
                            text="⧉ Copy Block",
                            bg=pal["BG_CARD"],
                            fg=pal["FG_MUTED"],
                            activebackground=pal["BG_HOVER"],
                            activeforeground=pal["FG_PRIMARY"],
                            bd=0,
                            padx=9,
                            pady=2,
                            font=(FONT_UI, 8, "bold"),
                            cursor="hand2",
                        )
                        qbtn.config(command=lambda txt=quote_txt, b=qbtn: self.copy_fn(txt, b, "⧉ Copy Block"))
                        qbtn.pack(side=tk.LEFT)
                        self.text.window_create(tk.END, window=qbar)
                        self.text.insert(tk.END, "\n", ("md_quote_actions",))
                    elif quote_txt:
                        self.text.insert(tk.END, "\n")
            elif t == "paragraph_close":
                self.text.insert(tk.END, "\n" if (list_stack or quote_depth > 0) else "\n\n")
            elif t == "hr":
                self.text.insert(tk.END, "─" * 52 + "\n", ("md_hr",))
            elif t in ("fence", "code_block"):
                lang = (tok.info or "").strip().split()[0] if tok.info else ""
                card = CodeBlockWidget(self.text, tok.content or "", lang, self.copy_fn, theme_name=self.theme_name)
                self.text.window_create(tk.END, window=card)
                self.text.insert(tk.END, "\n\n")
            elif t == "table_open":
                i = self._render_table(tokens, i)
            elif t == "inline":
                tags: list[str] = [heading_tag] if heading_tag else ["ai_text"]
                if list_stack:
                    tags.append(f"md_li_{min(4, len(list_stack))}")
                if quote_depth > 0:
                    tags.append("md_quote")
                self._insert_inline(tok.children, tuple(tags))

            i += 1

        try:
            self.text.tag_raise("sel")
        except tk.TclError:
            pass

    def _render_table(self, tokens, start_idx: int) -> int:
        rows: list[list[str]] = []
        cur_row: list[str] = []
        i = start_idx + 1
        while i < len(tokens) and tokens[i].type != "table_close":
            t = tokens[i].type
            if t == "tr_open":
                cur_row = []
            elif t == "tr_close":
                rows.append(cur_row)
            elif t == "inline":
                cur_row.append(format_readable_math(tokens[i].content or "").strip())
            i += 1

        if rows:
            ncols = max(len(r) for r in rows)
            widths = [max((len(r[c]) if c < len(r) else 0) for r in rows) for c in range(ncols)]
            widths = [max(3, min(36, w)) for w in widths]
            for r_idx, r in enumerate(rows):
                padded = [((r[c] if c < len(r) else "")[:widths[c]]).ljust(widths[c]) for c in range(ncols)]
                line = " │ ".join(padded)
                self.text.insert(tk.END, f" {line}\n", ("md_table", "md_bold") if r_idx == 0 else ("md_table",))
                if r_idx == 0:
                    sep = "─┼─".join("─" * w for w in widths)
                    self.text.insert(tk.END, f" {sep}\n", ("md_table",))
            self.text.insert(tk.END, "\n")
        return i
