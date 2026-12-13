"""Persistent Memory & Learning viewer/editor/import/export dialog for AI Toolkit."""

from __future__ import annotations

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from memory.memory_storage import (
    CATEGORIES,
    add_or_update_memory,
    delete_memory,
    export_memories_json,
    import_memories_json,
    list_memories,
    update_memory_by_id,
)
from storage.storage_manager import load_settings
from .theme import FONT_UI, get_palette


class MemoryDialog(tk.Toplevel):
    """Modal dialog to inspect, add, edit, delete, export, or import SQLite memories."""

    def __init__(self, parent: tk.Tk, project_dir: str = "") -> None:
        super().__init__(parent)
        self.settings = load_settings()
        self.pal = get_palette(self.settings.get("theme", "dark"))
        p = self.pal
        self.title("Persistent Memory & Learning")
        self.configure(bg=p["BG_APP"])
        self.geometry("820x540")
        self.minsize(640, 420)
        self.transient(parent)
        self.project_dir = project_dir
        self._rows: list[dict] = []

        hdr = tk.Frame(self, bg=p["BG_SURFACE"], padx=14, pady=10)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr, text="Persistent Memory (Local SQLite — External Harness Storage)",
            bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 11, "bold"),
        ).pack(side=tk.LEFT)

        self.cat_var = tk.StringVar(value="All")
        ttk.Combobox(
            hdr, textvariable=self.cat_var, values=["All", *CATEGORIES],
            width=14, state="readonly", font=(FONT_UI, 9),
        ).pack(side=tk.RIGHT)
        self.cat_var.trace_add("write", lambda *_: self.reload())

        self.listbox = tk.Listbox(
            self, bg=p["BG_SURFACE"], fg=p["FG_BODY"], selectbackground=p["ACCENT"], selectforeground="#ffffff",
            bd=0, highlightthickness=1, highlightbackground=p["BORDER_SUBTLE"],
            font=(FONT_UI, 10), activestyle="none",
        )
        self.listbox.pack(fill=tk.BOTH, expand=True, padx=14, pady=10)

        btns = tk.Frame(self, bg=p["BG_APP"], padx=14, pady=10)
        btns.pack(fill=tk.X)
        for text, cmd, bg in (
            ("+ Add", self._on_add, p["ACCENT"]),
            ("✎ Edit", self._on_edit, p["BG_CARD"]),
            ("🗑 Delete", self._on_delete, "#3b1d22"),
            ("Export JSON", self._on_export, p["BG_CARD"]),
            ("Import JSON", self._on_import, p["BG_CARD"]),
        ):
            tk.Button(
                btns, text=text, command=cmd, bg=bg, fg="#ffffff" if bg != p["BG_CARD"] else p["FG_PRIMARY"],
                bd=0, padx=11, pady=6, font=(FONT_UI, 9, "bold"), cursor="hand2",
            ).pack(side=tk.LEFT, padx=(0, 7))

        tk.Button(
            btns, text="Close", command=self.destroy, bg=p["BG_CARD"], fg=p["FG_MUTED"],
            bd=0, padx=12, pady=6, font=(FONT_UI, 9), cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.reload()
        self.grab_set()

    def reload(self) -> None:
        cat = "" if self.cat_var.get() == "All" else self.cat_var.get()
        self._rows = list_memories(category=cat, project_dir=None, limit=300)
        self.listbox.delete(0, tk.END)
        for r in self._rows:
            proj = " [Project]" if r["project_dir"] else ""
            conf = int(round(float(r.get("confidence", 0.85)) * 100))
            upd = str(r.get("updated_at") or "")[:10]
            self.listbox.insert(tk.END, f"[{r['category']}]{proj} ({conf}% · {upd}) {r['content']}")

    def _selected_row(self) -> dict | None:
        sel = self.listbox.curselection()
        if not sel:
            return None
        return self._rows[sel[0]]

    def _on_add(self) -> None:
        content = simpledialog.askstring("Add Memory", "Enter preference, fact, or instruction to remember:", parent=self)
        if not content or not content.strip():
            return
        cat = self.cat_var.get()
        if cat == "All":
            cat = "preference"
        add_or_update_memory(cat, content.strip(), source_type="user_provided", confidence=0.95)
        self.reload()

    def _on_edit(self) -> None:
        row = self._selected_row()
        if not row:
            return
        updated = simpledialog.askstring("Edit Memory", "Update memory text:", initialvalue=row["content"], parent=self)
        if updated and updated.strip():
            update_memory_by_id(row["id"], updated.strip())
            self.reload()

    def _on_delete(self) -> None:
        row = self._selected_row()
        if not row:
            return
        if messagebox.askyesno("Delete Memory", f"Delete this memory?\n\n{row['content']}", parent=self):
            delete_memory(row["id"])
            self.reload()

    def _on_export(self) -> None:
        out_path = filedialog.asksaveasfilename(
            title="Export Memories as JSON",
            defaultextension=".json",
            initialfile="ai_toolkit_memories.json",
            filetypes=[("JSON files", "*.json")],
            parent=self,
        )
        if not out_path:
            return
        cnt = export_memories_json(out_path)
        messagebox.showinfo("Export Complete", f"Exported {cnt} memory item(s) to:\n{out_path}", parent=self)

    def _on_import(self) -> None:
        in_path = filedialog.askopenfilename(
            title="Import Memories from JSON",
            filetypes=[("JSON files", "*.json")],
            parent=self,
        )
        if not in_path:
            return
        try:
            stats = import_memories_json(in_path)
            self.reload()
            messagebox.showinfo(
                "Import Complete",
                f"Inserted: {stats['inserted']}, Updated: {stats['updated']}, Duplicates skipped: {stats['duplicate']}",
                parent=self,
            )
        except Exception as exc:
            messagebox.showerror("Import Error", f"Could not import memories:\n{exc}", parent=self)
