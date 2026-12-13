"""Scrollable Conversation & Project sidebar with Pinned, Projects, Recents, Archived, Trash & Export."""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from memory.conversation_store import (
    delete_project,
    export_conversation_json,
    export_conversation_markdown,
    list_conversations,
    list_projects,
    move_to_project,
    move_to_trash,
    permanently_delete_conversation,
    rename_conversation,
    rename_project,
    restore_from_trash,
    search_conversations,
    set_archived,
    set_permanent,
    set_pinned,
)
from .theme import FONT_UI, get_palette


class ConversationSidebar(tk.Frame):
    """Scrollable Pinned / Projects / Recents / Archived / Trash / FTS5 Search sidebar panel."""

    def __init__(
        self,
        parent: tk.Widget,
        *,
        on_open_conv,
        on_new_chat,
        on_select_project_dir,
        on_pick_project_dialog,
        theme_name: str = "dark",
    ) -> None:
        self.pal = get_palette(theme_name)
        super().__init__(parent, bg=self.pal["BG_SIDEBAR"])
        self.on_open_conv = on_open_conv
        self.on_new_chat = on_new_chat
        self.on_select_project_dir = on_select_project_dir
        self.on_pick_project_dialog = on_pick_project_dialog

        self.active_conv_id: str = ""
        self.active_project_id: str = ""
        self._collapsed_sections = {
            "pinned": False,
            "projects": False,
            "recents": False,
            "archived": True,
            "trashed": True,
        }

        search_wrap = tk.Frame(self, bg=self.pal["BG_SIDEBAR"], padx=10, pady=4)
        search_wrap.pack(fill=tk.X)
        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(
            search_wrap,
            textvariable=self.search_var,
            bg=self.pal["BG_CARD"],
            fg=self.pal["FG_PRIMARY"],
            insertbackground=self.pal["FG_PRIMARY"],
            bd=0,
            highlightthickness=1,
            highlightbackground=self.pal["BORDER_SUBTLE"],
            font=(FONT_UI, 9),
        )
        self.search_entry.pack(fill=tk.X, ipady=5, padx=2)
        self._set_search_placeholder()
        self.search_entry.bind("<FocusIn>", self._on_search_focus_in)
        self.search_entry.bind("<FocusOut>", self._on_search_focus_out)
        self.search_var.trace_add("write", lambda *_: self._on_search_changed())

        scroll_host = tk.Frame(self, bg=self.pal["BG_SIDEBAR"])
        scroll_host.pack(fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(scroll_host, bg=self.pal["BG_SIDEBAR"], bd=0, highlightthickness=0)
        self.vbar = tk.Scrollbar(scroll_host, orient=tk.VERTICAL, command=self.canvas.yview, width=8)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.vbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.inner = tk.Frame(self.canvas, bg=self.pal["BG_SIDEBAR"], padx=8)
        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win_id, width=e.width))
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units"))

        self.refresh()

    def apply_theme(self, theme_name: str) -> None:
        self.pal = get_palette(theme_name)
        self.configure(bg=self.pal["BG_SIDEBAR"])
        self.canvas.configure(bg=self.pal["BG_SIDEBAR"])
        self.inner.configure(bg=self.pal["BG_SIDEBAR"])
        self.search_entry.configure(
            bg=self.pal["BG_CARD"], fg=self.pal["FG_PRIMARY"], highlightbackground=self.pal["BORDER_SUBTLE"]
        )
        self.refresh()

    def _set_search_placeholder(self) -> None:
        self._search_ph = True
        self.search_entry.delete(0, tk.END)
        self.search_entry.insert(0, "Search chats (FTS5)...")
        self.search_entry.config(fg=self.pal["FG_MUTED"])

    def _on_search_focus_in(self, _e=None) -> None:
        if getattr(self, "_search_ph", False):
            self._search_ph = False
            self.search_entry.delete(0, tk.END)
            self.search_entry.config(fg=self.pal["FG_PRIMARY"])

    def _on_search_focus_out(self, _e=None) -> None:
        if not self.search_entry.get().strip():
            self._set_search_placeholder()

    def _on_search_changed(self) -> None:
        if getattr(self, "_search_ph", False):
            return
        self.refresh()

    def set_active_conversation(self, conv_id: str) -> None:
        self.active_conv_id = conv_id
        self.refresh()

    def _toggle_section(self, key: str) -> None:
        self._collapsed_sections[key] = not self._collapsed_sections[key]
        self.refresh()

    def refresh(self) -> None:
        p = self.pal
        for w in self.inner.winfo_children():
            w.destroy()

        raw_q = "" if getattr(self, "_search_ph", True) else self.search_var.get().strip()
        if raw_q:
            hits = search_conversations(raw_q, limit=40)
            self._render_header(f"SEARCH RESULTS ({len(hits)})", None)
            if not hits:
                tk.Label(self.inner, text="No matching chats", bg=p["BG_SIDEBAR"], fg=p["FG_MUTED"], font=(FONT_UI, 9)).pack(anchor="w", padx=8, pady=4)
            else:
                for c in hits:
                    self._render_conv_row(c)
            return

        pinned = list_conversations(section="pinned", limit=30)
        if pinned:
            self._render_header("PINNED", "pinned")
            if not self._collapsed_sections["pinned"]:
                for c in pinned:
                    self._render_conv_row(c, prefix="📌 ")

        self._render_header("PROJECTS", "projects", action_text="+ Add", action_cmd=self.on_pick_project_dialog)
        if not self._collapsed_sections["projects"]:
            for proj in list_projects():
                self._render_project_block(proj)

        recents = list_conversations(section="recents", limit=40)
        self._render_header("RECENTS", "recents")
        if not self._collapsed_sections["recents"]:
            if not recents:
                tk.Label(self.inner, text="No recent chats yet", bg=p["BG_SIDEBAR"], fg=p["FG_MUTED"], font=(FONT_UI, 9)).pack(anchor="w", padx=8, pady=4)
            else:
                for c in recents:
                    self._render_conv_row(c)

        archived = list_conversations(section="archived", limit=30)
        if archived:
            self._render_header(f"ARCHIVED ({len(archived)})", "archived")
            if not self._collapsed_sections["archived"]:
                for c in archived:
                    self._render_conv_row(c, prefix="📦 ", kind="archived")

        trashed = list_conversations(section="trashed", limit=30)
        if trashed:
            self._render_header(f"TRASH ({len(trashed)})", "trashed")
            if not self._collapsed_sections["trashed"]:
                for c in trashed:
                    self._render_conv_row(c, prefix="🗑 ", kind="trashed")

    def _render_header(self, label: str, section_key: str | None, action_text: str = "", action_cmd=None) -> None:
        p = self.pal
        row = tk.Frame(self.inner, bg=p["BG_SIDEBAR"])
        row.pack(fill=tk.X, pady=(10, 2), padx=4)
        arrow = ""
        if section_key:
            arrow = "▸ " if self._collapsed_sections.get(section_key) else "▾ "
        lbl = tk.Label(row, text=f"{arrow}{label}", bg=p["BG_SIDEBAR"], fg=p["FG_MUTED"], font=(FONT_UI, 8, "bold"), cursor="hand2" if section_key else "")
        lbl.pack(side=tk.LEFT)
        if section_key:
            lbl.bind("<Button-1>", lambda _e, k=section_key: self._toggle_section(k))
        if action_text and action_cmd:
            tk.Button(
                row, text=action_text, command=action_cmd,
                bg=p["BG_SIDEBAR"], fg=p["ACCENT"], bd=0, font=(FONT_UI, 8, "bold"), cursor="hand2",
            ).pack(side=tk.RIGHT)

    def _render_project_block(self, proj: dict) -> None:
        p = self.pal
        is_active = proj["id"] == self.active_project_id
        bg = p["BG_HOVER"] if is_active else p["BG_SIDEBAR"]
        row = tk.Frame(self.inner, bg=bg)
        row.pack(fill=tk.X, pady=1)

        btn = tk.Button(
            row,
            text=f"{proj.get('icon') or '📁'}  {proj['name']}",
            command=lambda pr=proj: self._select_project(pr),
            bg=bg, fg=p["FG_PRIMARY"] if is_active else p["FG_BODY"],
            activebackground=p["BG_HOVER"], activeforeground=p["FG_PRIMARY"],
            bd=0, anchor="w", padx=8, pady=5, font=(FONT_UI, 9, "bold" if is_active else "normal"), cursor="hand2",
        )
        btn.pack(side=tk.LEFT, fill=tk.X, expand=True)
        btn.bind("<Button-3>", lambda e, pr=proj: self._project_context_menu(e, pr))

        menu_btn = tk.Button(
            row, text="⋯", command=lambda pr=proj, b=row: self._project_context_menu_btn(b, pr),
            bg=bg, fg=p["FG_MUTED"], bd=0, padx=6, font=(FONT_UI, 9), cursor="hand2",
        )
        menu_btn.pack(side=tk.RIGHT)

        if is_active:
            proj_convs = list_conversations(section="project", project_id=proj["id"], limit=20)
            for c in proj_convs:
                self._render_conv_row(c, indent=14)

    def _select_project(self, proj: dict) -> None:
        self.active_project_id = proj["id"]
        if proj.get("workspace_dir") and os.path.isdir(proj["workspace_dir"]):
            self.on_select_project_dir(proj["workspace_dir"])
        self.refresh()

    def _render_conv_row(self, conv: dict, prefix: str = "", indent: int = 2, kind: str = "active") -> None:
        p = self.pal
        is_active = conv["id"] == self.active_conv_id
        bg = p["BG_CARD"] if is_active else p["BG_SIDEBAR"]
        row = tk.Frame(self.inner, bg=bg)
        row.pack(fill=tk.X, pady=1, padx=(indent, 0))

        title = f"{prefix}{conv['title']}"
        if len(title) > 27:
            title = title[:25] + "…"
        btn = tk.Button(
            row,
            text=title,
            command=lambda cid=conv["id"]: self.on_open_conv(cid),
            bg=bg, fg=p["FG_PRIMARY"] if is_active else p["FG_BODY"],
            activebackground=p["BG_HOVER"], activeforeground=p["FG_PRIMARY"],
            bd=0, anchor="w", padx=8, pady=5, font=(FONT_UI, 9, "bold" if is_active else "normal"), cursor="hand2",
        )
        btn.pack(side=tk.LEFT, fill=tk.X, expand=True)
        btn.bind("<Button-3>", lambda e, c=conv, k=kind: self._conv_context_menu(e, c, k))

        dots = tk.Button(
            row, text="⋯", command=lambda c=conv, b=row, k=kind: self._conv_context_menu_btn(b, c, k),
            bg=bg, fg=p["FG_MUTED"], bd=0, padx=5, font=(FONT_UI, 9), cursor="hand2",
        )
        dots.pack(side=tk.RIGHT)

    def _conv_context_menu_btn(self, widget: tk.Widget, conv: dict, kind: str = "active") -> None:
        x = widget.winfo_rootx() + widget.winfo_width() - 10
        y = widget.winfo_rooty() + widget.winfo_height()
        self._show_conv_menu(x, y, conv, kind)

    def _conv_context_menu(self, event: tk.Event, conv: dict, kind: str = "active") -> None:
        self._show_conv_menu(event.x_root, event.y_root, conv, kind)

    def _show_conv_menu(self, x: int, y: int, conv: dict, kind: str = "active") -> None:
        menu = tk.Menu(self, tearoff=0)
        cid = conv["id"]
        if kind == "trashed":
            menu.add_command(label="Restore from Trash", command=lambda: (restore_from_trash(cid), self.refresh()))
            menu.add_command(label="Delete Permanently...", command=lambda: self._purge_conv_ui(conv))
            menu.tk_popup(x, y)
            return

        menu.add_command(label="Rename...", command=lambda: self._rename_conv_ui(conv))
        menu.add_command(
            label="Unpin" if conv["pinned"] else "Pin",
            command=lambda: (set_pinned(cid, not bool(conv["pinned"])), self.refresh()),
        )
        if kind == "archived":
            menu.add_command(label="Unarchive", command=lambda: (set_archived(cid, False), self.refresh()))
        else:
            menu.add_command(label="Archive", command=lambda: (set_archived(cid, True), self.refresh()))
        menu.add_command(
            label="Allow Auto-Expire" if conv.get("is_permanent") else "Mark Permanent (No Expire)",
            command=lambda: (set_permanent(cid, not bool(conv.get("is_permanent"))), self.refresh()),
        )

        proj_sub = tk.Menu(menu, tearoff=0)
        proj_sub.add_command(label="(No Project)", command=lambda: (move_to_project(cid, None), self.refresh()))
        for pr in list_projects():
            proj_sub.add_command(label=pr["name"], command=lambda pid=pr["id"]: (move_to_project(cid, pid), self.refresh()))
        menu.add_cascade(label="Move to Project", menu=proj_sub)

        exp_sub = tk.Menu(menu, tearoff=0)
        exp_sub.add_command(label="Export as Markdown (.md)...", command=lambda: self._export_conv(conv, "md"))
        exp_sub.add_command(label="Export as JSON (.json)...", command=lambda: self._export_conv(conv, "json"))
        menu.add_cascade(label="Export", menu=exp_sub)

        menu.add_separator()
        menu.add_command(label="Move to Trash", command=lambda: self._trash_conv_ui(conv))
        menu.tk_popup(x, y)

    def _export_conv(self, conv: dict, fmt: str) -> None:
        ext = ".md" if fmt == "md" else ".json"
        safe_title = "".join(c if c.isalnum() or c in (" ", "_", "-") else "_" for c in conv["title"])[:40].strip() or conv["id"]
        path = filedialog.asksaveasfilename(
            title=f"Export Conversation ({fmt.upper()})",
            defaultextension=ext,
            initialfile=f"{safe_title}{ext}",
            filetypes=[(f"{fmt.upper()} files", f"*{ext}")],
            parent=self,
        )
        if not path:
            return
        if fmt == "md":
            export_conversation_markdown(conv["id"], path)
        else:
            export_conversation_json(conv["id"], path)
        messagebox.showinfo("Exported", f"Conversation exported to:\n{path}", parent=self)

    def _rename_conv_ui(self, conv: dict) -> None:
        new_t = simpledialog.askstring("Rename Conversation", "Conversation title:", initialvalue=conv["title"], parent=self)
        if new_t and new_t.strip():
            rename_conversation(conv["id"], new_t.strip())
            self.refresh()

    def _trash_conv_ui(self, conv: dict) -> None:
        if messagebox.askyesno("Move to Trash", f"Move '{conv['title']}' to Trash (7-day recovery window)?", parent=self):
            move_to_trash(conv["id"])
            if conv["id"] == self.active_conv_id:
                self.on_new_chat()
            else:
                self.refresh()

    def _purge_conv_ui(self, conv: dict) -> None:
        if messagebox.askyesno("Permanent Delete", f"Permanently delete '{conv['title']}'?", parent=self):
            permanently_delete_conversation(conv["id"])
            if conv["id"] == self.active_conv_id:
                self.on_new_chat()
            else:
                self.refresh()

    def _project_context_menu_btn(self, widget: tk.Widget, proj: dict) -> None:
        x = widget.winfo_rootx() + widget.winfo_width() - 10
        y = widget.winfo_rooty() + widget.winfo_height()
        self._show_proj_menu(x, y, proj)

    def _project_context_menu(self, event: tk.Event, proj: dict) -> None:
        self._show_proj_menu(event.x_root, event.y_root, proj)

    def _show_proj_menu(self, x: int, y: int, proj: dict) -> None:
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="New Chat in Project", command=lambda: self.on_new_chat(project_id=proj["id"]))
        menu.add_command(label="Rename Project...", command=lambda: self._rename_proj_ui(proj))
        if proj.get("workspace_dir") and os.path.isdir(proj["workspace_dir"]):
            menu.add_command(label="Open Workspace Folder", command=lambda: os.startfile(proj["workspace_dir"]))
        menu.add_separator()
        menu.add_command(label="Delete Project...", command=lambda: self._delete_proj_ui(proj))
        menu.tk_popup(x, y)

    def _rename_proj_ui(self, proj: dict) -> None:
        new_n = simpledialog.askstring("Rename Project", "Project name:", initialvalue=proj["name"], parent=self)
        if new_n and new_n.strip():
            rename_project(proj["id"], new_n.strip())
            self.refresh()

    def _delete_proj_ui(self, proj: dict) -> None:
        if messagebox.askyesno(
            "Delete Project",
            f"Remove project '{proj['name']}' from sidebar?\n(Its conversations will remain intact under Recents.)",
            parent=self,
        ):
            delete_project(proj["id"])
            if proj["id"] == self.active_project_id:
                self.active_project_id = ""
            self.refresh()
