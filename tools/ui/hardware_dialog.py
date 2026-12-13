"""One-Time Hardware Scan, Manual Overrides, On-Demand Resource Monitor & Sampling/Context Controls."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from core.hardware_monitor import (
    RESOURCE_PROFILES,
    apply_hardware_overrides,
    estimate_model_fit,
    get_live_metrics,
    run_hardware_scan,
)
from core.inference_engine import get_engine
from core.model_manager import CONTEXT_PRESETS
from storage.storage_manager import load_settings, save_settings
from .theme import FONT_MONO, FONT_UI, get_palette


class HardwareResourceDialog(tk.Toplevel):
    """Hardware profile, on-demand resource monitor, model unload & sampling/context parameters."""

    def __init__(self, parent: tk.Tk, *, on_settings_changed=None) -> None:
        super().__init__(parent)
        self.on_settings_changed = on_settings_changed
        self.settings = load_settings()
        self.pal = get_palette(self.settings.get("theme", "dark"))
        p = self.pal

        self.title("AI Toolkit — Hardware Profile & Resource Manager")
        self.geometry("860x620")
        self.minsize(740, 520)
        self.transient(parent)
        self.configure(bg=p["BG_APP"])

        nb = ttk.Notebook(self)
        nb.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        self.tab_hw = tk.Frame(nb, bg=p["BG_SURFACE"], padx=14, pady=12)
        self.tab_res = tk.Frame(nb, bg=p["BG_SURFACE"], padx=14, pady=12)
        nb.add(self.tab_hw, text="  Hardware Scan & Overrides  ")
        nb.add(self.tab_res, text="  Resource Monitor, Context & Sampling  ")

        self._build_hw_tab()
        self._build_res_tab()
        self.refresh_hw(force=False)
        self.refresh_live_metrics(probe_vram=False)
        self.grab_set()

    def _build_hw_tab(self) -> None:
        p = self.pal
        top = tk.Frame(self.tab_hw, bg=p["BG_SURFACE"])
        top.pack(fill=tk.X, pady=(0, 8))
        tk.Label(
            top, text="Saved Hardware Profile (One-Time Scan — No Background Polling)",
            bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 11, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(
            top, text="↻ Manual Rescan", command=lambda: self.refresh_hw(force=True),
            bg=p["ACCENT"], fg="#ffffff", bd=0, padx=10, pady=5, cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.hw_text = scrolledtext.ScrolledText(
            self.tab_hw, height=16, bg=p["BG_CODE"], fg=p["FG_BODY"], font=(FONT_MONO, 9), bd=0, padx=10, pady=8, state=tk.DISABLED
        )
        self.hw_text.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        ov = tk.Frame(self.tab_hw, bg=p["BG_SURFACE"])
        ov.pack(fill=tk.X)
        tk.Label(ov, text="Manual Overrides — VRAM (GB):", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT)
        self.ov_vram_var = tk.StringVar()
        tk.Entry(ov, textvariable=self.ov_vram_var, width=8, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0).pack(side=tk.LEFT, padx=6, ipady=3)
        tk.Label(ov, text="RAM (GB):", bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9)).pack(side=tk.LEFT, padx=(6, 0))
        self.ov_ram_var = tk.StringVar()
        tk.Entry(ov, textvariable=self.ov_ram_var, width=8, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0).pack(side=tk.LEFT, padx=6, ipady=3)
        tk.Button(ov, text="Apply Corrections", command=self._save_overrides, bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.LEFT, padx=8)

    def refresh_hw(self, force: bool = False) -> None:
        hw = run_hardware_scan(force_refresh=force)
        self.ov_vram_var.set(str((hw.get("manual_overrides") or {}).get("vram_dedicated_gb", "")))
        self.ov_ram_var.set(str((hw.get("manual_overrides") or {}).get("ram_total_gb", "")))
        drives_str = ", ".join(f"{d['drive']} ({d['free_gb']}/{d['total_gb']} GB free)" for d in hw.get("drives", []))
        rt = hw.get("runtimes") or {}
        lines = [
            f"Scanned At      : {hw.get('scanned_at')}",
            f"CPU             : {hw.get('cpu_name')} ({hw.get('cpu_cores')} cores / {hw.get('cpu_threads')} threads)",
            f"System RAM      : {hw.get('ram_total_gb')} GB total ({hw.get('ram_available_gb')} GB available at scan)",
            f"Primary GPU     : {hw.get('gpu_name')} (Driver {hw.get('gpu_driver')})",
            f"Dedicated VRAM  : {hw.get('vram_dedicated_gb')} GB ({hw.get('vulkan_device')}, free at scan: {hw.get('vram_free_gb_at_scan')} GB)",
            f"Backends        : Vulkan={hw.get('vulkan_supported')} | DirectML={hw.get('directml_supported')} | CUDA={hw.get('cuda_supported')}",
            f"ONNX Providers  : {', '.join(hw.get('ort_providers') or [])}",
            f"Windows OS      : {hw.get('os_caption')} (Build {hw.get('os_build')})",
            f"Storage Drives  : {drives_str}",
            f"Runtimes        : llama-server={rt.get('llama_server')} | sd-cli={rt.get('sd_cli')} | RealESRGAN={rt.get('realesrgan')} | Blender={rt.get('blender')} | Ollama={rt.get('ollama_cli')}",
            f"Summary         : {hw.get('explanation')}",
        ]
        self.hw_text.config(state=tk.NORMAL)
        self.hw_text.delete("1.0", tk.END)
        self.hw_text.insert(tk.END, "\n".join(lines))
        self.hw_text.config(state=tk.DISABLED)

    def _save_overrides(self) -> None:
        ov = {}
        try:
            if self.ov_vram_var.get().strip():
                ov["vram_dedicated_gb"] = float(self.ov_vram_var.get().strip())
            else:
                ov["vram_dedicated_gb"] = ""
            if self.ov_ram_var.get().strip():
                ov["ram_total_gb"] = float(self.ov_ram_var.get().strip())
            else:
                ov["ram_total_gb"] = ""
        except ValueError:
            messagebox.showwarning("Invalid Input", "Enter numeric GB values.", parent=self)
            return
        apply_hardware_overrides(ov)
        self.refresh_hw(force=False)
        messagebox.showinfo("Saved", "Manual hardware corrections saved.", parent=self)

    def _build_res_tab(self) -> None:
        p = self.pal
        mon_top = tk.Frame(self.tab_res, bg=p["BG_SURFACE"])
        mon_top.pack(fill=tk.X, pady=(0, 6))
        tk.Label(mon_top, text="On-Demand Resource Status", bg=p["BG_SURFACE"], fg=p["FG_PRIMARY"], font=(FONT_UI, 11, "bold")).pack(side=tk.LEFT)
        tk.Button(mon_top, text="↻ Refresh Metrics (+VRAM)", command=lambda: self.refresh_live_metrics(probe_vram=True), bg=p["BG_CARD"], fg=p["FG_PRIMARY"], bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.RIGHT, padx=(6, 0))
        tk.Button(mon_top, text="⏹ Unload Active Model", command=self._unload_model, bg="#5a1d24", fg="#ffffff", bd=0, padx=10, pady=4, cursor="hand2").pack(side=tk.RIGHT)

        self.live_lbl = tk.Label(self.tab_res, text="", bg=p["BG_CODE"], fg=p["FG_BODY"], font=(FONT_MONO, 9), justify=tk.LEFT, anchor="nw", padx=10, pady=8)
        self.live_lbl.pack(fill=tk.X, pady=(0, 10))

        # Resource Profile + Context Preset
        grid = tk.Frame(self.tab_res, bg=p["BG_SURFACE"])
        grid.pack(fill=tk.X)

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

        def _row(parent, r, label, widget_fn):
            tk.Label(parent, text=label, bg=p["BG_SURFACE"], fg=p["FG_BODY"], font=(FONT_UI, 9), anchor="w").grid(row=r, column=0, sticky="w", pady=4, padx=(0, 12))
            w = widget_fn(parent)
            w.grid(row=r, column=1, sticky="w", pady=4)
            return w

        prof_cb = _row(grid, 0, "Resource Profile:", lambda f: ttk.Combobox(f, textvariable=self.res_prof_var, values=list(RESOURCE_PROFILES.keys()), width=18, state="readonly"))
        prof_cb.bind("<<ComboboxSelected>>", self._on_profile_selected)
        ctx_cb = _row(grid, 1, "Context Preset:", lambda f: ttk.Combobox(f, textvariable=self.ctx_preset_var, values=list(CONTEXT_PRESETS.keys()), width=18, state="readonly"))
        ctx_cb.bind("<<ComboboxSelected>>", self._on_ctx_preset_selected)

        _row(grid, 2, "Context Window (tokens):", lambda f: tk.Spinbox(f, from_=512, to=32768, increment=512, textvariable=self.ctx_size_var, width=10))
        _row(grid, 3, "Max Response Tokens:", lambda f: tk.Spinbox(f, from_=128, to=8192, increment=128, textvariable=self.max_out_var, width=10))
        _row(grid, 4, "CPU Threads:", lambda f: tk.Spinbox(f, from_=1, to=12, textvariable=self.threads_var, width=10))
        _row(grid, 5, "GPU Layers (0=CPU, 99=Full GPU):", lambda f: tk.Spinbox(f, from_=0, to=99, textvariable=self.ngl_var, width=10))
        _row(grid, 6, "KV Cache Quant / Flash Attn:", lambda f: self._pair_combos(f))
        _row(grid, 7, "Sampling (Temp / Top-P / Top-K):", lambda f: self._sampling_row(f))
        _row(grid, 8, "Repeat Penalty / Seed (-1=Rand):", lambda f: self._rep_seed_row(f))

        tk.Button(
            self.tab_res, text="Save Resource & Sampling Settings", command=self._save_res,
            bg=p["ACCENT"], fg="#ffffff", bd=0, padx=14, pady=7, font=(FONT_UI, 9, "bold"), cursor="hand2",
        ).pack(anchor="w", pady=12)

    def _pair_combos(self, parent) -> tk.Frame:
        f = tk.Frame(parent, bg=self.pal["BG_SURFACE"])
        ttk.Combobox(f, textvariable=self.kv_var, values=["q8_0", "f16", "q4_0", ""], width=8, state="readonly").pack(side=tk.LEFT, padx=(0, 8))
        ttk.Combobox(f, textvariable=self.fa_var, values=["on", "auto", "off"], width=8, state="readonly").pack(side=tk.LEFT)
        return f

    def _sampling_row(self, parent) -> tk.Frame:
        f = tk.Frame(parent, bg=self.pal["BG_SURFACE"])
        tk.Spinbox(f, from_=0.0, to=2.0, increment=0.05, format="%.2f", textvariable=self.temp_var, width=6).pack(side=tk.LEFT, padx=(0, 6))
        tk.Spinbox(f, from_=0.1, to=1.0, increment=0.05, format="%.2f", textvariable=self.top_p_var, width=6).pack(side=tk.LEFT, padx=(0, 6))
        tk.Spinbox(f, from_=1, to=200, textvariable=self.top_k_var, width=6).pack(side=tk.LEFT)
        return f

    def _rep_seed_row(self, parent) -> tk.Frame:
        f = tk.Frame(parent, bg=self.pal["BG_SURFACE"])
        tk.Spinbox(f, from_=1.0, to=1.5, increment=0.02, format="%.2f", textvariable=self.rep_var, width=6).pack(side=tk.LEFT, padx=(0, 8))
        tk.Spinbox(f, from_=-1, to=999999, textvariable=self.seed_var, width=9).pack(side=tk.LEFT)
        return f

    def _on_profile_selected(self, _e=None) -> None:
        prof = RESOURCE_PROFILES.get(self.res_prof_var.get())
        if prof:
            self.threads_var.set(prof["cpu_threads"])
            self.ctx_size_var.set(prof["ctx_size"])
            self.max_out_var.set(prof["max_output_tokens"])
            self.kv_var.set(prof["kv_quant"])
            self.fa_var.set(prof["flash_attn"])
            self.ngl_var.set(prof["gpu_layers"])

    def _on_ctx_preset_selected(self, _e=None) -> None:
        cp = CONTEXT_PRESETS.get(self.ctx_preset_var.get())
        if cp:
            self.ctx_size_var.set(int(cp["ctx_size"]))
            self.max_out_var.set(int(cp["max_output_tokens"]))

    def refresh_live_metrics(self, probe_vram: bool = False) -> None:
        m = get_live_metrics(get_engine(), probe_vram=probe_vram)
        eng = m["engine"]
        lm = eng.get("last_metrics") or {}
        vram_line = f"{m['vram_free_gb']} / {m['vram_total_gb']} GB free" if m.get("vram_total_gb") else "Click 'Refresh Metrics (+VRAM)' to probe"
        txt = (
            f"CPU Load      : {m['cpu_load_pct'] if m['cpu_load_pct'] is not None else 'N/A'}%   |   "
            f"RAM: {m['ram_used_gb']} / {m['ram_total_gb']} GB ({m['ram_used_pct']}%)\n"
            f"GPU VRAM      : {vram_line}   |   Temp/Power: Not exposed by Windows Arc driver\n"
            f"Loaded Model  : {eng.get('model_name') or 'None (Unloaded)'} [{eng.get('backend', 'Idle')}] Ctx={eng.get('ctx_size', 0)}\n"
            f"Last Inference: {lm.get('tok_per_s', 'N/A')} tok/s | Prompt {lm.get('prompt_tok_per_s', 'N/A')} tok/s | Load {eng.get('load_time_s', 0)}s"
        )
        self.live_lbl.config(text=txt)

    def _unload_model(self) -> None:
        unloaded = get_engine().unload()
        self.refresh_live_metrics(probe_vram=True)
        messagebox.showinfo("Model Unloaded", "Active llama-server unloaded cleanly." if unloaded else "No model was loaded.", parent=self)

    def _save_res(self) -> None:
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
        save_settings(self.settings)
        if self.on_settings_changed:
            self.on_settings_changed(self.settings)
        messagebox.showinfo("Saved", "Resource & sampling settings saved.", parent=self)
