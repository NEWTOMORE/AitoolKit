"""Comprehensive Settings, Context, Web Privacy, Agent, Retention, Storage & Backups & Diagnostics modal."""

from __future__ import annotations

import glob
import json
import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from core.diagnostics import export_diagnostics_report, run_all_diagnostics
from core.hardware_monitor import RESOURCE_PROFILES
from core.instructions import BEHAVIOR_PRESETS
from core.model_manager import CONTEXT_PRESETS
from memory.conversation_store import (
    get_expiring_soon,
    list_conversations,
    permanently_delete_conversation,
    restore_from_trash,
    run_retention_sweep,
    set_archived,
)
from models_hub.installer import cleanup_staging_incomplete
from storage.storage_manager import (
    DEFAULT_MODEL_DIR,
    create_backup,
    create_full_checkpoint,
    ensure_storage_layout,
    get_storage_stats,
    load_settings,
    restore_backup,
    save_settings,
)
from .theme import FONT_MONO, FONT_UI, enable_readonly_text_copy, get_palette


def _fmt_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 ** 2:
        return f"{n / 1024:.1f} KB"
    if n < 1024 ** 3:
        return f"{n / (1024 ** 2):.2f} MB"
    return f"{n / (1024 ** 3):.2f} GB"


class SettingsAndDiagnosticsDialog(tk.Toplevel):
    """7-tab Settings & Diagnostics modal connecting all application settings to live runtime behavior."""

    def __init__(
        self,
        parent: tk.Tk,
        *,
        on_settings_changed=None,
        on_sidebar_refresh=None,
        initial_tab: str = "general",
    ) -> None:
        super().__init__(parent)
        self.title("AI Toolkit — Settings & Diagnostics")
        self.geometry("920x660")
        self.minsize(780, 560)
        self.transient(parent)
        self.on_settings_changed = on_settings_changed
        self.on_sidebar_refresh = on_sidebar_refresh
        self.settings = load_settings()
        self.pal = get_palette(self.settings.get("theme", "dark"))
        self.configure(bg=self.pal["BG_APP"])
        self._last_diag_report: dict | None = None

        nb = ttk.Notebook(self)
        nb.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        self.tab_general = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)
        self.tab_context = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)
        self.tab_web = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)
        self.tab_agent = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)
        self.tab_retention = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)
        self.tab_storage = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)
        self.tab_diag = tk.Frame(nb, bg=self.pal["BG_SURFACE"], padx=14, pady=12)

        nb.add(self.tab_general, text=" General ")
        nb.add(self.tab_context, text=" Context & Sampling ")
        nb.add(self.tab_web, text=" Web & Privacy ")
        nb.add(self.tab_agent, text=" Agent & Workspaces ")
        nb.add(self.tab_retention, text=" Retention / Trash ")
        nb.add(self.tab_storage, text=" Storage & Backups ")
        nb.add(self.tab_diag, text=" Diagnostics ")

        self._build_general()
        self._build_context()
        self._build_web()
        self._build_agent()
        self._build_retention()
        self._build_storage()
        self._build_diagnostics()

        tab_map = {
            "general": self.tab_general,
            "context": self.tab_context,
            "web": self.tab_web,
            "agent": self.tab_agent,
            "retention": self.tab_retention,
            "storage": self.tab_storage,
            "diagnostics": self.tab_diag,
        }
        if initial_tab in tab_map:
            nb.select(tab_map[initial_tab])

        self.grab_set()

    def _notify_saved(self) -> None:
        save_settings(self.settings)
        if self.on_settings_changed:
            self.on_settings_changed(self.settings)

    # --- Tab 1: General & Behavior ---
    def _build_general(self) -> None:
        p = self.pal
        self.theme_var = tk.StringVar(value=str(self.settings.get("theme", "dark")))
        self.mem_var = tk.BooleanVar(value=bool(self.settings.get("memory_enabled", True)))
        self.temp_chat_var = tk.BooleanVar(value=bool(self.settings.get("temporary_chat_default", False)))
        models = [
            os.path.basename(m)
            for m in glob.glob(os.path.join(DEFAULT_MODEL_DIR, "*.gguf"))
            if "mmproj" not in os.path.basename(m).lower()
        ]
        self.model_var = tk.StringVar(value=str(self.settings.get("default_model") or (models[0] if models else "")))
        self.routing_var = tk.StringVar(value=str(self.settings.get("model_routing_mode") or "manual"))
        self.behavior_var = tk.StringVar(value=str(self.settings.get("behavior_preset") or "Standard Assistant"))
        self.weather_var = tk.StringVar(value=str(self.settings.get("weather_location") or ""))
        self.perm_mode_var = tk.StringVar(value=str(self.settings.get("permission_mode") or "DEFAULT"))
        self.keep_vis_var = tk.BooleanVar(value=bool(self.settings.get("keep_vision_loaded", False)))

        tk.Label(self.tab_general, text="Appearance, Models & Behavior", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold")).pack(anchor="w", pady=(0, 8))

        def _row(label: str, maker):
            r = tk.Frame(self.tab_general, bg=p["BG_SURFACE"])
            r.pack(fill=tk.X, pady=4)
            tk.Label(r, text=label, bg=p["BG_SURFACE"], fg=p["FG_BODY"], width=25, anchor="w", font=(FONT_UI, 9)).pack(side=tk.LEFT)
            maker(r).pack(side=tk.LEFT)

        _row("Theme:", lambda r: ttk.Combobox(r, textvariable=self.theme_var, values=["dark", "light"], width=14, state="readonly"))
        _row("Default Local Model:", lambda r: ttk.Combobox(r, textvariable=self.model_var, values=models, width=44, state="readonly"))
        _row("Model Routing Mode:", lambda r: ttk.Combobox(r, textvariable=self.routing_var, values=["manual", "auto"], width=14, state="readonly"))
        _row("Behavior Preset:", lambda r: ttk.Combobox(r, textvariable=self.behavior_var, values=list(BEHAVIOR_PRESETS.keys()), width=26, state="readonly"))
        _row("Computer Access Mode:", lambda r: ttk.Combobox(r, textvariable=self.perm_mode_var, values=["REVIEW", "DEFAULT", "AUTO", "TURBO"], width=14, state="readonly"))
        _row("Weather Location (City):", lambda r: tk.Entry(r, textvariable=self.weather_var, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], insertbackground=p["FG_PRIMARY"], width=28, bd=0))

        for txt, var in (
            ("Enable Persistent SQLite Memory & Adaptive Learning", self.mem_var),
            ("Start New Chats in Temporary Privacy Mode by default", self.temp_chat_var),
            ("Keep Vision Projector (mmproj) loaded in VRAM even for text chats (+0.52 GB VRAM)", self.keep_vis_var),
        ):
            tk.Checkbutton(
                self.tab_general, text=txt, variable=var,
                bg=p["BG_SURFACE"], fg=p["FG_BODY"], selectcolor=p["BG_CARD"], font=(FONT_UI, 9), bd=0,
            ).pack(anchor="w", pady=4)

        tk.Button(
            self.tab_general, text="Save General Settings", command=self._save_general,
            bg=p["ACCENT"], fg="#ffffff", bd=0, padx=14, pady=7, font=(FONT_UI, 9, "bold"), cursor="hand2",
        ).pack(anchor="w", pady=10)

    def _save_general(self) -> None:
        self.settings["theme"] = self.theme_var.get()
        self.settings["default_model"] = self.model_var.get()
        self.settings["model_routing_mode"] = self.routing_var.get()
        self.settings["behavior_preset"] = self.behavior_var.get()
        self.settings["permission_mode"] = self.perm_mode_var.get()
        self.settings["weather_location"] = self.weather_var.get().strip()
        self.settings["memory_enabled"] = bool(self.mem_var.get())
        self.settings["temporary_chat_default"] = bool(self.temp_chat_var.get())
        self.settings["keep_vision_loaded"] = bool(self.keep_vis_var.get())
        self._notify_saved()
        messagebox.showinfo("Saved", "General settings saved.", parent=self)

    # --- Tab 2: Context & Sampling ---
    def _build_context(self) -> None:
        p = self.pal
        self.res_prof_var = tk.StringVar(value=str(self.settings.get("resource_profile") or "Balanced"))
        self.ctx_preset_var = tk.StringVar(value=str(self.settings.get("ctx_preset") or "Balanced"))
        self.ctx_size_var = tk.IntVar(value=int(self.settings.get("ctx_size") or 4096))
        self.max_out_var = tk.IntVar(value=int(self.settings.get("max_output_tokens") or 1536))
        self.threads_var = tk.IntVar(value=int(self.settings.get("cpu_threads") or 6))
        self.ngl_var = tk.IntVar(value=int(self.settings.get("gpu_layers") if self.settings.get("gpu_layers") is not None else 99))
        self.kv_var = tk.StringVar(value=str(self.settings.get("kv_quant") or "q8_0"))
        self.fa_var = tk.StringVar(value=str(self.settings.get("flash_attn") or "on"))
        self.temp_var = tk.DoubleVar(value=float(self.settings.get("temperature") or 0.7))
        self.top_p_var = tk.DoubleVar(value=float(self.settings.get("top_p") or 0.9))
        self.top_k_var = tk.IntVar(value=int(self.settings.get("top_k") or 40))
        self.rep_var = tk.DoubleVar(value=float(self.settings.get("repeat_penalty") or 1.15))
        self.seed_var = tk.IntVar(value=int(self.settings.get("seed") if self.settings.get("seed") is not None else -1))

        tk.Label(self.tab_context, text="Context Length, Hardware Offload & Sampling", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold")).pack(anchor="w", pady=(0, 8))
        grid = tk.Frame(self.tab_context, bg=p["BG_SURFACE"])
        grid.pack(fill=tk.X)

        def _g(r, lbl, w):
            tk.Label(grid, text=lbl, bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 14))
            w.grid(row=r, column=1, sticky="w", pady=4)

        cb_prof = ttk.Combobox(grid, textvariable=self.res_prof_var, values=list(RESOURCE_PROFILES.keys()), width=20, state="readonly")
        cb_prof.bind("<<ComboboxSelected>>", lambda _e: self._apply_prof())
        _g(0, "Resource Profile:", cb_prof)

        cb_ctx = ttk.Combobox(grid, textvariable=self.ctx_preset_var, values=list(CONTEXT_PRESETS.keys()), width=20, state="readonly")
        cb_ctx.bind("<<ComboboxSelected>>", lambda _e: self._apply_ctx_preset())
        _g(1, "Context Preset:", cb_ctx)
        _g(2, "Context Size (tokens):", tk.Spinbox(grid, from_=512, to=32768, increment=512, textvariable=self.ctx_size_var, width=10))
        _g(3, "Max Response Tokens:", tk.Spinbox(grid, from_=128, to=8192, increment=128, textvariable=self.max_out_var, width=10))
        _g(4, "CPU Threads:", tk.Spinbox(grid, from_=1, to=12, textvariable=self.threads_var, width=10))
        _g(5, "GPU Layers (0=CPU, 99=Full Vulkan0):", tk.Spinbox(grid, from_=0, to=99, textvariable=self.ngl_var, width=10))
        _g(6, "KV Cache Quant:", ttk.Combobox(grid, textvariable=self.kv_var, values=["q8_0", "f16", "q4_0", ""], width=10, state="readonly"))
        _g(7, "Flash Attention:", ttk.Combobox(grid, textvariable=self.fa_var, values=["on", "auto", "off"], width=10, state="readonly"))
        _g(8, "Temperature:", tk.Spinbox(grid, from_=0.0, to=2.0, increment=0.05, format="%.2f", textvariable=self.temp_var, width=10))
        _g(9, "Top-P / Top-K / Repeat Penalty:", self._samp_triple(grid))
        _g(10, "Seed (-1 for random):", tk.Spinbox(grid, from_=-1, to=999999, textvariable=self.seed_var, width=10))

        tk.Button(
            self.tab_context, text="Save Context & Sampling", command=self._save_context,
            bg=p["ACCENT"], fg="#ffffff", bd=0, padx=14, pady=7, font=(FONT_UI, 9, "bold"), cursor="hand2",
        ).pack(anchor="w", pady=10)

    def _samp_triple(self, parent) -> tk.Frame:
        f = tk.Frame(parent, bg=self.pal["BG_SURFACE"])
        tk.Spinbox(f, from_=0.1, to=1.0, increment=0.05, format="%.2f", textvariable=self.top_p_var, width=6).pack(side=tk.LEFT, padx=(0, 6))
        tk.Spinbox(f, from_=1, to=200, textvariable=self.top_k_var, width=6).pack(side=tk.LEFT, padx=(0, 6))
        tk.Spinbox(f, from_=1.0, to=1.5, increment=0.02, format="%.2f", textvariable=self.rep_var, width=6).pack(side=tk.LEFT)
        return f

    def _apply_prof(self) -> None:
        pr = RESOURCE_PROFILES.get(self.res_prof_var.get())
        if pr:
            self.threads_var.set(pr["cpu_threads"])
            self.ctx_size_var.set(pr["ctx_size"])
            self.max_out_var.set(pr["max_output_tokens"])
            self.kv_var.set(pr["kv_quant"])
            self.fa_var.set(pr["flash_attn"])
            self.ngl_var.set(pr["gpu_layers"])

    def _apply_ctx_preset(self) -> None:
        cp = CONTEXT_PRESETS.get(self.ctx_preset_var.get())
        if cp:
            self.ctx_size_var.set(int(cp["ctx_size"]))
            self.max_out_var.set(int(cp["max_output_tokens"]))

    def _save_context(self) -> None:
        self.settings.update({
            "resource_profile": self.res_prof_var.get(),
            "ctx_preset": self.ctx_preset_var.get(),
            "ctx_size": int(self.ctx_size_var.get()),
            "max_output_tokens": int(self.max_out_var.get()),
            "cpu_threads": int(self.threads_var.get()),
            "gpu_layers": int(self.ngl_var.get()),
            "kv_quant": self.kv_var.get(),
            "flash_attn": self.fa_var.get(),
            "temperature": float(self.temp_var.get()),
            "top_p": float(self.top_p_var.get()),
            "top_k": int(self.top_k_var.get()),
            "repeat_penalty": float(self.rep_var.get()),
            "seed": int(self.seed_var.get()),
        })
        self._notify_saved()
        messagebox.showinfo("Saved", "Context & sampling settings saved.", parent=self)

    # --- Tab 3: Web & Privacy ---
    def _build_web(self) -> None:
        p = self.pal
        self.web_mode_var = tk.StringVar(value=str(self.settings.get("web_mode") or "auto"))
        self.web_to_var = tk.DoubleVar(value=float(self.settings.get("web_timeout_s") or 6.5))
        self.web_pg_to_var = tk.DoubleVar(value=float(self.settings.get("web_page_timeout_s") or 3.5))
        self.web_src_var = tk.IntVar(value=int(self.settings.get("web_max_sources") or 5))
        self.web_kb_var = tk.IntVar(value=int(self.settings.get("web_max_download_kb") or 350))
        self.web_ask_var = tk.BooleanVar(value=bool(self.settings.get("web_ask_before_request", False)))
        self.img_en_var = tk.BooleanVar(value=bool(self.settings.get("image_search_enabled", True)))
        self.img_cnt_var = tk.IntVar(value=int(self.settings.get("image_search_count") or 1))
        self.allow_dom_var = tk.StringVar(value=", ".join(self.settings.get("web_allowed_domains") or []))
        self.restrict_dom_var = tk.StringVar(value=", ".join(self.settings.get("web_restricted_domains") or []))

        tk.Label(self.tab_web, text="Internet Research, Timeouts & Privacy Controls", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold")).pack(anchor="w", pady=(0, 8))
        grid = tk.Frame(self.tab_web, bg=p["BG_SURFACE"])
        grid.pack(fill=tk.X)

        def _g(r, lbl, w):
            tk.Label(grid, text=lbl, bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 14))
            w.grid(row=r, column=1, sticky="w", pady=4)

        _g(0, "Default Web Search Mode:", ttk.Combobox(grid, textvariable=self.web_mode_var, values=["auto", "off", "always"], width=12, state="readonly"))
        _g(1, "Search Deadline (seconds):", tk.Spinbox(grid, from_=2.0, to=25.0, increment=0.5, textvariable=self.web_to_var, width=8))
        _g(2, "Page Fetch Timeout (seconds):", tk.Spinbox(grid, from_=1.0, to=15.0, increment=0.5, textvariable=self.web_pg_to_var, width=8))
        _g(3, "Max Sources per Search:", tk.Spinbox(grid, from_=1, to=12, textvariable=self.web_src_var, width=8))
        _g(4, "Max Downloaded Content (KB/page):", tk.Spinbox(grid, from_=50, to=2048, increment=50, textvariable=self.web_kb_var, width=8))
        _g(5, "Max Smart Images (when helpful):", tk.Spinbox(grid, from_=0, to=6, textvariable=self.img_cnt_var, width=8))
        _g(6, "Allowed Domains (comma-sep, optional):", tk.Entry(grid, textvariable=self.allow_dom_var, width=44, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0))
        _g(7, "Restricted Domains (comma-sep):", tk.Entry(grid, textvariable=self.restrict_dom_var, width=44, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0))

        tk.Checkbutton(self.tab_web, text="Enable Smart Image Search (only when visual query helps)", variable=self.img_en_var, bg=p["BG_SURFACE"], fg=p["FG_BODY"], selectcolor=p["BG_CARD"], bd=0).pack(anchor="w", pady=4)
        tk.Checkbutton(self.tab_web, text="Ask before each external web request", variable=self.web_ask_var, bg=p["BG_SURFACE"], fg=p["FG_BODY"], selectcolor=p["BG_CARD"], bd=0).pack(anchor="w", pady=4)

        tk.Button(self.tab_web, text="Save Web & Privacy Settings", command=self._save_web, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=14, pady=7, font=(FONT_UI, 9, "bold"), cursor="hand2").pack(anchor="w", pady=10)

    def _save_web(self) -> None:
        self.settings.update({
            "web_mode": self.web_mode_var.get(),
            "web_timeout_s": float(self.web_to_var.get()),
            "web_page_timeout_s": float(self.web_pg_to_var.get()),
            "web_max_sources": int(self.web_src_var.get()),
            "web_max_download_kb": int(self.web_kb_var.get()),
            "image_search_enabled": bool(self.img_en_var.get()),
            "image_search_count": int(self.img_cnt_var.get()),
            "web_ask_before_request": bool(self.web_ask_var.get()),
            "web_allowed_domains": [x.strip() for x in self.allow_dom_var.get().split(",") if x.strip()],
            "web_restricted_domains": [x.strip() for x in self.restrict_dom_var.get().split(",") if x.strip()],
        })
        self._notify_saved()
        messagebox.showinfo("Saved", "Web & privacy settings saved.", parent=self)

    # --- Tab 4: Agent & Workspaces ---
    def _build_agent(self) -> None:
        p = self.pal
        self.ag_perm_var = tk.StringVar(value=str(self.settings.get("agent_permission_level") or "ask_dangerous"))
        self.ag_iter_var = tk.IntVar(value=int(self.settings.get("agent_max_iterations") or 6))
        self.ag_calls_var = tk.IntVar(value=int(self.settings.get("agent_max_tool_calls") or 10))
        self.ag_time_var = tk.IntVar(value=int(self.settings.get("agent_max_time_s") or 90))
        self.res_depth_var = tk.StringVar(value=str(self.settings.get("research_depth") or "standard"))
        self.bl_retry_var = tk.IntVar(value=int(self.settings.get("blender_max_retries") or 2))

        tk.Label(self.tab_agent, text="Agent Bounds, Research Depth & Approved Workspaces", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 12, "bold")).pack(anchor="w", pady=(0, 8))
        grid = tk.Frame(self.tab_agent, bg=p["BG_SURFACE"])
        grid.pack(fill=tk.X)

        def _g(r, lbl, w):
            tk.Label(grid, text=lbl, bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 14))
            w.grid(row=r, column=1, sticky="w", pady=4)

        _g(0, "Agent Permission Policy:", ttk.Combobox(grid, textvariable=self.ag_perm_var, values=["read_only", "ask_all", "ask_dangerous", "workspace_auto"], width=18, state="readonly"))
        _g(1, "Max Agent Iterations:", tk.Spinbox(grid, from_=1, to=20, textvariable=self.ag_iter_var, width=8))
        _g(2, "Max Agent Tool Calls:", tk.Spinbox(grid, from_=1, to=30, textvariable=self.ag_calls_var, width=8))
        _g(3, "Max Agent Execution Time (sec):", tk.Spinbox(grid, from_=15, to=300, increment=15, textvariable=self.ag_time_var, width=8))
        _g(4, "Research Agent Depth:", ttk.Combobox(grid, textvariable=self.res_depth_var, values=["quick", "standard", "deep"], width=14, state="readonly"))
        _g(5, "Blender Script Auto-Repair Limit:", tk.Spinbox(grid, from_=0, to=3, textvariable=self.bl_retry_var, width=8))

        tk.Label(self.tab_agent, text="Approved Local Workspaces:", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 10, "bold")).pack(anchor="w", pady=(10, 4))
        self.ws_list = tk.Listbox(self.tab_agent, height=5, bg=p["BG_CARD"], fg=p["FG_BODY"], bd=0, font=(FONT_MONO, 9))
        self.ws_list.pack(fill=tk.X)
        for w in self.settings.get("approved_workspaces") or []:
            self.ws_list.insert(tk.END, w)

        wbtns = tk.Frame(self.tab_agent, bg=p["BG_SURFACE"])
        wbtns.pack(fill=tk.X, pady=6)
        tk.Button(wbtns, text="+ Approve Folder...", command=self._add_ws, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(wbtns, text="Remove Selected", command=self._rm_ws, bg="#3b1d22", fg="#ffffff", bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT)
        tk.Button(wbtns, text="Save Agent & Workspace Settings", command=self._save_agent, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=14, pady=5, font=(FONT_UI, 9, "bold"), cursor="hand2").pack(side=tk.RIGHT)

    def _add_ws(self) -> None:
        folder = filedialog.askdirectory(title="Approve Workspace Folder", parent=self)
        if folder:
            ap = os.path.abspath(folder)
            if ap not in self.ws_list.get(0, tk.END):
                self.ws_list.insert(tk.END, ap)

    def _rm_ws(self) -> None:
        sel = self.ws_list.curselection()
        if sel:
            self.ws_list.delete(sel[0])

    def _save_agent(self) -> None:
        self.settings.update({
            "agent_permission_level": self.ag_perm_var.get(),
            "agent_max_iterations": int(self.ag_iter_var.get()),
            "agent_max_tool_calls": int(self.ag_calls_var.get()),
            "agent_max_time_s": int(self.ag_time_var.get()),
            "research_depth": self.res_depth_var.get(),
            "blender_max_retries": int(self.bl_retry_var.get()),
            "approved_workspaces": list(self.ws_list.get(0, tk.END)),
        })
        self._notify_saved()
        messagebox.showinfo("Saved", "Agent & workspace settings saved.", parent=self)

    # --- Tab 5: Retention / Archive / Trash ---
    def _build_retention(self) -> None:
        p = self.pal
        days = int(self.settings.get("retention_days") if self.settings.get("retention_days") is not None else 30)
        self.ret_var = tk.StringVar(value="Never" if days == 0 else str(days))
        self.excl_pin_var = tk.BooleanVar(value=bool(self.settings.get("exclude_pinned", True)))
        self.excl_proj_var = tk.BooleanVar(value=bool(self.settings.get("exclude_projects", True)))

        ctrl = tk.Frame(self.tab_retention, bg=p["BG_SURFACE"])
        ctrl.pack(fill=tk.X, pady=(0, 8))
        tk.Label(ctrl, text="Auto-expire inactive chats (days):", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT)
        ttk.Combobox(ctrl, textvariable=self.ret_var, values=["7", "14", "30", "60", "90", "Never"], width=8, state="readonly").pack(side=tk.LEFT, padx=8)
        tk.Checkbutton(ctrl, text="Exclude Pinned", variable=self.excl_pin_var, bg=p["BG_SURFACE"], fg=p["FG_BODY"], selectcolor=p["BG_CARD"]).pack(side=tk.LEFT, padx=6)
        tk.Checkbutton(ctrl, text="Exclude Projects", variable=self.excl_proj_var, bg=p["BG_SURFACE"], fg=p["FG_BODY"], selectcolor=p["BG_CARD"]).pack(side=tk.LEFT, padx=6)
        tk.Button(ctrl, text="Save Policy", command=self._save_retention, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.RIGHT)

        self.warn_lbl = tk.Label(self.tab_retention, text="", bg=p["BG_SURFACE"], fg=p["WARNING"], font=(FONT_UI, 9), anchor="w")
        self.warn_lbl.pack(fill=tk.X, pady=(2, 6))

        lists_row = tk.Frame(self.tab_retention, bg=p["BG_SURFACE"])
        lists_row.pack(fill=tk.BOTH, expand=True)

        arch_col = tk.Frame(lists_row, bg=p["BG_SURFACE"])
        arch_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 8))
        tk.Label(arch_col, text="Archived Conversations", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 10, "bold")).pack(anchor="w")
        self.arch_list = tk.Listbox(arch_col, bg=p["BG_CARD"], fg=p["FG_BODY"], bd=0, font=(FONT_UI, 9))
        self.arch_list.pack(fill=tk.BOTH, expand=True, pady=4)
        tk.Button(arch_col, text="Restore from Archive", command=self._restore_archive, bg=p["BG_HOVER"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=5, cursor="hand2").pack(anchor="w")

        trash_col = tk.Frame(lists_row, bg=p["BG_SURFACE"])
        trash_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(8, 0))
        tk.Label(trash_col, text="Trash (7-day recovery window)", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 10, "bold")).pack(anchor="w")
        self.trash_list = tk.Listbox(trash_col, bg=p["BG_CARD"], fg=p["FG_BODY"], bd=0, font=(FONT_UI, 9))
        self.trash_list.pack(fill=tk.BOTH, expand=True, pady=4)
        tbtns = tk.Frame(trash_col, bg=p["BG_SURFACE"])
        tbtns.pack(fill=tk.X)
        tk.Button(tbtns, text="Restore", command=self._restore_trash, bg=p["BG_HOVER"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(tbtns, text="Delete Permanently", command=self._purge_trash, bg="#5a1d24", fg="#ffffff", bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT)
        tk.Button(tbtns, text="Sweep Now", command=self._sweep_now, bg=p["BG_HOVER"], fg=p["FG_MUTED"], bd=0, padx=8, pady=5, cursor="hand2").pack(side=tk.RIGHT)

        self._reload_retention()

    def _reload_retention(self) -> None:
        self._arch_rows = list_conversations(section="archived", limit=100)
        self._trash_rows = list_conversations(section="trashed", limit=100)
        self.arch_list.delete(0, tk.END)
        for c in self._arch_rows:
            self.arch_list.insert(tk.END, f"{c['title']}  ({c['last_activity_at'][:10]})")
        self.trash_list.delete(0, tk.END)
        for c in self._trash_rows:
            self.trash_list.insert(tk.END, f"{c['title']}  [trashed {c['trashed_at'][:10]}]")
        exp = get_expiring_soon(warn_days=5, settings=self.settings)
        self.warn_lbl.config(
            text=(f"Warning: {len(exp)} conversation(s) will expire within 5 days." if exp else "No conversations nearing automatic expiration.")
        )

    def _save_retention(self) -> None:
        val = self.ret_var.get()
        self.settings["retention_days"] = 0 if val == "Never" else int(val)
        self.settings["exclude_pinned"] = bool(self.excl_pin_var.get())
        self.settings["exclude_projects"] = bool(self.excl_proj_var.get())
        self._notify_saved()
        self._reload_retention()

    def _restore_archive(self) -> None:
        sel = self.arch_list.curselection()
        if not sel:
            return
        set_archived(self._arch_rows[sel[0]]["id"], False)
        self._reload_retention()
        if self.on_sidebar_refresh:
            self.on_sidebar_refresh()

    def _restore_trash(self) -> None:
        sel = self.trash_list.curselection()
        if not sel:
            return
        restore_from_trash(self._trash_rows[sel[0]]["id"])
        self._reload_retention()
        if self.on_sidebar_refresh:
            self.on_sidebar_refresh()

    def _purge_trash(self) -> None:
        sel = self.trash_list.curselection()
        if not sel:
            return
        row = self._trash_rows[sel[0]]
        if messagebox.askyesno("Permanent Delete", f"Permanently delete '{row['title']}' and its messages/index?", parent=self):
            permanently_delete_conversation(row["id"])
            self._reload_retention()
            if self.on_sidebar_refresh:
                self.on_sidebar_refresh()

    def _sweep_now(self) -> None:
        res = run_retention_sweep(self.settings)
        self._reload_retention()
        if self.on_sidebar_refresh:
            self.on_sidebar_refresh()
        messagebox.showinfo("Retention Sweep", f"Moved {len(res['trashed'])} to Trash; purged {len(res['purged'])} expired.", parent=self)

    # --- Tab 6: Storage & Backups ---
    def _build_storage(self) -> None:
        p = self.pal
        bbar = tk.Frame(self.tab_storage, bg=p["BG_SURFACE"])
        bbar.pack(fill=tk.X, pady=(0, 8))
        tk.Label(bbar, text="AI Model Storage Allowance in GB (default 20, 0 = Unlimited):", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT)
        raw_lim = self.settings.get("max_storage_gb")
        init_lim = 20.0 if raw_lim is None else float(raw_lim)
        self.budget_gb_var = tk.DoubleVar(value=init_lim)
        tk.Spinbox(bbar, from_=0.0, to=500.0, increment=5.0, textvariable=self.budget_gb_var, width=8).pack(side=tk.LEFT, padx=8)
        tk.Button(bbar, text="Save Budget", command=self._save_budget, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bbar, text="20 GB Default", command=self._set_default_budget, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bbar, text="Unlimited (0)", command=self._set_unlimited_budget, bg=p["BG_CARD"], fg=p["SUCCESS"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT)

        self.storage_lbl = tk.Label(self.tab_storage, text="", bg=p["BG_CODE"], fg=p["FG_BODY"], font=(FONT_MONO, 9), justify=tk.LEFT, anchor="nw", padx=12, pady=10)
        self.storage_lbl.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        btns = tk.Frame(self.tab_storage, bg=p["BG_SURFACE"])
        btns.pack(fill=tk.X)
        tk.Button(btns, text="Create DB Backup", command=self._do_backup, bg=p["ACCENT"], fg="#ffffff", bd=0, padx=10, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(btns, text="Full Checkpoint", command=self._do_checkpoint, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(btns, text="Restore Backup...", command=self._do_restore, bg=p["BG_HOVER"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(btns, text="Clean Incomplete Staging", command=self._clean_staging, bg=p["BG_CARD"], fg=p["WARNING"], bd=0, padx=10, pady=6, cursor="hand2").pack(side=tk.LEFT)
        tk.Button(btns, text="↻ Refresh", command=self._refresh_storage, bg=p["BG_HOVER"], fg=p["FG_MUTED"], bd=0, padx=10, pady=6, cursor="hand2").pack(side=tk.RIGHT)
        self._refresh_storage()

    def _set_default_budget(self) -> None:
        self.budget_gb_var.set(20.0)
        self._save_budget()

    def _set_unlimited_budget(self) -> None:
        self.budget_gb_var.set(0.0)
        self._save_budget()

    def _save_budget(self) -> None:
        self.settings["max_storage_gb"] = max(0.0, float(self.budget_gb_var.get()))
        self._notify_saved()
        self._refresh_storage()

    def _refresh_storage(self) -> None:
        st = get_storage_stats()
        if st.get("unlimited") or st["max_storage_gb"] <= 0:
            usage_line = f"AI Model Storage : {_fmt_bytes(st['total_ai_models_bytes'])} / Unlimited"
            avail_line = f"Safe Available   : {_fmt_bytes(st['remaining_bytes'])} (keeping 5 GB OS margin)"
        else:
            usage_line = f"AI Model Storage : {_fmt_bytes(st['total_ai_models_bytes'])} / {_fmt_bytes(st['max_bytes'])} ({st['percent_used']:.1f}%)"
            avail_line = f"Model Allowance Remaining : {_fmt_bytes(st['remaining_bytes'])}"
        lines = [
            f"Memory Directory : {st['root']}",
            f"LLM Models       : {_fmt_bytes(st['llm_models_bytes'])}",
            f"2D Image Models  : {_fmt_bytes(st['sd_models_bytes'])}",
            f"3D ONNX Models   : {_fmt_bytes(st['threed_models_bytes'])}",
            f"Voice Models     : {_fmt_bytes(st['voice_models_bytes'])}",
            usage_line,
            avail_line,
            f"Caches & Memory (outside 20 GB model allowance): {_fmt_bytes(st['cache_bytes'])} cache | {_fmt_bytes(st['database_bytes'])} DBs | {_fmt_bytes(st['backup_bytes'])} backups",
            f"Staging/Temp DL  : {_fmt_bytes(st['staging_bytes'])}",
            f"NVMe SSD Free    : {_fmt_bytes(st['disk_free_bytes'])} / {_fmt_bytes(st['disk_total_bytes'])}",
            f"FTS5 Index       : {'Active' if st['fts5_ready'] else 'On first msg'}   |   Last Backup: {st['last_backup_at']}",
        ]
        if st["warning"]:
            lines.append(f"WARNING          : {st['warning']}")
        self.storage_lbl.config(text="\n".join(lines))

    def _do_backup(self) -> None:
        _ok, msg = create_backup(force=True)
        self._refresh_storage()
        messagebox.showinfo("Backup", msg, parent=self)

    def _do_checkpoint(self) -> None:
        _ok, path = create_full_checkpoint("user")
        self._refresh_storage()
        messagebox.showinfo("Checkpoint Created", f"Saved DB + config checkpoint:\n{path}", parent=self)

    def _clean_staging(self) -> None:
        removed = cleanup_staging_incomplete()
        self._refresh_storage()
        messagebox.showinfo("Staging Cleaned", f"Removed {len(removed)} incomplete download/temp artifact(s).", parent=self)

    def _do_restore(self) -> None:
        paths = ensure_storage_layout()
        chosen = filedialog.askopenfilename(
            title="Select SQLite Backup (.db)", initialdir=paths["backups"], filetypes=[("SQLite DB", "*.db")]
        )
        if not chosen:
            return
        bn = os.path.basename(chosen)
        tkey = "memory_db" if "memory_db" in bn else ("audit_db" if "audit_db" in bn else "conversations_db")
        _ok, msg = restore_backup(chosen, target_key=tkey)
        self._refresh_storage()
        if self.on_sidebar_refresh:
            self.on_sidebar_refresh()
        messagebox.showinfo("Restore", msg, parent=self)

    # --- Tab 7: Diagnostics ---
    def _build_diagnostics(self) -> None:
        p = self.pal
        bar = tk.Frame(self.tab_diag, bg=p["BG_SURFACE"])
        bar.pack(fill=tk.X, pady=(0, 8))
        tk.Button(bar, text="▶ Run Full System Check", command=lambda: self._run_diag(False), bg=p["ACCENT"], fg="#ffffff", bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bar, text="⚡ Run + Smoke Test LLM", command=lambda: self._run_diag(True), bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bar, text="Last Prompt Trace", command=self._reload_last_turn_diag, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=(0, 6))
        tk.Button(bar, text="Export Report...", command=self._export_diag, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=5, cursor="hand2").pack(side=tk.RIGHT)

        self.diag_txt = scrolledtext.ScrolledText(self.tab_diag, bg=p["BG_CODE"], fg=p["FG_BODY"], font=(FONT_MONO, 9), wrap=tk.WORD, bd=0, padx=10, pady=8)
        self.diag_txt.pack(fill=tk.BOTH, expand=True)
        enable_readonly_text_copy(self.diag_txt, root=self, theme_name=self.settings.get("theme", "dark"))
        self._run_diag(False)

    def _run_diag(self, smoke: bool) -> None:
        self.diag_txt.config(state=tk.NORMAL)
        self.diag_txt.delete("1.0", tk.END)
        self.diag_txt.insert(tk.END, "Running live diagnostics across hardware, models, tools, web & databases...\n")
        self.diag_txt.config(state=tk.DISABLED)

        def _worker() -> None:
            rep = run_all_diagnostics(include_smoke_test=smoke)

            def _ui() -> None:
                if not self.winfo_exists() or not self.diag_txt.winfo_exists():
                    return
                self._last_diag_report = rep
                s = rep["summary"]
                lines = [
                    f"AI Toolkit Diagnostics ({rep['generated_at']})",
                    f"Summary: {s['pass']} PASS | {s['warn']} WARN | {s['fail']} FAIL (Total {s['total']})",
                    "-" * 78,
                ]
                for c in rep["checks"]:
                    lines.append(f"[{c['status']}] {c['category']} · {c['name']}\n       {c['details']}")
                    if c.get("error"):
                        lines.append(f"       Note/Error: {c['error']}")
                self.diag_txt.config(state=tk.NORMAL)
                self.diag_txt.delete("1.0", tk.END)
                self.diag_txt.insert(tk.END, "\n".join(lines))
                self.diag_txt.config(state=tk.DISABLED)

            self.after(0, _ui)

        threading.Thread(target=_worker, daemon=True).start()

    def _reload_last_turn_diag(self) -> None:
        paths = ensure_storage_layout()
        dfile = os.path.join(paths["config"], "last_diagnostics.json")
        self.diag_txt.config(state=tk.NORMAL)
        self.diag_txt.delete("1.0", tk.END)
        if not os.path.exists(dfile):
            self.diag_txt.insert(tk.END, "No turn diagnostics recorded yet. Send a chat message first.")
        else:
            with open(dfile, "r", encoding="utf-8") as f:
                self.diag_txt.insert(tk.END, json.dumps(json.load(f), indent=2, ensure_ascii=False))
        self.diag_txt.config(state=tk.DISABLED)

    def _export_diag(self) -> None:
        out_path = filedialog.asksaveasfilename(
            title="Export Diagnostics Report",
            defaultextension=".md",
            initialfile="ai_toolkit_diagnostics.md",
            filetypes=[("Markdown Report", "*.md"), ("JSON Report", "*.json")],
            parent=self,
        )
        if not out_path:
            return
        fmt = "json" if out_path.lower().endswith(".json") else "md"
        export_diagnostics_report(out_path, fmt=fmt, report=self._last_diag_report)
        messagebox.showinfo("Exported", f"Diagnostics exported to:\n{out_path}", parent=self)
