"""Model Library, Live Hugging Face Discovery, Comparison, Role Routing, Staged Install & Rollback UI."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext, simpledialog, ttk

from core.inference_engine import get_engine, smoke_test_model
from models_hub.discovery import (
    compare_candidate_with_installed,
    discover_models,
    get_audio_voice_music_catalog,
)
from models_hub.installer import (
    activate_model_for_role,
    get_model_download_state,
    install_candidate_staged,
    rollback_model_role,
)
from models_hub.registry import (
    ROLES,
    record_benchmark,
    sync_installed_models,
    update_model_config,
)
from storage.storage_manager import check_storage_budget, get_storage_stats, load_settings
from .theme import FONT_MONO, FONT_UI, enable_readonly_text_copy, get_palette


def _fmt_eta(sec: float) -> str:
    if sec < 0:
        return "--:--"
    if sec >= 3600:
        return f"{int(sec // 3600)}h {int((sec % 3600) // 60):02d}m"
    if sec >= 60:
        return f"{int(sec // 60)}m {int(sec % 60):02d}s"
    return f"{int(round(sec))}s"


class ModelLibraryDialog(tk.Toplevel):
    """Comprehensive Local Model Manager: Installed, Live HF Discovery, Voice/Music Catalogs."""

    def __init__(self, parent: tk.Tk, *, on_models_changed=None, on_download_progress=None) -> None:
        super().__init__(parent)
        self._parent = parent
        self.on_models_changed = on_models_changed
        self.on_download_progress = on_download_progress
        self.settings = load_settings()
        self.pal = get_palette(self.settings.get("theme", "dark"))
        p = self.pal

        self.title("AI Toolkit — Model Library & Live Discovery")
        self.geometry("1000x760")
        self.minsize(840, 620)
        self.transient(parent)
        self.configure(bg=p["BG_APP"])

        self._reg: dict = {}
        self._installed_llms: list[dict] = []
        self._discovered_items: list[dict] = []
        self._current_gguf_entries: list[dict] = []
        self._dl_active = False
        self._dl_cancel_event = threading.Event()
        self._dl_indeterminate = False
        self._last_download_candidate: dict | None = None
        self._last_download_role: str = "general"

        pb_style = ttk.Style(self)
        pb_style.configure(
            "Download.Horizontal.TProgressbar",
            troughcolor=p["BG_CODE"],
            background=p["ACCENT"],
            bordercolor=p["BORDER_SUBTLE"],
            lightcolor=p["ACCENT"],
            darkcolor=p["ACCENT"],
            thickness=16,
        )

        # Pinned Download Progress Panel (always visible at bottom across all tabs)
        self._build_download_panel()

        nb = ttk.Notebook(self)
        nb.pack(fill=tk.BOTH, expand=True, padx=12, pady=(12, 8))

        self.tab_installed = tk.Frame(nb, bg=p["BG_SURFACE"], padx=14, pady=12)
        self.tab_discover = tk.Frame(nb, bg=p["BG_SURFACE"], padx=14, pady=12)
        self.tab_audio = tk.Frame(nb, bg=p["BG_SURFACE"], padx=14, pady=12)

        nb.add(self.tab_installed, text="  Installed Models & Roles  ")
        nb.add(self.tab_discover, text="  Discover Models (Live Hugging Face)  ")
        nb.add(self.tab_audio, text="  Voice & Music Models  ")

        self._build_installed_tab()
        self._build_discover_tab()
        self._build_audio_tab()
        self.reload_installed(notify_parent=False)

    # --- Pinned Download Progress Panel ---
    def _build_download_panel(self) -> None:
        p = self.pal
        self.dl_panel = tk.Frame(
            self, bg=p["BG_SURFACE"], highlightbackground=p["BORDER_SUBTLE"], highlightthickness=1, padx=12, pady=8
        )
        self.dl_panel.pack(side=tk.BOTTOM, fill=tk.X, padx=12, pady=(0, 12))

        top_r = tk.Frame(self.dl_panel, bg=p["BG_SURFACE"])
        top_r.pack(fill=tk.X)
        self.dl_status_lbl = tk.Label(
            top_r, text="Download Status: Not downloading (Idle)",
            bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 9, "bold"), anchor="w",
        )
        self.dl_status_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.dl_retry_btn = tk.Button(
            top_r, text="↻ Resume / Retry", command=self._retry_or_resume_last,
            bg=p["BG_CARD"], fg=p["FG_MUTED"], bd=0, padx=10, pady=3, font=(FONT_UI, 8, "bold"),
            state=tk.DISABLED, cursor="hand2",
        )
        self.dl_retry_btn.pack(side=tk.RIGHT)

        self.dl_pause_btn = tk.Button(
            top_r, text="⏸ Pause", command=self._pause_download,
            bg=p["BG_CARD"], fg=p["FG_MUTED"], bd=0, padx=10, pady=3, font=(FONT_UI, 8, "bold"),
            state=tk.DISABLED, cursor="hand2",
        )
        self.dl_pause_btn.pack(side=tk.RIGHT, padx=(0, 6))

        mid_r = tk.Frame(self.dl_panel, bg=p["BG_SURFACE"])
        mid_r.pack(fill=tk.X, pady=(6, 4))
        self.dl_progress_bar = ttk.Progressbar(
            mid_r, style="Download.Horizontal.TProgressbar", orient=tk.HORIZONTAL, mode="determinate", maximum=100.0
        )
        self.dl_progress_bar.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.dl_pct_lbl = tk.Label(
            mid_r, text="0.0%", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"],
            font=(FONT_MONO, 9, "bold"), width=8, anchor="e",
        )
        self.dl_pct_lbl.pack(side=tk.RIGHT, padx=(8, 0))

        self.dl_meta_lbl = tk.Label(
            self.dl_panel,
            text="Downloaded: 0.00 GB / 0.00 GB  ·  Remaining: 0.00 GB  ·  Speed: --  ·  ETA: --:--",
            bg=p["BG_SURFACE"], fg=p["FG_MUTED"], font=(FONT_MONO, 8), anchor="w",
        )
        self.dl_meta_lbl.pack(fill=tk.X)

    # --- Tab 1: Installed & Roles ---
    def _build_installed_tab(self) -> None:
        p = self.pal
        top = tk.Frame(self.tab_installed, bg=p["BG_SURFACE"])
        top.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            top, text="Installed Local GGUF Models (Weights are never modified)",
            bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 11, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(
            top, text="↻ Rescan Disk", command=self.reload_installed,
            bg=p["BG_CARD"], fg=p["FG_BODY"], bd=0, padx=10, pady=4, cursor="hand2",
        ).pack(side=tk.RIGHT)

        cols = ("name", "quant", "size", "ctx", "vram", "toks", "roles")
        self.inst_tree = ttk.Treeview(self.tab_installed, columns=cols, show="headings", height=8)
        for col, lbl, w in (
            ("name", "Model Name", 250),
            ("quant", "Quant", 75),
            ("size", "Size", 75),
            ("ctx", "Ctx", 65),
            ("vram", "Est VRAM", 80),
            ("toks", "Measured tok/s", 110),
            ("roles", "Assigned Roles", 240),
        ):
            self.inst_tree.heading(col, text=lbl)
            self.inst_tree.column(col, width=w, anchor="w")
        self.inst_tree.pack(fill=tk.X, pady=(0, 8))
        self.inst_tree.bind("<<TreeviewSelect>>", self._on_select_installed)

        # Model details + actions
        acts = tk.Frame(self.tab_installed, bg=p["BG_SURFACE"])
        acts.pack(fill=tk.X, pady=4)
        tk.Label(acts, text="Assign Role:", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT)
        self.role_var = tk.StringVar(value="general")
        ttk.Combobox(acts, textvariable=self.role_var, values=list(ROLES), width=13, state="readonly").pack(side=tk.LEFT, padx=6)
        tk.Button(acts, text="✓ Set Role", command=self._assign_selected_role, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(acts, text="↩ Rollback Role", command=self._rollback_selected_role, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 12))

        tk.Button(acts, text="⚡ Benchmark Selected", command=self._benchmark_selected, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(acts, text="✎ Edit System Prompt", command=self._edit_sys_prompt, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT)

        self.inst_detail = scrolledtext.ScrolledText(
            self.tab_installed, height=11, bg=p["BG_CODE"], fg=p["FG_BODY"],
            font=(FONT_MONO, 9), bd=0, padx=10, pady=8, state=tk.DISABLED,
        )
        self.inst_detail.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        enable_readonly_text_copy(self.inst_detail, root=self, theme_name=self.settings.get("theme", "dark"))

    def reload_installed(self, *, notify_parent: bool = True) -> None:
        self._reg = sync_installed_models()
        self._installed_llms = [m for m in self._reg["models"] if m.get("kind") == "llm"]
        assigns = self._reg.get("role_assignments") or {}
        for item in self.inst_tree.get_children():
            self.inst_tree.delete(item)
        for idx, m in enumerate(self._installed_llms):
            sz_gb = (m.get("file_size_bytes") or 0) / (1024 ** 3)
            assigned_roles = [r for r, mid in assigns.items() if mid == m["id"]]
            toks = f"{m['measured_tok_per_s']} tok/s" if m.get("measured_tok_per_s") else "Not tested"
            self.inst_tree.insert(
                "", tk.END, iid=str(idx),
                values=(
                    m["name"],
                    m.get("quantization", ""),
                    f"{sz_gb:.2f} GB",
                    m.get("context_default", 4096),
                    f"{m.get('vram_estimate_gb', '?')} GB",
                    toks,
                    ", ".join(assigned_roles) or "(unassigned)",
                ),
            )
        if self._installed_llms:
            self.inst_tree.selection_set("0")
            self._on_select_installed()
        if notify_parent and self.on_models_changed:
            self.on_models_changed("")

    def _selected_installed(self) -> dict | None:
        sel = self.inst_tree.selection()
        if not sel:
            return None
        return self._installed_llms[int(sel[0])]

    def _on_select_installed(self, _e=None) -> None:
        m = self._selected_installed()
        if not m:
            return
        lines = [
            f"Name        : {m['name']}",
            f"Developer   : {m.get('developer')} | License: {m.get('license')}",
            f"Path        : {m.get('install_path')}",
            f"MMProj      : {m.get('mmproj_path') or '(none)'}",
            f"Capabilities: {', '.join(m.get('capabilities') or [])}",
            f"Backends    : {', '.join(m.get('backends') or [])}",
            f"Est RAM/VRAM: RAM ~{m.get('ram_estimate_gb')} GB | VRAM ~{m.get('vram_estimate_gb')} GB",
            f"Measured    : {m.get('measured_tok_per_s') or 'N/A'} tok/s (Prompt: {m.get('measured_prompt_tok_per_s') or 'N/A'} tok/s, Load: {m.get('measured_load_s') or 'N/A'}s)",
            f"Limitations : {m.get('limitations') or 'None recorded'}",
            f"Custom Sys  : {m.get('system_prompt') or '(uses global core + task instructions)'}",
        ]
        self.inst_detail.config(state=tk.NORMAL)
        self.inst_detail.delete("1.0", tk.END)
        self.inst_detail.insert(tk.END, "\n".join(lines))
        self.inst_detail.config(state=tk.DISABLED)

    def _assign_selected_role(self) -> None:
        m = self._selected_installed()
        if not m:
            return
        ok, msg = activate_model_for_role(m["id"], self.role_var.get())
        self.reload_installed()
        messagebox.showinfo("Role Assignment", msg, parent=self)

    def _rollback_selected_role(self) -> None:
        ok, msg = rollback_model_role(self.role_var.get())
        self.reload_installed()
        messagebox.showinfo("Role Rollback", msg, parent=self)

    def _edit_sys_prompt(self) -> None:
        m = self._selected_installed()
        if not m:
            return
        cur = m.get("system_prompt") or ""
        new_sp = simpledialog.askstring(
            "Per-Model System Prompt",
            f"Custom system prompt for {m['name']} (leave blank for default):",
            initialvalue=cur,
            parent=self,
        )
        if new_sp is not None:
            update_model_config(m["id"], system_prompt=new_sp.strip())
            self.reload_installed()

    def _benchmark_selected(self) -> None:
        m = self._selected_installed()
        if not m:
            return
        if not messagebox.askyesno(
            "Run Local Benchmark",
            f"Unload active server model and run a 24-token Vulkan0 speed test on:\n{m['name']}?",
            parent=self,
        ):
            return

        def _worker() -> None:
            get_engine().unload()
            res = smoke_test_model(m["install_path"], gpu_layers=99, ctx_size=2048)

            def _done() -> None:
                if res.get("ok"):
                    record_benchmark(m["id"], res["tok_per_s"], res.get("prompt_tok_per_s", 0.0), res["load_time_s"])
                    self.reload_installed()
                    messagebox.showinfo(
                        "Benchmark Complete",
                        f"Model: {m['name']}\nLoad time: {res['load_time_s']}s\n"
                        f"Generation: {res['tok_per_s']} tok/s\nPrompt: {res.get('prompt_tok_per_s')} tok/s",
                        parent=self,
                    )
                else:
                    messagebox.showerror("Benchmark Failed", res.get("error") or "Unknown error", parent=self)

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    # --- Tab 2: Live Hugging Face Discovery ---
    def _build_discover_tab(self) -> None:
        p = self.pal
        ctrl = tk.Frame(self.tab_discover, bg=p["BG_SURFACE"])
        ctrl.pack(fill=tk.X, pady=(0, 8))

        tk.Label(ctrl, text="Category:", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT)
        self.disc_cat_var = tk.StringVar(value="uncensored")
        ttk.Combobox(
            ctrl, textvariable=self.disc_cat_var,
            values=["uncensored", "general", "creative", "coding", "reasoning", "vision", "lightweight", "cpu"],
            width=13, state="readonly",
        ).pack(side=tk.LEFT, padx=6)

        tk.Label(ctrl, text="Search HF:", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT, padx=(6, 4))
        self.disc_search_var = tk.StringVar()
        search_ent = tk.Entry(
            ctrl, textvariable=self.disc_search_var, bg=p["BG_CARD"], fg=p["FG_PRIMARY"],
            insertbackground=p["FG_PRIMARY"], bd=0, highlightthickness=1, highlightbackground=p["BORDER_SUBTLE"], width=26,
        )
        search_ent.pack(side=tk.LEFT, ipady=4)
        search_ent.bind("<Return>", lambda _e: self._run_discover())

        self.disc_btn = tk.Button(
            ctrl, text="🔎 Discover Live", command=self._run_discover,
            bg=p["ACCENT"], fg="#ffffff", bd=0, padx=12, pady=5, font=(FONT_UI, 9, "bold"), cursor="hand2",
        )
        self.disc_btn.pack(side=tk.LEFT, padx=8)

        self.disc_status_lbl = tk.Label(ctrl, text="Ready (no auto-downloads)", bg=p["BG_SURFACE"], fg=p["FG_MUTED"], font=(FONT_UI, 8))
        self.disc_status_lbl.pack(side=tk.RIGHT)

        cols = ("name", "quant", "size", "fit", "vram", "dl", "lic")
        self.disc_tree = ttk.Treeview(self.tab_discover, columns=cols, show="headings", height=7)
        for col, lbl, w in (
            ("name", "Model / Repo", 260),
            ("quant", "Quant", 75),
            ("size", "Size", 70),
            ("fit", "Arc A580 Fit", 160),
            ("vram", "Est VRAM", 75),
            ("dl", "Downloads", 85),
            ("lic", "License", 100),
        ):
            self.disc_tree.heading(col, text=lbl)
            self.disc_tree.column(col, width=w, anchor="w")
        self.disc_tree.pack(fill=tk.X)
        self.disc_tree.bind("<<TreeviewSelect>>", self._on_select_discovered)

        # Per-file GGUF picker
        file_row = tk.Frame(self.tab_discover, bg=p["BG_SURFACE"])
        file_row.pack(fill=tk.X, pady=(6, 2))
        tk.Label(file_row, text="GGUF File:", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9, "bold")).pack(side=tk.LEFT)
        self.gguf_file_var = tk.StringVar()
        self.gguf_file_combo = ttk.Combobox(
            file_row, textvariable=self.gguf_file_var, width=72, state="readonly", font=(FONT_MONO, 9),
        )
        self.gguf_file_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
        self.gguf_file_combo.bind("<<ComboboxSelected>>", self._on_select_gguf_file)

        btns = tk.Frame(self.tab_discover, bg=p["BG_SURFACE"])
        btns.pack(fill=tk.X, pady=6)
        tk.Button(btns, text="⚖ Compare vs Installed", command=self._compare_selected, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 8))
        self.install_btn = tk.Button(
            btns, text="↓ Download Model", command=self._install_selected,
            bg=p["SUCCESS"], fg="#ffffff", bd=0, padx=12, pady=5, font=(FONT_UI, 9, "bold"), cursor="hand2",
        )
        self.install_btn.pack(side=tk.LEFT)

        self.disc_detail = scrolledtext.ScrolledText(
            self.tab_discover, height=8, bg=p["BG_CODE"], fg=p["FG_BODY"],
            font=(FONT_MONO, 9), bd=0, padx=10, pady=8, state=tk.DISABLED,
        )
        self.disc_detail.pack(fill=tk.BOTH, expand=True)
        enable_readonly_text_copy(self.disc_detail, root=self, theme_name=self.settings.get("theme", "dark"))

    def _run_discover(self) -> None:
        cat = self.disc_cat_var.get()
        q = self.disc_search_var.get().strip()
        self.disc_btn.config(state=tk.DISABLED)
        self.disc_status_lbl.config(text="Querying Hugging Face API...")

        def _worker() -> None:
            res = discover_models(category=cat, search_query=q, limit=6)

            def _done() -> None:
                if not self.winfo_exists():
                    return
                self.disc_btn.config(state=tk.NORMAL)
                self._discovered_items = res.get("items") or []
                for it in self.disc_tree.get_children():
                    self.disc_tree.delete(it)
                for idx, c in enumerate(self._discovered_items):
                    sz_txt = f"{c['size_gb']} GB" if c.get("size_bytes") else "N/A"
                    self.disc_tree.insert(
                        "", tk.END, iid=str(idx),
                        values=(
                            c["repo_id"],
                            c["quantization"],
                            sz_txt,
                            c["fit_verdict"],
                            f"{c['est_vram_gb']} GB" if c.get("est_vram_gb") else "N/A",
                            f"{c['downloads']:,}",
                            c["license"],
                        ),
                    )
                if res.get("from_cache"):
                    self.disc_status_lbl.config(text=f"Offline cache ({res.get('cached_at', '')[:10]})")
                elif res.get("online"):
                    self.disc_status_lbl.config(text=f"Found {len(self._discovered_items)} Hugging Face repo(s)")
                else:
                    self.disc_status_lbl.config(text=res.get("error") or "Offline")
                if self._discovered_items:
                    self.disc_tree.selection_set("0")
                    self._on_select_discovered()

            self._parent.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _selected_discovered(self) -> dict | None:
        sel = self.disc_tree.selection()
        if not sel:
            return None
        return self._discovered_items[int(sel[0])]

    def _on_select_discovered(self, _e=None) -> None:
        c = self._selected_discovered()
        if not c:
            return
        entries = list(c.get("available_ggufs") or [])
        if not entries and c.get("filename"):
            entries = [c]
        self._current_gguf_entries = entries
        if entries:
            labels = []
            for e in entries:
                tag = " [Recommended]" if e.get("recommended") else (" [Incompatible]" if not e.get("compatible", True) else "")
                labels.append(f"{e['filename']} ({e['quantization']} · {e['size_gb']:.2f} GB){tag}")
            self.gguf_file_combo.configure(values=labels)
            self.gguf_file_combo.current(0)
        else:
            self.gguf_file_combo.configure(values=["(No compatible GGUF files in this repository)"])
            self.gguf_file_combo.current(0)
        self._on_select_gguf_file()

    def _active_file_candidate(self) -> dict | None:
        repo = self._selected_discovered()
        if not repo:
            return None
        merged = dict(repo)
        if self._current_gguf_entries:
            idx = self.gguf_file_combo.current()
            if idx < 0 or idx >= len(self._current_gguf_entries):
                idx = 0
            merged.update(self._current_gguf_entries[idx])
        return merged

    def _on_select_gguf_file(self, _e=None) -> None:
        p = self.pal
        c = self._active_file_candidate()
        if not c:
            return
        fn = c.get("filename") or ""
        sz_bytes = int(c.get("size_bytes") or 0)
        dl_st = get_model_download_state(fn, sz_bytes)
        st = get_storage_stats()
        model_gb = sz_bytes / (1024 ** 3)
        already_gb = dl_st["already_bytes"] / (1024 ** 3)
        rem_gb = dl_st["remaining_bytes"] / (1024 ** 3)

        used_gb = st["total_ai_models_bytes"] / (1024 ** 3)
        avail_gb = st["remaining_bytes"] / (1024 ** 3)
        disk_free_gb = st["disk_free_bytes"] / (1024 ** 3)
        if st.get("unlimited") or st["max_storage_gb"] <= 0:
            stor_summary = f"Unlimited (used {used_gb:.2f} GB) | C:\\ Free: {disk_free_gb:.1f} GB"
        else:
            stor_summary = f"{used_gb:.2f} / {st['max_storage_gb']:.1f} GB used ({avail_gb:.2f} GB remaining) | C:\\ Free: {disk_free_gb:.1f} GB"

        compatible = bool(c.get("compatible", True)) and bool(fn)
        status_txt = dl_st["status"] if compatible else f"Incompatible ({c.get('incompatible_reason') or 'No GGUF file'})"

        lines = [
            f"Repository         : https://huggingface.co/{c['repo_id']}",
            f"Selected File      : {fn or '(None)'} ({c['quantization']}) | SHA256: {(c.get('sha256') or 'N/A')[:16]}...",
            f"Download Status    : {status_txt}",
            f"Model size         : {model_gb:.2f} GB",
            f"Already downloaded : {already_gb:.2f} GB",
            f"Remaining download : {rem_gb:.2f} GB",
            f"AI Model Storage   : {stor_summary}",
            f"MMProj             : {c.get('mmproj_filename') or 'None'}",
            f"Hardware Fit       : {c['fit_verdict']} | Est VRAM {c['est_vram_gb']} GB | Est RAM {c['est_ram_gb']} GB | Rec Ctx {c['recommended_ctx']}",
            f"Provenance         : {c['provenance']}",
            f"Notes              : {c['notes']}",
        ]
        self.disc_detail.config(state=tk.NORMAL)
        self.disc_detail.delete("1.0", tk.END)
        self.disc_detail.insert(tk.END, "\n".join(lines))
        self.disc_detail.config(state=tk.DISABLED)

        if self._dl_active:
            self.install_btn.config(state=tk.DISABLED, text="Downloading...", bg=p["BORDER_SUBTLE"], disabledforeground=p["FG_MUTED"])
        elif not compatible:
            self.install_btn.config(state=tk.DISABLED, text="✕ Incompatible (Cannot Run)", bg=p["BORDER_SUBTLE"], disabledforeground=p["FG_MUTED"])
        elif dl_st["installed"]:
            self.install_btn.config(state=tk.DISABLED, text="✓ Ready to Use (Installed)", bg=p["BG_CARD"], disabledforeground=p["SUCCESS"])
        elif dl_st["status"] in ("Paused", "Downloaded"):
            self.install_btn.config(state=tk.NORMAL, text="▶ Resume Download", bg=p["ACCENT"])
        else:
            self.install_btn.config(state=tk.NORMAL, text="↓ Download Model", bg=p["SUCCESS"])

    def _compare_selected(self) -> None:
        c = self._active_file_candidate()
        if not c:
            return
        role = self.disc_cat_var.get()
        if role == "uncensored":
            role = "general"
        cmp = compare_candidate_with_installed(c, role=role)
        msg = (
            f"Role: {cmp['role']}\n"
            f"Current Installed : {cmp['installed_name']} ({cmp['installed_size_gb']} GB)\n"
            f"Candidate         : {cmp['candidate_name']} ({cmp['candidate_size_gb']} GB, Δ {cmp['size_delta_gb']:+.2f} GB)\n\n"
            f"Advantages:\n" + "\n".join(f"  + {x}" for x in cmp["pros"]) + "\n\n"
            f"Disadvantages / Risks:\n" + ("\n".join(f"  - {x}" for x in cmp["cons"]) or "  (none noted)")
        )
        messagebox.showinfo("Model Comparison", msg, parent=self)

    def _pause_download(self) -> None:
        if self._dl_active:
            self._dl_cancel_event.set()
            self.dl_status_lbl.config(text="Pausing download (saving completed chunks for resume)...")
            self.dl_pause_btn.config(state=tk.DISABLED)

    def _retry_or_resume_last(self) -> None:
        if self._dl_active or not self._last_download_candidate:
            return
        self._install_selected(
            candidate_override=self._last_download_candidate,
            role_override=self._last_download_role,
        )

    def _install_selected(self, candidate_override: dict | None = None, role_override: str = "") -> None:
        if self._dl_active:
            messagebox.showinfo("Download Active", "Wait for the current download to finish or pause it first.", parent=self)
            return
        c = dict(candidate_override) if candidate_override else self._active_file_candidate()
        if not c:
            return
        if not c.get("compatible", True) or not c.get("filename"):
            messagebox.showwarning("Incompatible Model", c.get("incompatible_reason") or "No compatible GGUF file selected.", parent=self)
            return

        role = role_override or self.disc_cat_var.get()
        if role not in ROLES:
            role = "general"

        dl_st = get_model_download_state(c["filename"], int(c.get("size_bytes") or 0))
        if dl_st["installed"]:
            messagebox.showinfo("Already Installed", f"{c['filename']} is already installed and ready in your model selector.", parent=self)
            return

        rem_bytes = int(dl_st["remaining_bytes"])
        ok_b, note_b = check_storage_budget(rem_bytes, is_model_download=True)
        override_budget = False
        if not ok_b:
            if not messagebox.askyesno("AI Model Storage Allowance Warning", f"{note_b}\n\nProceed anyway?", parent=self):
                return
            override_budget = True

        if candidate_override is None:
            st = get_storage_stats()
            rem_allow_gb = st["remaining_bytes"] / (1024 ** 3)
            prompt = (
                f"Download & validate model from Hugging Face?\n\n"
                f"Model              : {c['repo_id']}\n"
                f"File               : {c['filename']}\n"
                f"Model size         : {c['size_gb']:.2f} GB\n"
                f"Already downloaded : {dl_st['already_bytes'] / (1024**3):.2f} GB\n"
                f"Remaining download : {rem_bytes / (1024**3):.2f} GB\n"
                f"Model allowance left: {rem_allow_gb:.2f} GB\n\n"
                "Existing models will NOT be modified or deleted."
            )
            if not messagebox.askyesno("Confirm Model Download", prompt, parent=self):
                return

        p = self.pal
        self._last_download_candidate = dict(c)
        self._last_download_role = role
        self._dl_active = True
        self._dl_cancel_event.clear()
        self.install_btn.config(state=tk.DISABLED, text="Downloading...", bg=p["BORDER_SUBTLE"])
        self.dl_pause_btn.config(state=tk.NORMAL, bg=p["WARNING"], fg="#111111")
        self.dl_retry_btn.config(state=tk.DISABLED, bg=p["BG_CARD"], fg=p["FG_MUTED"])

        def _set_indeterminate(on: bool) -> None:
            if on and not self._dl_indeterminate:
                self.dl_progress_bar.configure(mode="indeterminate")
                self.dl_progress_bar.start(12)
                self._dl_indeterminate = True
            elif not on and self._dl_indeterminate:
                self.dl_progress_bar.stop()
                self.dl_progress_bar.configure(mode="determinate")
                self._dl_indeterminate = False

        def _log(msg: str) -> None:
            def _ui() -> None:
                if not self.winfo_exists():
                    return
                self.disc_status_lbl.config(text=msg[:64])
                self.disc_detail.config(state=tk.NORMAL)
                self.disc_detail.insert(tk.END, f"\n[Install] {msg}")
                self.disc_detail.see(tk.END)
                self.disc_detail.config(state=tk.DISABLED)

            self._parent.after(0, _ui)

        def _on_dl_progress(info: dict) -> None:
            def _ui() -> None:
                if self.on_download_progress:
                    self.on_download_progress(info)
                if not self.winfo_exists():
                    return
                st_name = str(info.get("status") or "downloading")
                fname = str(info.get("filename") or c["filename"])
                pct = info.get("pct")
                done_b = int(info.get("done_bytes") or 0)
                tot_b = int(info.get("total_bytes") or 0)
                rem_b = int(info.get("remaining_bytes") if info.get("remaining_bytes") is not None else -1)
                spd = float(info.get("speed_mbs") or 0.0)
                eta = float(info.get("eta_s") if info.get("eta_s") is not None else -1.0)

                if st_name in ("checking", "probing"):
                    _set_indeterminate(True)
                    self.dl_status_lbl.config(text=f"Checking files: {fname}", fg=p["ACCENT"])
                    self.dl_pct_lbl.config(text="...")
                    self.dl_meta_lbl.config(text="Connecting to Hugging Face & checking resume state...")
                elif st_name == "downloading":
                    if pct is None or tot_b <= 0:
                        _set_indeterminate(True)
                        self.dl_status_lbl.config(text=f"Downloading: {fname}", fg=p["ACCENT"])
                        self.dl_pct_lbl.config(text="--%")
                        self.dl_meta_lbl.config(
                            text=f"Downloaded: {done_b / 1048576.0:.1f} MB (total size unknown)  ·  Speed: {spd:.2f} MB/s"
                        )
                        self.disc_status_lbl.config(text=f"Downloading: {done_b / 1048576.0:.1f} MB ({spd:.1f} MB/s)")
                    else:
                        _set_indeterminate(False)
                        self.dl_progress_bar.configure(value=float(pct))
                        self.dl_status_lbl.config(text=f"Downloading: {fname}", fg=p["ACCENT"])
                        self.dl_pct_lbl.config(text=f"{pct:.1f}%")
                        done_gb = done_b / (1024 ** 3)
                        tot_gb = tot_b / (1024 ** 3)
                        rem_gb = max(0, rem_b) / (1024 ** 3) if rem_b >= 0 else max(0.0, tot_gb - done_gb)
                        self.dl_meta_lbl.config(
                            text=(
                                f"Downloaded: {done_gb:.2f} GB / {tot_gb:.2f} GB  ·  "
                                f"Remaining: {rem_gb:.2f} GB  ·  Speed: {spd:.2f} MB/s  ·  ETA: {_fmt_eta(eta)}"
                            )
                        )
                        self.disc_status_lbl.config(text=f"Downloading: {pct:.1f}% ({spd:.1f} MB/s)")
                elif st_name in ("validating", "verifying"):
                    _set_indeterminate(True)
                    self.dl_status_lbl.config(text=f"Downloaded — Validating loadability: {fname}", fg=p["FG_PRIMARY"])
                    self.dl_pct_lbl.config(text="100%")
                    self.dl_meta_lbl.config(text="Verifying GGUF header, SHA-256 & testing load in llama-server...")
                elif st_name == "paused":
                    _set_indeterminate(False)
                    if pct is not None:
                        self.dl_progress_bar.configure(value=float(pct))
                        self.dl_pct_lbl.config(text=f"{pct:.1f}%")
                    self.dl_status_lbl.config(text=f"Paused: {fname}", fg=p["WARNING"])
                    self.dl_meta_lbl.config(
                        text=f"Paused at {done_b / (1024**3):.2f} GB / {tot_b / (1024**3):.2f} GB — click Resume to continue."
                    )
                elif st_name in ("ready", "complete"):
                    _set_indeterminate(False)
                    self.dl_progress_bar.configure(value=100.0)
                    self.dl_pct_lbl.config(text="100.0%")
                    self.dl_status_lbl.config(text=f"✓ Ready to use: {fname}", fg=p["SUCCESS"])
                    self.dl_meta_lbl.config(text=f"Downloaded & validated ({tot_b / (1024**3):.2f} GB). Added to Chat model selector.")
                elif st_name in ("failed", "error"):
                    _set_indeterminate(False)
                    self.dl_status_lbl.config(text=f"✕ Download failed: {fname}", fg=p["ERROR"])
                    err_s = str(info.get("error") or "Error during download/validation.")
                    self.dl_meta_lbl.config(text=err_s[:110])

            self._parent.after(0, _ui)

        use_mm = bool(c.get("mmproj_filename")) and (c.get("category") == "vision" or "vl" in c["filename"].lower())

        def _worker() -> None:
            res = install_candidate_staged(
                c,
                role=role,
                run_smoke=True,
                download_mmproj=use_mm,
                progress_cb=_log,
                download_progress_cb=_on_dl_progress,
                cancel_event=self._dl_cancel_event,
                ignore_budget=override_budget,
            )

            def _done() -> None:
                self._dl_active = False
                if res.get("ok"):
                    new_fn = res.get("filename") or c["filename"]
                    if self.on_models_changed:
                        self.on_models_changed(new_fn)
                    if self.winfo_exists():
                        _set_indeterminate(False)
                        self.dl_pause_btn.config(state=tk.DISABLED, bg=p["BG_CARD"], fg=p["FG_MUTED"])
                        self.dl_retry_btn.config(state=tk.DISABLED, bg=p["BG_CARD"], fg=p["FG_MUTED"])
                        self.reload_installed(notify_parent=False)
                        self._on_select_gguf_file()
                        messagebox.showinfo(
                            "Model Ready to Use",
                            f"Downloaded, verified & added to Chat model selector:\n{new_fn}\n\n"
                            f"Measured speed: {res['smoke'].get('tok_per_s')} tok/s\n"
                            "Select it anytime from the top model dropdown.",
                            parent=self,
                        )
                elif res.get("paused") or res.get("cancelled"):
                    if self.winfo_exists():
                        _set_indeterminate(False)
                        self.dl_pause_btn.config(state=tk.DISABLED, bg=p["BG_CARD"], fg=p["FG_MUTED"])
                        self.dl_retry_btn.config(state=tk.NORMAL, bg=p["ACCENT"], fg="#ffffff")
                        self.disc_status_lbl.config(text="Download Paused (click Resume)")
                        self._on_select_gguf_file()
                else:
                    if self.winfo_exists():
                        _set_indeterminate(False)
                        self.dl_pause_btn.config(state=tk.DISABLED, bg=p["BG_CARD"], fg=p["FG_MUTED"])
                        self.dl_retry_btn.config(state=tk.NORMAL, bg=p["ACCENT"], fg="#ffffff")
                        self.disc_status_lbl.config(text="Download / Validation Failed")
                        self._on_select_gguf_file()
                        messagebox.showerror("Download Failed", res.get("error") or "Unknown error", parent=self)

            self._parent.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    # --- Tab 3: Voice & Music Catalog ---
    def _build_audio_tab(self) -> None:
        p = self.pal
        cat = get_audio_voice_music_catalog()
        box = scrolledtext.ScrolledText(
            self.tab_audio, bg=p["BG_CODE"], fg=p["FG_BODY"], font=(FONT_MONO, 9), bd=0, padx=12, pady=10
        )
        box.pack(fill=tk.BOTH, expand=True)
        lines = ["=== VOICE TEXT-TO-SPEECH (TTS) MODELS ==="]
        for v in cat["voice_tts"]:
            lines.append(f"• {v['name']} [{v['status']}] — {v['languages']} | {v['size']} | {v['hardware']}\n  {v['quality']}")
        lines.append("\n=== VOICE SPEECH-TO-TEXT (STT) MODELS ===")
        for v in cat["voice_stt"]:
            lines.append(f"• {v['name']} [{v['status']}] — {v['languages']} | {v['size']} | {v['hardware']}\n  {v['quality']}")
        lines.append("\n=== LOCAL MUSIC MODELS (HONEST INTEL ARC A580 FEASIBILITY) ===")
        for v in cat["music"]:
            lines.append(f"• {v['name']} [{v['status']}] — {v['capabilities']}\n  Size: {v['size']} | Hardware: {v['hardware']}\n  Limits: {v['limitations']}")
        box.insert("1.0", "\n\n".join(lines))
        box.config(state=tk.DISABLED)
        enable_readonly_text_copy(box, root=self, theme_name=self.settings.get("theme", "dark"))
