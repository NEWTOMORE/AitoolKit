"""Unified dark Antigravity / Gemini local AI workstation for C:\\AI_Toolkit."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from blender_client import is_blender_connected
from computer_access.computer_manager import ComputerAccessManager
from computer_access.intent_planner import plan_computer_actions
from core.context_manager import build_incremental_summary, resolve_context
from core.hardware_monitor import run_hardware_scan
from core.inference_engine import (
    LLAMA_CLI_EXE,
    get_engine,
    run_chat_cli_fallback,
)
from core.model_router import select_model_for_turn
from core.prompt_engine import build_turn_prompts
from memory.conversation_store import (
    append_message,
    create_conversation,
    delete_last_assistant_message,
    get_active_state,
    get_conversation,
    get_expiring_soon,
    get_messages,
    list_projects,
    run_retention_sweep,
    update_active_state,
    update_message_and_truncate,
    upsert_project,
)
from memory.memory_manager import extract_and_store, get_project_continuity, retrieve_relevant
from memory.memory_storage import add_or_update_memory
from models_hub.registry import find_registered_model, list_models, sync_installed_models
from orchestrator.agent_engine import run_agent_loop
from orchestrator.tool_registry import execute_tool, parse_tool_calls
from research.live_info import (
    extract_weather_location,
    fetch_weather,
    get_local_datetime_summary,
    needs_time_context,
    needs_weather,
)
from research.source_filter import detect_source_notes
from storage.storage_manager import (
    check_storage_budget,
    create_backup,
    ensure_storage_layout,
    load_settings,
)
from ui.activity_indicators import ActivityBar
from ui.approval_dialog import AuditHistoryDialog, CommandApprovalDialog
from ui.hardware_dialog import HardwareResourceDialog
from ui.markdown_renderer import MarkdownRenderer
from ui.memory_dialog import MemoryDialog
from ui.model_library_dialog import ModelLibraryDialog
from ui.settings_dialog import SettingsAndDiagnosticsDialog
from ui.sidebar_conversations import ConversationSidebar
from ui.sources_bar import SourcesBar
from ui.theme import apply_reading_margins, enable_readonly_text_copy, get_palette, setup_chat_tags
from verification.verifier import (
    check_python_syntax,
    evaluate_math_prompt,
    strip_inline_citations_prose_only,
    verify_citations,
)

try:
    from PIL import Image, ImageGrab, ImageOps, ImageTk
    HAS_IMAGETK = True
except Exception:
    ImageGrab = None
    HAS_IMAGETK = False

BIN_DIR = r"C:\AI_Toolkit\bin"
TOOLS_DIR = r"C:\AI_Toolkit\tools"
CONFIG_DIR = r"C:\AI_Toolkit\config"
PROJECTS_FILE = os.path.join(CONFIG_DIR, "projects.json")
ICON_PATH = os.path.join(CONFIG_DIR, "ai_toolkit.ico")
PYTHON_EXE = r"C:\AI_Toolkit\tools\shared_env\Scripts\python.exe"
SD_CLI_EXE = r"C:\AI_Toolkit\tools\sd_vulkan\sd-cli.exe"
REALESRGAN_EXE = r"C:\AI_Toolkit\tools\realesrgan\realesrgan-ncnn-vulkan.exe"
SD_MODEL_DIR = r"C:\AI_Toolkit\models\sd"
OLLAMA_MODEL_DIR = r"C:\AI_Toolkit\models\ollama"
VOICES_BIN = r"C:\AI_Toolkit\models\voice\voices-v1.0.bin"
DEFAULT_OUTPUT_DIR = r"C:\Users\User X\Downloads"

HERETIC_URL = "https://huggingface.co/mradermacher/gemma-4-E4B-it-heretic-GGUF/resolve/main/gemma-4-E4B-it-heretic.Q4_K_M.gguf"
HERETIC_PATH = os.path.join(OLLAMA_MODEL_DIR, "gemma-4-E4B-it-heretic.Q4_K_M.gguf")

BG_CANVAS = "#0e0f13"
BG_SIDEBAR = "#14161c"
BG_CARD = "#1c1f28"
BG_HOVER = "#202430"
BG_ACTIVE = "#252834"
BORDER_SUBTLE = "#2b2f3c"
FG_PRIMARY = "#ececf1"
FG_BODY = "#d4d7e1"
FG_MUTED = "#8e929f"
ACCENT = "#4f46e5"
ACCENT_HOVER = "#6366f1"
DANGER = "#dc2626"
DANGER_HOVER = "#ef4444"
SUCCESS = "#10b981"

DEFAULT_VOICES = [
    "Storyteller (Dynamic)", "Storyteller (Warm)", "Storyteller (Suspense)",
    "Storyteller (Happy)", "Storyteller (Sad)", "Storyteller (Calm)",
    "af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky",
    "am_adam", "am_michael", "am_fenrir", "am_onyx",
    "bf_emma", "bf_isabella", "bm_daniel", "bm_george",
]

STORY_NARRATORS = [
    "Auto (Female Narrator)",
    "Auto (Male Narrator)",
    "Bangla Female (Natural)",
    "Bangla Male (Deep)",
    "English Female (Warm)",
    "English Male (Presentation)",
    "Hindi Female (Clear)",
    "Hindi Male (Steady)",
]

MODES = [
    ("chat", "AI Chat & Agent", "Chat, follow-ups, web research, or switch to Agent / Research mode..."),
    ("coding", "Coding Studio", "Write, debug, refactor, or review code with project context..."),
    ("blender", "Blender 5.2 Builder", "Describe 3D objects or drop a .txt/.md/.py/image file to build live in Blender 5.2..."),
    ("draw", "2D Art & Img2Img", "Describe 2D art/textures or attach an image for Img2Img editing (Arc Vulkan)..."),
    ("voice", "Voice & Story Studio", "Paste a Bangla/English/Hindi story, generate one, or attach audio for STT..."),
    ("music", "Music Studio", "Describe instrumental mood/style & optional lyrics to compose local stereo WAV..."),
    ("image3d", "Image & 3D Tools", "Drop or attach a .png/.jpg/.webp/.bmp image here to upscale, cut out, or build 3D..."),
]
MODE_TITLE_MAP = {mid: title for mid, title, _ph in MODES}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
AUDIO_EXTS = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac"}
PDF_EXTS = {".pdf"}
BLOCKED_BIN_EXTS = {".exe", ".dll", ".msi", ".iso", ".sys", ".zip", ".7z", ".rar"}
PROMPT_TEXT_EXTS = {".txt", ".md"}

WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
WM_DESTROY = 0x0002


def validate_file_for_mode(mode: str, filepath: str) -> tuple[bool, str]:
    """Validate whether a dropped/attached file matches the currently selected workspace."""
    ext = os.path.splitext(filepath)[1].lower()
    if mode in ("chat", "coding", "blender"):
        if ext in BLOCKED_BIN_EXTS:
            return False, f"Executable/archive files ('{ext}') are not supported in {MODE_TITLE_MAP[mode]}."
        return True, ""
    if mode == "draw":
        if ext in PROMPT_TEXT_EXTS or ext in IMAGE_EXTS:
            return True, ""
        return False, f"2D Art & Img2Img accepts prompt text (.txt, .md) or reference images for Img2Img, not '{ext}'."
    if mode == "voice":
        if ext in PROMPT_TEXT_EXTS or ext in AUDIO_EXTS:
            return True, ""
        return False, f"Voice Studio accepts scripts (.txt, .md) for TTS or audio files ({', '.join(sorted(AUDIO_EXTS))}) for STT."
    if mode == "music":
        if ext in PROMPT_TEXT_EXTS:
            return True, ""
        return False, f"Music Studio accepts lyric/prompt text (.txt, .md), not '{ext}'."
    if mode == "image3d":
        if ext in IMAGE_EXTS:
            return True, ""
        return False, f"Image & 3D Tools only accepts images (.png, .jpg, .jpeg, .webp, .bmp). '{ext or 'this file'}' was refused."
    return False, f"Unknown mode '{mode}'."


def load_projects_state() -> dict:
    fallback = {"active": DEFAULT_OUTPUT_DIR, "recent": [DEFAULT_OUTPUT_DIR]}
    if not os.path.exists(PROJECTS_FILE):
        return fallback
    try:
        with open(PROJECTS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return fallback
        active = str(data.get("active") or DEFAULT_OUTPUT_DIR)
        if not os.path.isdir(active):
            active = DEFAULT_OUTPUT_DIR
        recent = [str(p) for p in data.get("recent", []) if isinstance(p, str) and os.path.isdir(p)]
        if active not in recent:
            recent.insert(0, active)
        if DEFAULT_OUTPUT_DIR not in recent and os.path.isdir(DEFAULT_OUTPUT_DIR):
            recent.append(DEFAULT_OUTPUT_DIR)
        return {"active": active, "recent": recent[:6]}
    except Exception:
        return fallback


def save_projects_state(state: dict) -> None:
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(PROJECTS_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception:
        pass


def apply_dark_titlebar(root: tk.Tk) -> None:
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def load_voice_presets() -> list[str]:
    presets: list[str] = []
    if os.path.exists(VOICES_BIN):
        try:
            import numpy as np
            data = np.load(VOICES_BIN)
            presets = sorted(str(k) for k in data.files)
        except Exception:
            presets = []
    if not presets:
        presets = list(DEFAULT_VOICES)
    story_presets = [
        "Storyteller (Dynamic)", "Storyteller (Warm)", "Storyteller (Suspense)",
        "Storyteller (Happy)", "Storyteller (Sad)", "Storyteller (Calm)",
    ]
    return story_presets + [v for v in presets if v not in ("bn_female", *story_presets)]


def active_chat_short() -> str:
    if os.path.exists(HERETIC_PATH):
        return "Gemma 4 E4B Heretic"
    models = [m for m in glob.glob(os.path.join(OLLAMA_MODEL_DIR, "*.gguf")) if "mmproj" not in os.path.basename(m).lower()]
    if not models:
        return "No GGUF model"
    models.sort(key=os.path.getsize, reverse=True)
    return os.path.basename(models[0])


def active_coder_short() -> str:
    models = [m for m in glob.glob(os.path.join(OLLAMA_MODEL_DIR, "*.gguf")) if "mmproj" not in os.path.basename(m).lower()]
    if not models:
        return "No Coder GGUF"
    coders = [m for m in models if "coder" in os.path.basename(m).lower()]
    pool = coders if coders else models
    pool.sort(key=os.path.getsize, reverse=True)
    name = os.path.basename(pool[0])
    size_gb = os.path.getsize(pool[0]) / 1073741824
    return f"Coder: {name[:24]} ({size_gb:.1f} GB)"


def list_sd_models() -> list[str]:
    return sorted(
        os.path.basename(p)
        for p in glob.glob(os.path.join(SD_MODEL_DIR, "*.safetensors")) + glob.glob(os.path.join(SD_MODEL_DIR, "*.gguf"))
    )


def find_sd_model(preferred: str = "") -> str | None:
    models = glob.glob(os.path.join(SD_MODEL_DIR, "*.safetensors")) + glob.glob(os.path.join(SD_MODEL_DIR, "*.gguf"))
    if preferred:
        for m in models:
            if os.path.basename(m).lower() == preferred.lower():
                return m
    return models[0] if models else None


class AIToolkitGUI:
    """Unified dark/light local AI workstation for C:\\AI_Toolkit."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AI Toolkit  ·  Local AI Workstation (Arc A580 / Ryzen 5 5500)")
        self.root.geometry("1240x840")
        self.root.minsize(960, 660)
        self.root.configure(bg=BG_CANVAS)
        if os.path.exists(ICON_PATH):
            try:
                self.root.iconbitmap(ICON_PATH)
            except Exception:
                pass

        self.projects_state = load_projects_state()
        self.current_project_dir = self.projects_state["active"]
        os.environ["AI_OUTPUT_DIR"] = self.current_project_dir

        ensure_storage_layout()
        self.settings = load_settings()
        run_hardware_scan(force_refresh=False)
        sync_installed_models()

        for pdir in self.projects_state.get("recent", []):
            if os.path.isdir(pdir):
                upsert_project(os.path.basename(pdir) or pdir, workspace_dir=pdir)
        self._startup_retention = run_retention_sweep(self.settings)
        create_backup(force=False)

        self.current_mode = "chat"
        self.current_conv_id: str = ""
        self.pending_project_id: str | None = None
        self.is_temporary_chat: bool = bool(self.settings.get("temporary_chat_default", False))
        self.sidebar_visible: bool = True
        self.chat_history: list[tuple[str, str]] = []
        self._full_transcript: list[tuple[str, str]] = []
        self.active_proc: subprocess.Popen | None = None
        self.cancel_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self._temp_files: list[str] = []
        self._chat_images: list[object] = []
        self.attached_file: str | None = None
        self._wndproc_ref = None
        self._orig_wndproc = None
        self._hooked_hwnd = None
        self._last_metrics_str = ""
        self._last_ctx_str = f"Ctx 0/{int(self.settings.get('ctx_size') or 4096)}"
        self._force_next_web = False
        self._active_dl_cancel: threading.Event | None = None
        self._dl_banner_indeterminate = False
        self._dl_banner_dismiss_after: str | None = None
        self._dl_banner_can_pause = False

        # Control variables wired directly to runtime
        self.chat_temp_var = tk.DoubleVar(value=float(self.settings.get("temperature") or 0.7))
        web_map_rev = {"auto": "Auto", "off": "Off", "always": "Always"}
        self.web_mode_var = tk.StringVar(value=web_map_rev.get(str(self.settings.get("web_mode") or "auto"), "Auto"))
        self.agent_mode_var = tk.StringVar(value="Chat")   # 'Chat' | 'Agent' | 'Research Agent'
        self.model_select_var = tk.StringVar(value=self._initial_model_choice())
        self.cpu_only_var = tk.BooleanVar(value=(int(self.settings.get("gpu_layers") if self.settings.get("gpu_layers") is not None else 99) == 0))
        self.perm_mode_var = tk.StringVar(value=str(self.settings.get("permission_mode") or "DEFAULT"))
        self.perm_scope_var = tk.StringVar(value=str(self.settings.get("permission_scope") or "this_command"))
        self.computer_mgr = ComputerAccessManager(
            mode=self.perm_mode_var.get(),
            scope=self.perm_scope_var.get(),
            workspace_dir=self.current_project_dir,
            approval_callback=self._gui_approval_callback,
        )
        self.perm_mode_var.trace_add("write", lambda *_: self.computer_mgr.perms.set_mode(self.perm_mode_var.get()))
        self.perm_scope_var.trace_add("write", lambda *_: self.computer_mgr.perms.set_scope(self.perm_scope_var.get()))

        # Creative Studio variables
        self.sd_model_var = tk.StringVar(value=(list_sd_models()[0] if list_sd_models() else ""))
        self.draw_res_var = tk.StringVar(value="512x512")
        self.draw_steps_var = tk.IntVar(value=20)
        self.draw_cfg_var = tk.DoubleVar(value=7.0)
        self.draw_strength_var = tk.DoubleVar(value=0.65)
        self.draw_neg_var = tk.StringVar(value="blurry, low quality, distorted")
        self.auto_upscale_var = tk.BooleanVar(value=True)
        self.blender_model_var = tk.StringVar(value="")
        self.voice_preset_var = tk.StringVar(value="Storyteller (Dynamic)")
        self.story_narrator_var = tk.StringVar(value="Auto (Female Narrator)")
        self.voice_speed_var = tk.DoubleVar(value=1.0)
        self.music_style_var = tk.StringVar(value="Lo-Fi Chill")
        self.music_dur_var = tk.IntVar(value=16)
        self.music_bpm_var = tk.IntVar(value=84)
        self.music_lyrics_var = tk.StringVar(value="")
        self.image_op_var = tk.StringVar(value="4K Upscale (Real-ESRGAN)")

        self._nav_buttons: dict[str, tk.Button] = {}
        self._configure_ttk()
        self._build_layout()
        self._apply_theme(self.settings.get("theme", "dark"))
        apply_dark_titlebar(self.root)
        self._enable_win32_drag_drop()
        self._bind_shortcuts()
        self._select_mode("chat")
        self._insert_welcome()
        self.refresh_status()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _initial_model_choice(self) -> str:
        if self.settings.get("model_routing_mode") == "auto":
            return "[Auto-Route by Task]"
        pref = (self.settings.get("default_model") or "").strip()
        if pref:
            return pref
        llms = list_models("llm")
        return os.path.basename(llms[0]["install_path"]) if llms else "[Auto-Route by Task]"

    def _model_combo_values(self) -> list[str]:
        llms = list_models("llm")
        names = [os.path.basename(m["install_path"]) for m in llms]
        return ["[Auto-Route by Task]", *names]

    def _configure_ttk(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(
            "Dark.TCombobox",
            fieldbackground=BG_CANVAS,
            background=BG_ACTIVE,
            foreground=FG_PRIMARY,
            arrowcolor=FG_MUTED,
            bordercolor=BORDER_SUBTLE,
        )
        style.map(
            "Dark.TCombobox",
            fieldbackground=[("readonly", BG_CANVAS)],
            foreground=[("readonly", FG_PRIMARY)],
            selectbackground=[("readonly", ACCENT)],
            selectforeground=[("readonly", FG_PRIMARY)],
        )
        self.root.option_add("*TCombobox*Listbox.background", BG_CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", FG_PRIMARY)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)

    def _make_flat_btn(
        self, parent, text, command, bg=BG_CARD, fg=FG_PRIMARY, hover_bg=BG_HOVER,
        font=("Segoe UI", 9), padx=10, pady=6, anchor=tk.W,
    ) -> tk.Button:
        btn = tk.Button(
            parent, text=text, command=command, bg=bg, fg=fg,
            activebackground=hover_bg, activeforeground=FG_PRIMARY,
            bd=0, relief=tk.FLAT, font=font, padx=padx, pady=pady, anchor=anchor, cursor="hand2", highlightthickness=0,
        )
        btn._base_bg = bg
        btn._hover_bg = hover_bg
        btn.bind("<Enter>", lambda _e: btn.config(bg=btn._hover_bg) if btn["state"] != tk.DISABLED else None)
        btn.bind("<Leave>", lambda _e: btn.config(bg=btn._base_bg))
        return btn

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-n>", lambda _e: (self.on_new_chat(temporary=False), "break")[1])
        self.root.bind("<Control-N>", lambda _e: (self.on_new_chat(temporary=True), "break")[1])
        self.root.bind("<Control-k>", lambda _e: (self.conv_sidebar.search_entry.focus_set(), "break")[1])
        self.root.bind("<Escape>", lambda _e: self.stop_active_task() if (self.worker_thread and self.worker_thread.is_alive()) else None)

    def _enable_win32_drag_drop(self) -> None:
        try:
            self.root.update_idletasks()
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            top_hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            if not top_hwnd:
                return
            LRESULT, WPARAM, LPARAM, UINT = ctypes.c_ssize_t, ctypes.c_size_t, ctypes.c_ssize_t, wintypes.UINT
            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, UINT, wintypes.LPWSTR, UINT]
            shell32.DragQueryFileW.restype = UINT
            shell32.DragFinish.argtypes = [ctypes.c_void_p]
            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, UINT, WPARAM, LPARAM]
            user32.CallWindowProcW.restype = LRESULT
            set_wndproc = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            set_wndproc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_wndproc.restype = ctypes.c_void_p
            try:
                user32.ChangeWindowMessageFilterEx(top_hwnd, WM_DROPFILES, 1, None)
            except Exception:
                pass
            shell32.DragAcceptFiles(top_hwnd, True)
            WNDPROC_TYPE = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, UINT, WPARAM, LPARAM)

            def _wndproc(hwnd, msg, wparam, lparam):
                if msg == WM_DROPFILES:
                    hdrop = ctypes.c_void_p(wparam)
                    count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                    paths = []
                    for idx in range(count):
                        needed = shell32.DragQueryFileW(hdrop, idx, None, 0)
                        if needed > 0:
                            buf = ctypes.create_unicode_buffer(needed + 1)
                            shell32.DragQueryFileW(hdrop, idx, buf, needed + 1)
                            paths.append(buf.value)
                    shell32.DragFinish(hdrop)
                    if paths:
                        self.root.after(0, lambda p=paths: self.handle_dropped_paths(p))
                    return 0
                if msg == WM_DESTROY and self._orig_wndproc:
                    orig = self._orig_wndproc
                    self._orig_wndproc = None
                    try:
                        set_wndproc(hwnd, GWLP_WNDPROC, orig)
                    except Exception:
                        pass
                    return user32.CallWindowProcW(orig, hwnd, msg, wparam, lparam)
                if self._orig_wndproc:
                    return user32.CallWindowProcW(self._orig_wndproc, hwnd, msg, wparam, lparam)
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            self._wndproc_ref = WNDPROC_TYPE(_wndproc)
            fn_ptr = ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value
            self._orig_wndproc = set_wndproc(top_hwnd, GWLP_WNDPROC, fn_ptr)
            self._hooked_hwnd = top_hwnd
        except Exception as exc:
            self._append_chat(f"[Drag-and-drop hook notice: {exc}]\n", "ai_log")

    def _build_layout(self) -> None:
        self.sidebar = tk.Frame(self.root, bg=BG_SIDEBAR, width=272)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)

        self.sidebar_div = tk.Frame(self.root, bg=BORDER_SUBTLE, width=1)
        self.sidebar_div.pack(side=tk.LEFT, fill=tk.Y)

        # Sticky Top: Brand Header + New Chat / Temp Chat
        brand = tk.Frame(self.sidebar, bg=BG_SIDEBAR, padx=14, pady=10)
        brand.pack(fill=tk.X)
        tk.Label(brand, text="✦  AI Toolkit", bg=BG_SIDEBAR, fg=FG_PRIMARY, font=("Segoe UI", 13, "bold")).pack(anchor=tk.W)
        self.sidebar_blender_lbl = tk.Label(brand, text="● Checking Blender...", bg=BG_SIDEBAR, fg=FG_MUTED, font=("Segoe UI", 8))
        self.sidebar_blender_lbl.pack(anchor=tk.W, pady=(3, 0))
        self.sidebar_model_lbl = tk.Label(brand, text=active_coder_short(), bg=BG_SIDEBAR, fg=FG_MUTED, font=("Segoe UI", 8))
        self.sidebar_model_lbl.pack(anchor=tk.W, pady=(1, 0))

        new_wrap = tk.Frame(self.sidebar, bg=BG_SIDEBAR, padx=10, pady=4)
        new_wrap.pack(fill=tk.X)
        self._make_flat_btn(
            new_wrap, text="+ New Chat", command=lambda: self.on_new_chat(temporary=False),
            bg=BG_CARD, fg=FG_PRIMARY, hover_bg=BG_ACTIVE, font=("Segoe UI", 9, "bold"), padx=10, pady=6, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))
        self._make_flat_btn(
            new_wrap, text="🕶 Temp", command=lambda: self.on_new_chat(temporary=True),
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_ACTIVE, font=("Segoe UI", 9), padx=8, pady=6, anchor=tk.CENTER,
        ).pack(side=tk.RIGHT)

        # Bottom pinned workspaces + tools
        bottom_side = tk.Frame(self.sidebar, bg=BG_SIDEBAR, padx=10, pady=8)
        bottom_side.pack(side=tk.BOTTOM, fill=tk.X)
        tk.Frame(bottom_side, bg=BORDER_SUBTLE, height=1).pack(fill=tk.X, pady=(0, 5))
        tk.Label(bottom_side, text="WORKSPACES", bg=BG_SIDEBAR, fg=FG_MUTED, font=("Segoe UI", 8, "bold"), padx=4, pady=1).pack(anchor=tk.W)

        icons = {"chat": "✦", "coding": "⌨", "blender": "◆", "draw": "◈", "voice": "♪", "music": "♫", "image3d": "▣"}
        for mode_id, title, _ph in MODES:
            btn = self._make_flat_btn(
                bottom_side, text=f" {icons[mode_id]}  {title}",
                command=lambda m=mode_id: self._select_mode(m),
                bg=BG_SIDEBAR, fg=FG_MUTED, hover_bg=BG_HOVER, font=("Segoe UI", 9), padx=8, pady=3,
            )
            btn.pack(fill=tk.X, pady=1)
            self._nav_buttons[mode_id] = btn

        tk.Frame(bottom_side, bg=BORDER_SUBTLE, height=1).pack(fill=tk.X, pady=5)

        row_u1 = tk.Frame(bottom_side, bg=BG_SIDEBAR)
        row_u1.pack(fill=tk.X, pady=(0, 3))
        self._make_flat_btn(
            row_u1, text="📦 Models", command=self._open_model_library,
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=5, pady=4, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self._make_flat_btn(
            row_u1, text="⚡ Hardware", command=self._open_hardware_mgr,
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=5, pady=4, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        row_u2 = tk.Frame(bottom_side, bg=BG_SIDEBAR)
        row_u2.pack(fill=tk.X)
        self._make_flat_btn(
            row_u2, text="🧠 Memory", command=lambda: MemoryDialog(self.root, self.current_project_dir),
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=5, pady=4, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        self._make_flat_btn(
            row_u2, text="⚙ Settings", command=lambda: self._open_settings("general"),
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=5, pady=4, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)
        self._make_flat_btn(
            row_u2, text="🔍 Diag", command=lambda: self._open_settings("diagnostics"),
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=5, pady=4, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        self.heretic_btn = self._make_flat_btn(
            bottom_side, text="✓  Gemma 4 E4B Heretic Ready", command=self.on_download_heretic,
            bg=BG_SIDEBAR, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=8, pady=3,
        )
        self.heretic_btn.pack(fill=tk.X, pady=(4, 0))

        # Middle Scrollable Conversations Sidebar
        self.conv_sidebar = ConversationSidebar(
            self.sidebar,
            on_open_conv=self.on_open_conv,
            on_new_chat=lambda project_id=None: self.on_new_chat(project_id=project_id, temporary=False),
            on_select_project_dir=self.select_project,
            on_pick_project_dialog=self.on_select_project,
            theme_name=self.settings.get("theme", "dark"),
        )
        self.conv_sidebar.pack(fill=tk.BOTH, expand=True, pady=(2, 2))

        # Right Main Stage
        self.main_stage = tk.Frame(self.root, bg=BG_CANVAS)
        self.main_stage.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.top_bar = tk.Frame(self.main_stage, bg=BG_CANVAS, padx=16, pady=8)
        self.top_bar.pack(fill=tk.X)

        self._make_flat_btn(
            self.top_bar, text="☰", command=self._toggle_sidebar,
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_ACTIVE, font=("Segoe UI", 10, "bold"), padx=8, pady=2, anchor=tk.CENTER,
        ).pack(side=tk.LEFT, padx=(0, 8))

        self.header_title_lbl = tk.Label(self.top_bar, text="AI Chat & Agent", bg=BG_CANVAS, fg=FG_PRIMARY, font=("Segoe UI", 11, "bold"))
        self.header_title_lbl.pack(side=tk.LEFT)

        # Quick Top-Bar Model Selector + CPU toggle + Unload
        self.model_combo = ttk.Combobox(
            self.top_bar, textvariable=self.model_select_var, values=self._model_combo_values(),
            width=30, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8),
            postcommand=self._refresh_model_dropdown,
        )
        self.model_combo.pack(side=tk.LEFT, padx=(10, 4))
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_combo_changed)

        self.cpu_chk = tk.Checkbutton(
            self.top_bar, text="CPU", variable=self.cpu_only_var,
            bg=BG_CANVAS, fg=FG_MUTED, selectcolor=BG_CARD, activebackground=BG_CANVAS,
            font=("Segoe UI", 8), bd=0, highlightthickness=0, cursor="hand2",
        )
        self.cpu_chk.pack(side=tk.LEFT, padx=(2, 4))

        self.unload_btn = self._make_flat_btn(
            self.top_bar, text="⏹ Unload", command=self._unload_active_llm,
            bg=BG_CARD, fg=FG_MUTED, hover_bg=BG_ACTIVE, font=("Segoe UI", 8), padx=6, pady=2, anchor=tk.CENTER,
        )
        self.unload_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.temp_badge = tk.Label(
            self.top_bar, text="🕶 TEMP CHAT", bg="#3b1f4c", fg="#e9d5ff", font=("Segoe UI", 8, "bold"), padx=6, pady=2
        )

        self.copy_chat_btn = self._make_flat_btn(
            self.top_bar, text="⧉ Copy", command=self.on_copy_chat,
            bg=BG_CARD, fg=FG_BODY, hover_bg=BG_ACTIVE, font=("Segoe UI", 8, "bold"), padx=8, pady=3, anchor=tk.CENTER,
        )
        self.copy_chat_btn.pack(side=tk.RIGHT, padx=(6, 0))

        self.expiry_warn_btn = self._make_flat_btn(
            self.top_bar, text="", command=lambda: self._open_settings("retention"),
            bg="#3b2f16", fg="#fbbf24", hover_bg="#4c3d1d", font=("Segoe UI", 8, "bold"), padx=8, pady=3, anchor=tk.CENTER,
        )

        self.run_state_lbl = tk.Label(self.top_bar, text="Ready", bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 8))
        self.run_state_lbl.pack(side=tk.RIGHT, padx=(4, 4))

        # Secondary status bar (Project folder + Context usage + Speed)
        self.sub_bar = tk.Frame(self.main_stage, bg=BG_CANVAS, padx=18, pady=2)
        self.sub_bar.pack(fill=tk.X)
        self.header_proj_lbl = tk.Label(
            self.sub_bar, text=f"📁 {self.current_project_dir}  ·  {self._last_ctx_str}",
            bg=BG_CANVAS, fg=FG_MUTED, font=("Segoe UI", 8),
        )
        self.header_proj_lbl.pack(side=tk.LEFT)

        tk.Frame(self.main_stage, bg=BORDER_SUBTLE, height=1).pack(fill=tk.X, pady=(4, 0))

        # Compact Live HF Model Download Banner (packed dynamically only during active/completed downloads)
        self.dl_banner = tk.Frame(
            self.main_stage, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=12, pady=5
        )
        self.dl_banner_lbl = tk.Label(
            self.dl_banner, text="", bg=BG_CARD, fg=FG_PRIMARY, font=("Segoe UI", 8, "bold"), anchor="w"
        )
        self.dl_banner_lbl.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.dl_banner_bar = ttk.Progressbar(
            self.dl_banner, orient=tk.HORIZONTAL, mode="determinate", maximum=100.0, length=180
        )
        self.dl_banner_bar.pack(side=tk.LEFT, padx=(8, 8))
        self.dl_banner_action_btn = self._make_flat_btn(
            self.dl_banner, text="✕", command=self._on_banner_action,
            bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8, "bold"), padx=8, pady=2, anchor=tk.CENTER,
        )
        self.dl_banner_action_btn.pack(side=tk.RIGHT)

        # Chat / Output Feed
        chat_wrap = tk.Frame(self.main_stage, bg=BG_CANVAS)
        chat_wrap.pack(fill=tk.BOTH, expand=True, padx=16, pady=(6, 4))
        self.chat_wrap = chat_wrap

        self.chat_scroll = tk.Scrollbar(chat_wrap, orient=tk.VERTICAL, bg=BG_CANVAS, troughcolor=BG_CANVAS, bd=0, width=10)
        self.chat_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.chat_text = tk.Text(
            chat_wrap, bg=BG_CANVAS, fg=FG_BODY, insertbackground=FG_PRIMARY,
            selectbackground="#313552", selectforeground=FG_PRIMARY, bd=0, highlightthickness=0,
            wrap=tk.WORD, font=("Segoe UI", 12), padx=24, pady=12,
            yscrollcommand=self._on_chat_yscroll, state=tk.DISABLED,
        )
        self.chat_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.chat_scroll.config(command=self.chat_text.yview)
        self.chat_text.bind("<Configure>", lambda _e: apply_reading_margins(self.chat_text))

        self.jump_bottom_btn = tk.Button(
            chat_wrap, text="↓ Jump to Bottom", command=self._scroll_to_bottom,
            bg=BG_CARD, fg=FG_PRIMARY, activebackground=BG_ACTIVE, bd=1, relief=tk.SOLID,
            font=("Segoe UI", 8, "bold"), padx=10, pady=4, cursor="hand2",
        )

        setup_chat_tags(self.chat_text, self.settings.get("theme", "dark"))
        self.chat_text.tag_configure("user_meta_row", justify=tk.LEFT, lmargin1=14, spacing1=2, spacing3=6)
        self.chat_text.tag_configure("ai_meta_row", lmargin1=14, spacing1=2, spacing3=8)
        self.chat_text.tag_configure("refused", foreground="#fca5a5", background="#2a161b", font=("Segoe UI", 10), lmargin1=14, lmargin2=14, rmargin=120, spacing1=4, spacing3=6)
        enable_readonly_text_copy(
            self.chat_text,
            root=self.root,
            on_copied=self._on_chat_selection_copied,
            copy_all_fn=self.on_copy_chat,
            theme_name=self.settings.get("theme", "dark"),
        )
        self.chat_text.tag_raise("sel")
        self.md_renderer = MarkdownRenderer(self.chat_text, self._copy_to_clipboard, theme_name=self.settings.get("theme", "dark"))

        # Floating Composer Card
        composer_outer = tk.Frame(self.main_stage, bg=BG_CANVAS)
        composer_outer.pack(fill=tk.X, padx=22, pady=(0, 14))

        self.composer_card = tk.Frame(
            composer_outer, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1, padx=14, pady=10
        )
        self.composer_card.pack(fill=tk.X)

        self.mode_bar = tk.Frame(self.composer_card, bg=BG_CARD)
        self.mode_bar.pack(fill=tk.X, pady=(0, 6))

        self.attach_bar = tk.Frame(self.composer_card, bg=BG_CARD)
        self.attach_lbl = tk.Label(self.attach_bar, text="", bg=BG_ACTIVE, fg=FG_PRIMARY, font=("Segoe UI", 8), padx=8, pady=3)
        self.attach_lbl.pack(side=tk.LEFT)
        self._make_flat_btn(
            self.attach_bar, "✕", self.clear_attachment, bg=BG_ACTIVE, fg=FG_MUTED, hover_bg=BORDER_SUBTLE, font=("Segoe UI", 8, "bold"), padx=6, pady=2
        ).pack(side=tk.LEFT, padx=(1, 0))

        self.prompt_input = tk.Text(
            self.composer_card, height=4, bg=BG_CARD, fg=FG_PRIMARY, insertbackground=FG_PRIMARY,
            selectbackground="#313552", selectforeground=FG_PRIMARY, bd=0, highlightthickness=0,
            wrap=tk.WORD, font=("Segoe UI", 10), undo=True,
        )
        self.prompt_input.pack(fill=tk.X, pady=(2, 8))
        self.prompt_input.bind("<Return>", self._on_return)
        self.prompt_input.bind("<Shift-Return>", self._on_shift_return)
        self.prompt_input.bind("<Control-v>", self._on_paste)
        self.prompt_input.bind("<Control-V>", self._on_paste)

        toolbar = tk.Frame(self.composer_card, bg=BG_CARD)
        toolbar.pack(fill=tk.X)

        self.attach_btn = self._make_flat_btn(
            toolbar, text="+ Attach", command=self.on_attach,
            bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BORDER_SUBTLE, font=("Segoe UI", 9), padx=10, pady=5, anchor=tk.CENTER,
        )
        self.attach_btn.pack(side=tk.LEFT)

        tk.Label(
            toolbar,
            text="Drop files/folders anywhere · Ctrl+N New · Ctrl+Shift+N Temp · Enter Send",
            bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8),
        ).pack(side=tk.LEFT, padx=(10, 0))

        self.send_btn = self._make_flat_btn(
            toolbar, text="Send  ↑", command=self.on_send_or_stop,
            bg=ACCENT, fg=FG_PRIMARY, hover_bg=ACCENT_HOVER, font=("Segoe UI", 9, "bold"), padx=16, pady=6, anchor=tk.CENTER,
        )
        self.send_btn.pack(side=tk.RIGHT)

    def _on_model_combo_changed(self, _e=None) -> None:
        choice = self.model_select_var.get()
        if choice == "[Auto-Route by Task]":
            self.settings["model_routing_mode"] = "auto"
        else:
            self.settings["model_routing_mode"] = "manual"
            self.settings["default_model"] = choice
        self.refresh_status()

    def _unload_active_llm(self) -> None:
        if get_engine().unload():
            self._append_chat("[Unloaded active LLM from VRAM/RAM]\n", "ai_log")
        self.refresh_status()

    def _refresh_model_dropdown(self) -> None:
        sync_installed_models()
        self.model_combo.configure(values=self._model_combo_values())

    def _on_models_changed(self, new_filename: str = "") -> None:
        sync_installed_models()
        self.model_combo.configure(values=self._model_combo_values())
        # Keep the user's currently active model unchanged; only add new model to selector.
        if new_filename:
            self._append_chat(
                f"✦ New model ready in selector: {new_filename} (select it from the top model dropdown whenever you want to chat with it)\n",
                "success",
            )
        if self.current_mode == "blender":
            self._render_mode_bar()
        self.refresh_status()

    def _on_banner_action(self) -> None:
        if self._dl_banner_can_pause and self._active_dl_cancel is not None:
            self._active_dl_cancel.set()
            self.dl_banner_action_btn.config(text="Pausing...")
        else:
            if self.dl_banner.winfo_ismapped():
                self.dl_banner.pack_forget()

    def _on_model_download_progress(self, info: dict) -> None:
        if not self.dl_banner.winfo_exists():
            return
        if self._dl_banner_dismiss_after:
            try:
                self.root.after_cancel(self._dl_banner_dismiss_after)
            except Exception:
                pass
            self._dl_banner_dismiss_after = None

        if not self.dl_banner.winfo_ismapped():
            self.dl_banner.pack(fill=tk.X, padx=16, pady=(4, 2), before=self.chat_wrap)

        st = str(info.get("status") or "downloading")
        fname = str(info.get("filename") or "model")
        pct = info.get("pct")
        done_b = int(info.get("done_bytes") or 0)
        tot_b = int(info.get("total_bytes") or 0)
        rem_b = int(info.get("remaining_bytes") if info.get("remaining_bytes") is not None else -1)
        spd = float(info.get("speed_mbs") or 0.0)
        worker_busy = bool(self.worker_thread and self.worker_thread.is_alive())

        def _set_indet(on: bool) -> None:
            if on and not self._dl_banner_indeterminate:
                self.dl_banner_bar.configure(mode="indeterminate")
                self.dl_banner_bar.start(12)
                self._dl_banner_indeterminate = True
            elif not on and self._dl_banner_indeterminate:
                self.dl_banner_bar.stop()
                self.dl_banner_bar.configure(mode="determinate")
                self._dl_banner_indeterminate = False

        if st in ("checking", "probing"):
            _set_indet(True)
            self._dl_banner_can_pause = True
            self.dl_banner_action_btn.config(text="⏸ Pause", fg=FG_BODY)
            self.dl_banner_lbl.config(text=f"Checking Hugging Face files: {fname}...", fg=ACCENT_HOVER)
            if not worker_busy:
                self.run_state_lbl.config(text="Checking HF files...", fg=ACCENT_HOVER)
        elif st == "downloading":
            self._dl_banner_can_pause = True
            self.dl_banner_action_btn.config(text="⏸ Pause", fg=FG_BODY)
            if pct is None or tot_b <= 0:
                _set_indet(True)
                self.dl_banner_lbl.config(
                    text=f"Downloading {fname}: {done_b / 1048576.0:.1f} MB (size unknown) · {spd:.1f} MB/s",
                    fg=FG_PRIMARY,
                )
                if not worker_busy:
                    self.run_state_lbl.config(text=f"HF DL: {done_b / 1048576.0:.0f} MB", fg=ACCENT_HOVER)
            else:
                _set_indet(False)
                self.dl_banner_bar.configure(value=float(pct))
                done_gb = done_b / (1024 ** 3)
                tot_gb = tot_b / (1024 ** 3)
                rem_gb = max(0, rem_b) / (1024 ** 3) if rem_b >= 0 else max(0.0, tot_gb - done_gb)
                self.dl_banner_lbl.config(
                    text=(
                        f"Downloading {fname}: {pct:.1f}%  ·  {done_gb:.2f} / {tot_gb:.2f} GB "
                        f"({rem_gb:.2f} GB left)  ·  {spd:.1f} MB/s"
                    ),
                    fg=FG_PRIMARY,
                )
                if not worker_busy:
                    self.run_state_lbl.config(text=f"HF DL: {pct:.1f}%", fg=ACCENT_HOVER)
        elif st in ("validating", "verifying"):
            _set_indet(True)
            self._dl_banner_can_pause = False
            self.dl_banner_action_btn.config(text="✕", fg=FG_MUTED)
            self.dl_banner_lbl.config(text=f"Downloaded 100% — Validating loadability of {fname}...", fg=FG_PRIMARY)
            if not worker_busy:
                self.run_state_lbl.config(text="Validating model...", fg=ACCENT_HOVER)
        elif st == "paused":
            _set_indet(False)
            if pct is not None:
                self.dl_banner_bar.configure(value=float(pct))
            self._dl_banner_can_pause = False
            self.dl_banner_action_btn.config(text="✕", fg=FG_MUTED)
            self.dl_banner_lbl.config(text=f"⏸ Download paused: {fname} (resume in Models)", fg="#fbbf24")
            if not worker_busy:
                self.run_state_lbl.config(text="Ready", fg=FG_MUTED)
        elif st in ("ready", "complete"):
            _set_indet(False)
            self.dl_banner_bar.configure(value=100.0)
            self._dl_banner_can_pause = False
            self.dl_banner_action_btn.config(text="✕", fg=FG_BODY)
            self.dl_banner_lbl.config(text=f"✓ Ready to use in model selector: {fname}", fg=SUCCESS)
            if not worker_busy:
                self.run_state_lbl.config(text="Ready", fg=FG_MUTED)
            self._dl_banner_dismiss_after = self.root.after(
                9000, lambda: self.dl_banner.pack_forget() if (self.dl_banner.winfo_exists() and not self._dl_banner_can_pause) else None
            )
        elif st in ("failed", "error"):
            _set_indet(False)
            self._dl_banner_can_pause = False
            self.dl_banner_action_btn.config(text="✕", fg=FG_BODY)
            self.dl_banner_lbl.config(text=f"✕ Download/Validation failed: {fname}", fg="#fca5a5")
            if not worker_busy:
                self.run_state_lbl.config(text="Ready", fg=FG_MUTED)

    def _open_model_library(self) -> None:
        dlg = ModelLibraryDialog(
            self.root,
            on_models_changed=self._on_models_changed,
            on_download_progress=self._on_model_download_progress,
        )
        self._active_dl_cancel = dlg._dl_cancel_event

    def _open_hardware_mgr(self) -> None:
        HardwareResourceDialog(
            self.root,
            on_settings_changed=lambda cfg: (
                setattr(self, "settings", cfg),
                self.cpu_only_var.set(int(cfg.get("gpu_layers", 99)) == 0),
                self.chat_temp_var.set(float(cfg.get("temperature", 0.7))),
                self.refresh_status(),
            ),
        )

    def _open_settings(self, initial_tab: str = "general") -> None:
        SettingsAndDiagnosticsDialog(
            self.root,
            on_settings_changed=lambda cfg: (
                setattr(self, "settings", cfg),
                self._apply_theme(cfg.get("theme", "dark")),
                self.cpu_only_var.set(int(cfg.get("gpu_layers", 99)) == 0),
                self.chat_temp_var.set(float(cfg.get("temperature", 0.7))),
                self.refresh_status(),
            ),
            on_sidebar_refresh=lambda: self.conv_sidebar.refresh() if hasattr(self, "conv_sidebar") else None,
            initial_tab=initial_tab,
        )

    def _apply_theme(self, theme_name: str = "dark") -> None:
        pal = get_palette(theme_name)
        self.root.configure(bg=pal["BG_APP"])
        self.main_stage.configure(bg=pal["BG_APP"])
        self.top_bar.configure(bg=pal["BG_APP"])
        self.sub_bar.configure(bg=pal["BG_APP"])
        self.header_title_lbl.configure(bg=pal["BG_APP"], fg=pal["FG_PRIMARY"])
        self.header_proj_lbl.configure(bg=pal["BG_APP"], fg=pal["FG_MUTED"])
        self.run_state_lbl.configure(bg=pal["BG_APP"], fg=pal["FG_MUTED"])
        self.cpu_chk.configure(bg=pal["BG_APP"], fg=pal["FG_MUTED"], selectcolor=pal["BG_CARD"], activebackground=pal["BG_APP"])
        self.chat_text.configure(bg=pal["BG_APP"], fg=pal["FG_BODY"], insertbackground=pal["FG_PRIMARY"])
        self.chat_scroll.configure(bg=pal["BG_APP"], troughcolor=pal["BG_APP"])
        setup_chat_tags(self.chat_text, theme_name)
        self.chat_text.tag_configure("refused", foreground="#fca5a5", background="#2a161b", font=("Segoe UI", 10), lmargin1=14, lmargin2=14, rmargin=120, spacing1=4, spacing3=6)
        self.chat_text.tag_raise("sel")
        if hasattr(self, "md_renderer"):
            self.md_renderer.theme_name = theme_name
        if hasattr(self, "conv_sidebar"):
            self.conv_sidebar.apply_theme(theme_name)

    def _toggle_sidebar(self) -> None:
        if self.sidebar_visible:
            self.sidebar_div.pack_forget()
            self.sidebar.pack_forget()
            self.sidebar_visible = False
        else:
            self.sidebar.pack(side=tk.LEFT, fill=tk.Y, before=self.main_stage)
            self.sidebar_div.pack(side=tk.LEFT, fill=tk.Y, before=self.main_stage)
            self.sidebar_visible = True

    def _on_chat_yscroll(self, first: str, last: str) -> None:
        self.chat_scroll.set(first, last)
        try:
            at_bottom = float(last) >= 0.96
        except Exception:
            at_bottom = True
        if at_bottom:
            self.jump_bottom_btn.place_forget()
        else:
            self.jump_bottom_btn.place(relx=0.5, rely=1.0, anchor="s", y=-8)

    def _is_near_bottom(self) -> bool:
        try:
            return self.chat_text.yview()[1] >= 0.95
        except Exception:
            return True

    def _scroll_to_bottom(self) -> None:
        self.chat_text.see(tk.END)
        self.jump_bottom_btn.place_forget()

    def select_project(self, folder_path: str) -> None:
        folder_path = os.path.abspath(folder_path)
        if not os.path.isdir(folder_path):
            messagebox.showwarning("Invalid Project", f"Folder not found:\n{folder_path}")
            return
        self.current_project_dir = folder_path
        os.environ["AI_OUTPUT_DIR"] = folder_path
        proj = upsert_project(os.path.basename(folder_path) or folder_path, workspace_dir=folder_path)
        if hasattr(self, "conv_sidebar"):
            self.conv_sidebar.active_project_id = proj["id"]
        recent = [p for p in self.projects_state.get("recent", []) if os.path.normcase(os.path.abspath(p)) != os.path.normcase(folder_path)]
        recent.insert(0, folder_path)
        self.projects_state = {"active": folder_path, "recent": recent[:6]}
        save_projects_state(self.projects_state)
        self.conv_sidebar.refresh()
        self.refresh_status()
        self._append_chat(f"✦ Project switched: {self.current_project_dir}\n", "success")

    def on_select_project(self) -> None:
        folder = filedialog.askdirectory(title="Select Project Output Folder", initialdir=self.current_project_dir)
        if folder:
            self.select_project(folder)

    def _render_mode_bar(self) -> None:
        for child in self.mode_bar.winfo_children():
            child.destroy()

        if self.current_mode in ("chat", "coding"):
            tk.Label(self.mode_bar, text="Mode:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            ttk.Combobox(
                self.mode_bar, textvariable=self.agent_mode_var, values=["Chat", "Agent", "Research Agent"],
                width=14, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8),
            ).pack(side=tk.LEFT, padx=(4, 10))
            tk.Label(self.mode_bar, text="Temp:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Spinbox(
                self.mode_bar, from_=0.0, to=1.5, increment=0.1, format="%.2f", textvariable=self.chat_temp_var, width=5,
                bg=BG_CANVAS, fg=FG_PRIMARY, bd=0, highlightbackground=BORDER_SUBTLE, highlightthickness=1, font=("Segoe UI", 8),
            ).pack(side=tk.LEFT, padx=(4, 10))
            tk.Label(self.mode_bar, text="🌐 Web:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            ttk.Combobox(
                self.mode_bar, textvariable=self.web_mode_var, values=["Auto", "Off", "Always"],
                width=7, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8),
            ).pack(side=tk.LEFT, padx=(4, 6))
            self._make_flat_btn(
                self.mode_bar, text="🌐+ Search Now", command=self._trigger_web_override,
                bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=6, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.LEFT, padx=(0, 8))
            tk.Label(self.mode_bar, text="🔐 Access:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            ttk.Combobox(
                self.mode_bar, textvariable=self.perm_mode_var, values=["REVIEW", "DEFAULT", "AUTO", "TURBO"],
                width=9, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8),
            ).pack(side=tk.LEFT, padx=(4, 6))
            self._make_flat_btn(
                self.mode_bar, text="🛡 Audit",
                command=lambda: AuditHistoryDialog(self.root, self.settings.get("theme", "dark")),
                bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=7, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.RIGHT)

        elif self.current_mode == "blender":
            tk.Label(self.mode_bar, text="Model:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            bl_vals = ["Auto (Coding Role)"] + [os.path.basename(m["install_path"]) for m in list_models("llm")]
            if not self.blender_model_var.get():
                self.blender_model_var.set(bl_vals[0])
            ttk.Combobox(self.mode_bar, textvariable=self.blender_model_var, values=bl_vals, width=28, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(4, 10))
            self._make_flat_btn(
                self.mode_bar, text="👁 Inspect Live Scene", command=self._inspect_blender_scene,
                bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=8, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.LEFT)
            tk.Label(self.mode_bar, text="Live localhost:9876", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.RIGHT)

        elif self.current_mode == "draw":
            sd_list = list_sd_models()
            ttk.Combobox(self.mode_bar, textvariable=self.sd_model_var, values=sd_list or ["(None)"], width=22, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Combobox(self.mode_bar, textvariable=self.draw_res_var, values=["512x512", "768x768", "512x768", "768x512"], width=8, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(0, 6))
            tk.Label(self.mode_bar, text="Steps:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Spinbox(self.mode_bar, from_=8, to=50, textvariable=self.draw_steps_var, width=3, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(2, 6))
            tk.Label(self.mode_bar, text="CFG:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Spinbox(self.mode_bar, from_=1.0, to=15.0, increment=0.5, textvariable=self.draw_cfg_var, width=4, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(2, 6))
            tk.Label(self.mode_bar, text="Img2Img Str:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Spinbox(self.mode_bar, from_=0.1, to=0.95, increment=0.05, textvariable=self.draw_strength_var, width=4, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(2, 6))
            tk.Checkbutton(
                self.mode_bar, text="4x Upscale", variable=self.auto_upscale_var,
                bg=BG_CARD, fg=FG_BODY, selectcolor=BG_CANVAS, bd=0, font=("Segoe UI", 8),
            ).pack(side=tk.RIGHT)

        elif self.current_mode == "voice":
            tk.Label(self.mode_bar, text="Voice:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            voice_cb = ttk.Combobox(self.mode_bar, textvariable=self.voice_preset_var, values=load_voice_presets(), width=18, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8))
            voice_cb.pack(side=tk.LEFT, padx=(4, 6))
            narr_cb = ttk.Combobox(
                self.mode_bar, textvariable=self.story_narrator_var, values=STORY_NARRATORS,
                width=20, state="readonly" if self.voice_preset_var.get().startswith("Storyteller") else "disabled",
                style="Dark.TCombobox", font=("Segoe UI", 8),
            )
            narr_cb.pack(side=tk.LEFT, padx=(0, 6))
            voice_cb.bind("<<ComboboxSelected>>", lambda _e: narr_cb.config(state="readonly" if self.voice_preset_var.get().startswith("Storyteller") else "disabled") if narr_cb.winfo_exists() else None)
            tk.Spinbox(self.mode_bar, from_=0.70, to=1.50, increment=0.05, format="%.2f", textvariable=self.voice_speed_var, width=4, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(0, 6))
            self._make_flat_btn(
                self.mode_bar, text="✍ AI Story + Narrate", command=self._generate_story_and_narrate,
                bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=7, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.LEFT, padx=(0, 4))
            self._make_flat_btn(
                self.mode_bar, text="🎧 Audio STT", command=self._transcribe_audio_ui,
                bg=BG_ACTIVE, fg=FG_BODY, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=7, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.RIGHT)

        elif self.current_mode == "music":
            tk.Label(self.mode_bar, text="Style:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            ttk.Combobox(
                self.mode_bar, textvariable=self.music_style_var,
                values=["Lo-Fi Chill", "Cinematic Ambient", "Upbeat Synth Pop", "Dark Suspense", "Acoustic Folk / Warm"],
                width=18, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8),
            ).pack(side=tk.LEFT, padx=(4, 8))
            tk.Label(self.mode_bar, text="Sec:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Spinbox(self.mode_bar, from_=6, to=60, increment=2, textvariable=self.music_dur_var, width=4, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(2, 8))
            tk.Label(self.mode_bar, text="BPM:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Spinbox(self.mode_bar, from_=60, to=160, increment=2, textvariable=self.music_bpm_var, width=4, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(2, 8))
            tk.Label(self.mode_bar, text="Lyrics (opt):", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            tk.Entry(self.mode_bar, textvariable=self.music_lyrics_var, width=22, bg=BG_CANVAS, fg=FG_PRIMARY, bd=0).pack(side=tk.LEFT, padx=(4, 0), ipady=2)

        elif self.current_mode == "image3d":
            tk.Label(self.mode_bar, text="Tool:", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.LEFT)
            ttk.Combobox(
                self.mode_bar, textvariable=self.image_op_var,
                values=["4K Upscale (Real-ESRGAN)", "Remove Background (rembg)", "Picture to Depth Relief (.obj)"],
                width=28, state="readonly", style="Dark.TCombobox", font=("Segoe UI", 8),
            ).pack(side=tk.LEFT, padx=(6, 10))
            tk.Label(self.mode_bar, text="Drops: .png, .jpg, .webp, .bmp", bg=BG_CARD, fg=FG_MUTED, font=("Segoe UI", 8)).pack(side=tk.RIGHT)

    def _trigger_web_override(self) -> None:
        self._force_next_web = True
        self.on_send_or_stop()

    def _select_mode(self, mode_id: str) -> None:
        self.current_mode = mode_id
        for mid, btn in self._nav_buttons.items():
            if mid == mode_id:
                btn._base_bg = BG_ACTIVE
                btn._hover_bg = BG_ACTIVE
                btn.config(bg=BG_ACTIVE, fg=FG_PRIMARY, font=("Segoe UI", 9, "bold"))
            else:
                btn._base_bg = BG_SIDEBAR
                btn._hover_bg = BG_HOVER
                btn.config(bg=BG_SIDEBAR, fg=FG_MUTED, font=("Segoe UI", 9))
        self.header_title_lbl.config(text=MODE_TITLE_MAP[mode_id])
        self.clear_attachment()
        self._render_mode_bar()

    def _get_prompt_text(self) -> str:
        return self.prompt_input.get("1.0", tk.END).strip()

    def _clear_prompt_input(self) -> None:
        self.prompt_input.delete("1.0", tk.END)

    def _on_return(self, event) -> str:
        if event.state & 0x0001:
            return ""
        self.on_send_or_stop()
        return "break"

    def _on_shift_return(self, _event) -> str:
        self.prompt_input.insert(tk.INSERT, "\n")
        return "break"

    def _on_paste(self, _event=None) -> str:
        if ImageGrab is not None:
            try:
                clip = ImageGrab.grabclipboard()
                if isinstance(clip, Image.Image):
                    fd, tmp_png = tempfile.mkstemp(prefix="clip_img_", suffix=".png")
                    os.close(fd)
                    clip.save(tmp_png, "PNG")
                    self._temp_files.append(tmp_png)
                    ok, reason = validate_file_for_mode(self.current_mode, tmp_png)
                    if not ok:
                        self._refuse_file(tmp_png, reason, show_dialog=True)
                    else:
                        self._accept_validated_file(tmp_png)
                    return "break"
                if isinstance(clip, list) and clip:
                    self.handle_dropped_paths([str(p) for p in clip], show_dialog=True)
                    return "break"
            except Exception:
                pass
        return ""

    def _append_chat(self, text: str, tag: str = "ai_text") -> None:
        follow = self._is_near_bottom()
        self.chat_text.config(state=tk.NORMAL)
        self.chat_text.insert(tk.END, text, tag)
        if follow:
            self.chat_text.see(tk.END)
        self.chat_text.config(state=tk.DISABLED)

    def _copy_to_clipboard(self, text: str, btn: tk.Button | None = None, restore_text: str = "⧉ Copy") -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update_idletasks()
        if btn is not None and btn.winfo_exists():
            orig_fg = btn.cget("fg")
            btn.config(text="✓ Copied", fg=SUCCESS)
            self.root.after(1500, lambda: btn.config(text=restore_text, fg=orig_fg) if btn.winfo_exists() else None)

    def _on_chat_selection_copied(self, _txt: str) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        self.run_state_lbl.config(text="✓ Copied", fg=SUCCESS)
        self.root.after(
            1500,
            lambda: self.run_state_lbl.config(text="Ready", fg=FG_MUTED)
            if (self.run_state_lbl.winfo_exists() and not (self.worker_thread and self.worker_thread.is_alive()))
            else None,
        )

    def _add_turn_actions(
        self,
        text_to_copy: str,
        *,
        is_user: bool = False,
        message_id: int = 0,
        raw_user_text: str = "",
    ) -> None:
        if not text_to_copy.strip():
            return
        bar = tk.Frame(self.chat_text, bg=BG_CANVAS)
        bar.copyable_text = ""  # type: ignore[attr-defined]
        copy_btn = self._make_flat_btn(
            bar, text="⧉ Copy", command=lambda: None,
            bg=BG_CANVAS, fg=FG_MUTED, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=6, pady=2, anchor=tk.CENTER,
        )
        copy_btn.config(command=lambda t=text_to_copy, b=copy_btn: self._copy_to_clipboard(t, b, "⧉ Copy"))
        copy_btn.pack(side=tk.LEFT, padx=(0, 4))

        if is_user and message_id and self.current_conv_id and not self.is_temporary_chat:
            self._make_flat_btn(
                bar, text="✎ Edit", command=lambda mid=message_id, txt=raw_user_text or text_to_copy: self._edit_and_resend(mid, txt),
                bg=BG_CANVAS, fg=FG_MUTED, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=6, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.LEFT)
        elif not is_user and self.current_mode in ("chat", "coding") and self.chat_history:
            self._make_flat_btn(
                bar, text="↻ Regenerate", command=self._regenerate_last,
                bg=BG_CANVAS, fg=FG_MUTED, hover_bg=BG_HOVER, font=("Segoe UI", 8), padx=6, pady=2, anchor=tk.CENTER,
            ).pack(side=tk.LEFT)

        row_tag = "user_meta_row" if is_user else "ai_meta_row"
        self.chat_text.config(state=tk.NORMAL)
        self.chat_text.window_create(tk.END, window=bar)
        self.chat_text.insert(tk.END, "\n", row_tag)
        self.chat_text.see(tk.END)
        self.chat_text.config(state=tk.DISABLED)

    def _append_user_turn(self, label: str, bubble_text: str, copy_payload: str | None = None, message_id: int = 0) -> None:
        raw_copy = copy_payload if copy_payload is not None else bubble_text
        self._append_chat(f"{label}\n", "user_label")
        self._append_chat(f"{bubble_text}\n", "user_msg")
        self._add_turn_actions(raw_copy, is_user=True, message_id=message_id, raw_user_text=raw_copy)
        self._full_transcript.append(("You", raw_copy))

    def on_copy_chat(self) -> None:
        if not self._full_transcript:
            return
        formatted = "\n\n---\n\n".join(f"{role}:\n{body}" for role, body in self._full_transcript)
        self._copy_to_clipboard(formatted, self.copy_chat_btn, "⧉ Copy")

    def _open_image_zoom(self, image_path: str) -> None:
        if not HAS_IMAGETK or not os.path.exists(image_path):
            return
        try:
            src = ImageOps.exif_transpose(Image.open(image_path))
        except Exception:
            return
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        max_w, max_h = max(320, int(sw * 0.84)), max(240, int(sh * 0.84))
        iw, ih = src.size
        scale = min(max_w / max(iw, 1), max_h / max(ih, 1), 2.5)
        zoomed = src.resize((max(1, int(iw * scale)), max(1, int(ih * scale))), Image.Resampling.LANCZOS)

        win = tk.Toplevel(self.root)
        win.title("Photo Preview")
        win.configure(bg="#090b10")
        win.transient(self.root)
        apply_dark_titlebar(win)
        win_w, win_h = min(sw - 40, zoomed.width + 24), min(sh - 60, zoomed.height + 42)
        win.geometry(f"{win_w}x{win_h}+{max(0, (sw - win_w) // 2)}+{max(0, (sh - win_h) // 2)}")
        top = tk.Frame(win, bg="#090b10")
        top.pack(fill=tk.X, padx=10, pady=(6, 0))
        tk.Label(top, text="Click photo or press Esc to close", bg="#090b10", fg=FG_MUTED, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        tk.Button(top, text="✕", command=win.destroy, bg="#1c212b", fg=FG_PRIMARY, bd=0, padx=10, pady=2, cursor="hand2").pack(side=tk.RIGHT)
        photo = ImageTk.PhotoImage(zoomed)
        win._zoom_photo = photo
        lbl = tk.Label(win, image=photo, bg="#090b10", cursor="hand2")
        lbl.pack(expand=True, padx=10, pady=(4, 10))
        lbl.bind("<Button-1>", lambda _e: win.destroy())
        win.bind("<Escape>", lambda _e: win.destroy())
        win.grab_set()
        win.focus_set()

    def _embed_image_in_chat(self, image_path: str) -> None:
        if not HAS_IMAGETK or not os.path.exists(image_path):
            return
        try:
            img = ImageOps.exif_transpose(Image.open(image_path))
            img.thumbnail((320, 260), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(img)
            self._chat_images.append(photo)
            self.chat_text.config(state=tk.NORMAL)
            self.chat_text.insert(tk.END, "   ")
            img_lbl = tk.Label(self.chat_text, image=photo, bg=BG_CANVAS, cursor="hand2", bd=0, highlightthickness=1, highlightbackground=BORDER_SUBTLE)
            img_lbl.bind("<Button-1>", lambda _e, p=image_path: self._open_image_zoom(p))
            self.chat_text.window_create(tk.END, window=img_lbl)
            self.chat_text.insert(tk.END, "\n")
            self.chat_text.see(tk.END)
            self.chat_text.config(state=tk.DISABLED)
        except Exception as exc:
            self._append_chat(f"[Preview skipped: {exc}]\n", "ai_log")

    def _insert_welcome(self) -> None:
        title = "✦  AI Toolkit (Temporary Privacy Chat)" if self.is_temporary_chat else "✦  AI Toolkit Local Workstation"
        self._append_chat(f"{title}\n", "ai_label")
        msg = (
            "Temporary chat is active: messages will NOT be saved to SQLite or persistent memory.\n"
            if self.is_temporary_chat
            else "Persistent llama-server streaming, specialist model routing, fast web research, and creative studios ready.\n"
        )
        self._append_chat(msg, "ai_text")

    def on_new_chat(self, project_id: str | None = None, *, temporary: bool | None = None) -> None:
        self.current_conv_id = ""
        self.pending_project_id = project_id
        self.is_temporary_chat = bool(self.settings.get("temporary_chat_default", False)) if temporary is None else bool(temporary)
        self.chat_history.clear()
        self._full_transcript.clear()
        self.chat_text.config(state=tk.NORMAL)
        self.chat_text.delete("1.0", tk.END)
        self.chat_text.config(state=tk.DISABLED)
        self._chat_images.clear()
        self.clear_attachment()
        if hasattr(self, "conv_sidebar"):
            self.conv_sidebar.set_active_conversation("")
        self._insert_welcome()
        self.refresh_status()

    def on_open_conv(self, conv_id: str) -> None:
        conv = get_conversation(conv_id)
        if not conv:
            messagebox.showwarning("Missing Conversation", "This conversation could not be loaded.")
            return
        self.is_temporary_chat = False
        if conv.get("project_id"):
            for pr in list_projects():
                if pr["id"] == conv["project_id"] and pr.get("workspace_dir") and os.path.isdir(pr["workspace_dir"]):
                    self.current_project_dir = pr["workspace_dir"]
                    os.environ["AI_OUTPUT_DIR"] = self.current_project_dir
                    break
        self.current_conv_id = conv_id
        self.pending_project_id = conv.get("project_id")
        self.computer_mgr.conversation_id = conv_id
        self.computer_mgr.workspace_dir = self.current_project_dir
        self.chat_history.clear()
        self._full_transcript.clear()
        self.chat_text.config(state=tk.NORMAL)
        self.chat_text.delete("1.0", tk.END)
        self.chat_text.config(state=tk.DISABLED)
        self._chat_images.clear()
        self.clear_attachment()

        theme = self.settings.get("theme", "dark")
        msgs = get_messages(conv_id, limit=200)
        for m in msgs:
            role, body = m["role"], m["content"]
            if role == "user":
                self.chat_history.append(("user", body))
                self._append_user_turn("You", body, copy_payload=body, message_id=int(m["id"]))
            elif role == "assistant":
                self.chat_history.append(("assistant", body))
                self._append_chat(f"✦  {conv.get('model_name') or active_chat_short()}\n", "ai_label")
                self.chat_text.config(state=tk.NORMAL)
                self.md_renderer.render(body)
                srcs = (m.get("metadata") or {}).get("sources") or []
                if srcs:
                    self.chat_text.insert(tk.END, " ")
                    self.chat_text.window_create(tk.END, window=SourcesBar(self.chat_text, srcs, theme_name=theme))
                    self.chat_text.insert(tk.END, "\n")
                self.chat_text.config(state=tk.DISABLED)
                self._add_turn_actions(body, is_user=False)
                self._full_transcript.append((conv.get("model_name") or "Assistant", body))

        if hasattr(self, "conv_sidebar"):
            self.conv_sidebar.set_active_conversation(conv_id)
        self.refresh_status()
        self._scroll_to_bottom()

    def _edit_and_resend(self, message_id: int, orig_text: str) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        edited = simpledialog.askstring("Edit & Resend Message", "Update your message:", initialvalue=orig_text, parent=self.root)
        if not edited or not edited.strip():
            return
        if update_message_and_truncate(self.current_conv_id, message_id, edited.strip()):
            self.on_open_conv(self.current_conv_id)
            self._submit_chat_prompt(edited.strip(), skip_db_save=True)

    def _regenerate_last(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        last_user = next((c for r, c in reversed(self.chat_history) if r == "user"), "")
        if not last_user:
            return
        if self.current_conv_id and not self.is_temporary_chat:
            delete_last_assistant_message(self.current_conv_id)
            self.on_open_conv(self.current_conv_id)
        self._submit_chat_prompt(last_user, skip_db_save=True, already_displayed=True)

    def set_attachment(self, path: str) -> None:
        self.attached_file = path
        self.attach_lbl.config(text=f"📎 {os.path.basename(path)}")
        self.attach_bar.pack(fill=tk.X, before=self.prompt_input, pady=(0, 6))

    def clear_attachment(self) -> None:
        self.attached_file = None
        self.attach_bar.pack_forget()

    def _refuse_file(self, path: str, reason: str, show_dialog: bool = True) -> None:
        mode_name = MODE_TITLE_MAP.get(self.current_mode, self.current_mode)
        name = os.path.basename(path)
        self._append_chat(f"[Refused by {mode_name}] {name}\n", "error")
        self._append_chat(f"{reason}\n", "refused")
        if show_dialog:
            messagebox.showwarning(f"Refused by {mode_name}", f"File: {name}\n\n{reason}")

    def _accept_validated_file(self, path: str) -> None:
        ext = os.path.splitext(path)[1].lower()
        if self.current_mode in ("chat", "coding", "blender", "draw", "voice"):
            if self.current_mode in ("draw", "voice") and ext in PROMPT_TEXT_EXTS:
                with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
                    content = f.read()
                self.prompt_input.delete("1.0", tk.END)
                self.prompt_input.insert("1.0", content)
            self.set_attachment(path)
            if ext in IMAGE_EXTS:
                self._embed_image_in_chat(path)
            else:
                self._append_chat(f"✦ Attached for {MODE_TITLE_MAP[self.current_mode]}: {os.path.basename(path)}\n", "success")
        elif self.current_mode == "music" and ext in PROMPT_TEXT_EXTS:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
                self.prompt_input.delete("1.0", tk.END)
                self.prompt_input.insert("1.0", f.read())
            self.set_attachment(path)
        elif self.current_mode == "image3d":
            self.set_attachment(path)
            self._embed_image_in_chat(path)

    def handle_dropped_paths(self, paths: list[str], show_dialog: bool = True) -> None:
        for p in paths:
            if not p or not os.path.exists(p):
                continue
            if os.path.isdir(p):
                self.select_project(p)
                continue
            ok, reason = validate_file_for_mode(self.current_mode, p)
            if not ok:
                self._refuse_file(p, reason, show_dialog=show_dialog)
                continue
            self._accept_validated_file(p)

    def on_attach(self) -> None:
        if self.current_mode == "image3d":
            ft = [("Images", "*.png;*.jpg;*.jpeg;*.webp;*.bmp"), ("All files", "*.*")]
        elif self.current_mode == "voice":
            ft = [("Scripts & Audio", "*.txt;*.md;*.wav;*.mp3;*.ogg;*.flac;*.m4a"), ("All files", "*.*")]
        elif self.current_mode == "draw":
            ft = [("Images & Prompt Text", "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.txt;*.md"), ("All files", "*.*")]
        else:
            ft = [("Supported Files", "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.pdf;*.wav;*.mp3;*.ogg;*.flac;*.m4a;*.txt;*.md;*.py;*.json;*.csv;*.log"), ("All files", "*.*")]
        path = filedialog.askopenfilename(title=f"Attach file for {MODE_TITLE_MAP[self.current_mode]}", initialdir=self.current_project_dir, filetypes=ft)
        if not path:
            return
        ok, reason = validate_file_for_mode(self.current_mode, path)
        if not ok:
            self._refuse_file(path, reason, show_dialog=True)
            return
        self._accept_validated_file(path)

    def refresh_status(self) -> None:
        self.sidebar_model_lbl.config(text=active_coder_short())
        eng_st = get_engine().get_status()
        loaded_str = f"Loaded: {eng_st['model_name']} [{eng_st['backend']}]" if eng_st.get("loaded") else "Server: Idle"
        speed_str = f" · {self._last_metrics_str}" if self._last_metrics_str else ""
        self.header_proj_lbl.config(
            text=f"📁 {self.current_project_dir}  ·  {loaded_str}  ·  {self._last_ctx_str}{speed_str}"
        )
        if self.is_temporary_chat:
            self.temp_badge.pack(side=tk.LEFT, padx=(6, 0))
        else:
            self.temp_badge.pack_forget()

        if os.path.exists(HERETIC_PATH):
            self.heretic_btn.config(text="✓  Gemma 4 E4B Heretic Ready", fg=SUCCESS)
        else:
            self.heretic_btn.config(text="↓  Download Gemma Heretic", fg=FG_BODY)

        try:
            warn_days = int(self.settings.get("warn_expiration_days", 5))
            expiring = get_expiring_soon(warn_days=warn_days, settings=self.settings)
            if expiring:
                self.expiry_warn_btn.config(text=f"⚠ {len(expiring)} expiring")
                self.expiry_warn_btn.pack(side=tk.RIGHT, padx=(6, 0))
            else:
                self.expiry_warn_btn.pack_forget()
        except Exception:
            pass

        def _probe() -> None:
            connected = is_blender_connected(timeout=0.8)
            txt = "● Blender 5.2 Connected" if connected else "○ Blender 5.2 Offline"
            color = SUCCESS if connected else FG_MUTED
            try:
                if self.root.winfo_exists():
                    self.root.after(0, lambda: self.sidebar_blender_lbl.config(text=txt, fg=color) if self.sidebar_blender_lbl.winfo_exists() else None)
            except (RuntimeError, tk.TclError):
                pass

        threading.Thread(target=_probe, daemon=True).start()

    def _set_running_ui(self, running: bool, label_text: str) -> None:
        if running:
            self.send_btn._base_bg = DANGER
            self.send_btn._hover_bg = DANGER_HOVER
            self.send_btn.config(text="■  Stop", bg=DANGER)
            self.run_state_lbl.config(text=label_text, fg=ACCENT_HOVER)
        else:
            self.send_btn._base_bg = ACCENT
            self.send_btn._hover_bg = ACCENT_HOVER
            self.send_btn.config(text="Send  ↑", bg=ACCENT)
            self.run_state_lbl.config(text=label_text, fg=FG_MUTED)

    def stop_active_task(self) -> None:
        self.cancel_event.set()
        proc = self.active_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        self._append_chat("[Stopped by user]\n", "error")

    def on_send_or_stop(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            self.stop_active_task()
            return
        if self.current_mode in ("chat", "coding"):
            self._submit_chat()
        elif self.current_mode == "blender":
            self._submit_blender()
        elif self.current_mode == "draw":
            self._submit_draw()
        elif self.current_mode == "voice":
            self._submit_voice()
        elif self.current_mode == "music":
            self._submit_music()
        elif self.current_mode == "image3d":
            self._submit_image3d()

    def _prepare_attachment_payload(self, typed: str, attached: str | None, defaults: dict[str, str]) -> tuple[str, str, str, str] | None:
        display_msg, turn_content, image_arg, audio_arg = typed, typed, "", ""
        if attached and os.path.exists(attached):
            fname = os.path.basename(attached)
            ext = os.path.splitext(attached)[1].lower()
            if ext in IMAGE_EXTS:
                image_arg = attached
                prompt_note = typed or defaults["image"]
                turn_content, display_msg = prompt_note, f"[📷 {fname}] {prompt_note}"
            elif ext in AUDIO_EXTS:
                audio_arg = attached
                prompt_note = typed or defaults["audio"]
                turn_content, display_msg = prompt_note, f"[🎵 {fname}] {prompt_note}"
            elif ext in PDF_EXTS:
                try:
                    from pypdf import PdfReader
                    reader = PdfReader(attached)
                    pdf_body = "\n".join(page.extract_text() or "" for page in reader.pages[:25]).strip()[:12000]
                except Exception as exc:
                    messagebox.showwarning("PDF Read Error", f"Could not read PDF: {exc}")
                    return None
                prompt_note = typed or defaults["pdf"]
                turn_content = f"Attached PDF ({fname}):\n```\n{pdf_body}\n```\n\n{prompt_note}"
                display_msg = f"[📄 {fname}] {prompt_note}"
            else:
                try:
                    with open(attached, "r", encoding="utf-8-sig", errors="replace") as f:
                        file_body = f.read(12000)
                except Exception as exc:
                    messagebox.showwarning("Read Error", f"Could not read file: {exc}")
                    return None
                prompt_note = typed or defaults["text"]
                turn_content = f"Attached file ({fname}):\n```\n{file_body}\n```\n\n{prompt_note}"
                display_msg = f"[📎 {fname}] {prompt_note}"
        return display_msg, turn_content, image_arg, audio_arg

    def _gui_approval_callback(self, op) -> tuple[str, str]:
        dlg = CommandApprovalDialog(self.root, op, self.computer_mgr.perms.mode, self.computer_mgr.perms.scope, theme_name=self.settings.get("theme", "dark"))
        self.root.wait_window(dlg)
        return dlg.result_action, dlg.result_command

    def _threadsafe_tool_approval(self, tool_name: str, args: dict, desc: str) -> bool:
        ev = threading.Event()
        holder = {"ok": False}

        def _ask() -> None:
            holder["ok"] = messagebox.askyesno(
                "Agent Tool Permission",
                f"Allow agent to run `{tool_name}`?\n\n{desc}\n\nArgs:\n{json.dumps(args, indent=2, ensure_ascii=False)[:500]}",
                parent=self.root,
            )
            ev.set()

        self.root.after(0, _ask)
        ev.wait()
        return holder["ok"]

    def _emit_direct_assistant_message(self, title: str, md_body: str, conv_id: str) -> None:
        self._append_chat(f"✦  {title}\n", "ai_label")
        self.chat_text.config(state=tk.NORMAL)
        self.md_renderer.render(md_body)
        self.chat_text.config(state=tk.DISABLED)
        self._add_turn_actions(md_body, is_user=False)
        self._full_transcript.append((title, md_body))
        self.chat_history.append(("assistant", md_body))
        if conv_id and not self.is_temporary_chat:
            append_message(conv_id, "assistant", md_body)
        if hasattr(self, "conv_sidebar"):
            self.conv_sidebar.refresh()

    def _submit_chat(self) -> None:
        typed = self._get_prompt_text()
        attached = self.attached_file
        if not typed and not attached:
            messagebox.showwarning("Empty Message", "Type a message or attach a file.")
            return
        payload = self._prepare_attachment_payload(
            typed, attached,
            {
                "image": "Describe and analyze this image in detail.",
                "audio": "Listen to this audio, transcribe it, and summarize what you hear.",
                "pdf": "Summarize and explain this PDF.",
                "text": "Analyze and explain this file.",
            },
        )
        if payload is None:
            return
        display_msg, turn_content, image_arg, audio_arg = payload
        self._clear_prompt_input()
        self.clear_attachment()
        self._submit_chat_prompt(
            turn_content,
            typed=typed,
            display_msg=display_msg,
            attached_path=attached or "",
            image_arg=image_arg,
            audio_arg=audio_arg,
        )

    def _submit_chat_prompt(
        self,
        turn_content: str,
        *,
        typed: str = "",
        display_msg: str = "",
        attached_path: str = "",
        image_arg: str = "",
        audio_arg: str = "",
        skip_db_save: bool = False,
        already_displayed: bool = False,
    ) -> None:
        typed = typed or turn_content
        display_msg = display_msg or turn_content
        force_web = self._force_next_web
        self._force_next_web = False

        conv_id = ""
        saved_msg_id = 0
        if not self.is_temporary_chat:
            if not self.current_conv_id:
                proj_id = self.pending_project_id or (self.conv_sidebar.active_project_id if hasattr(self, "conv_sidebar") and self.conv_sidebar.active_project_id else None)
                conv = create_conversation(title="New Chat", project_id=proj_id, model_name=self.model_select_var.get())
                self.current_conv_id = conv["id"]
            conv_id = self.current_conv_id
            if not skip_db_save:
                ok_budget, budget_warn = check_storage_budget(len(turn_content.encode("utf-8")) + 512)
                if not ok_budget:
                    messagebox.showwarning("Storage Limit Reached", budget_warn)
                    return
                saved_msg_id = append_message(
                    conv_id, "user", turn_content,
                    metadata={"display": display_msg}, attachment_path=attached_path,
                )
            if hasattr(self, "conv_sidebar"):
                self.conv_sidebar.set_active_conversation(conv_id)

        if not already_displayed:
            self._append_user_turn("You", display_msg, copy_payload=turn_content, message_id=saved_msg_id)

        # Computer access planner for explicit PC inspection/operation requests
        self.computer_mgr.conversation_id = conv_id
        self.computer_mgr.workspace_dir = self.current_project_dir
        self.computer_mgr.new_task()
        plan = plan_computer_actions(typed, workspace_dir=self.current_project_dir) if typed else {"handled": False}
        if plan.get("clarification"):
            self.chat_history.append(("user", turn_content))
            self._emit_direct_assistant_message("AI Toolkit", plan["clarification"], conv_id)
            return
        if plan.get("direct_reply"):
            self.chat_history.append(("user", turn_content))
            self._emit_direct_assistant_message("AI Toolkit", plan["direct_reply"], conv_id)
            return

        comp_ctx_blocks: list[str] = []
        if plan.get("operations"):
            for op in plan["operations"]:
                res_op = self.computer_mgr.run_operation(op)
                comp_ctx_blocks.append(
                    f"[Verified Computer Operation Result]\nOperation: {res_op.description}\nTarget: {res_op.target}\n"
                    f"Permission: {res_op.permission_status}\nStatus: {res_op.execution_status}\n"
                    f"Output:\n{res_op.result or '(none)'}\nError: {res_op.error or 'none'}"
                )

        # Choose model & route transparently
        choice = self.model_select_var.get()
        routing_mode = "auto" if (choice == "[Auto-Route by Task]" or self.settings.get("model_routing_mode") == "auto") else "manual"
        manual_model = "" if choice == "[Auto-Route by Task]" else choice
        if self.current_mode == "coding" and routing_mode == "auto":
            task_hint = "programming"
        else:
            from core.instructions import classify_task
            task_hint = classify_task(typed, has_attachment=bool(attached_path), has_image=bool(image_arg))

        eng = get_engine()
        route = select_model_for_turn(
            task_type=task_hint,
            has_image=bool(image_arg),
            has_audio=bool(audio_arg),
            routing_mode=routing_mode,
            manual_model=manual_model,
            current_loaded_path=eng.get_status().get("model_path", ""),
            gpu_busy=self.cpu_only_var.get(),
            simple_prompt=(len(typed.split()) <= 6),
        )
        chosen_entry = route.get("model")
        if not chosen_entry:
            messagebox.showwarning("No Model", "No local GGUF model found in C:\\AI_Toolkit\\models\\ollama.")
            return
        model_path = chosen_entry["install_path"]
        model_label = chosen_entry["name"]
        gpu_layers = 0 if self.cpu_only_var.get() else int(route.get("gpu_layers", 99))

        agent_choice = self.agent_mode_var.get()
        self.cancel_event.clear()
        self._start_chat_worker(
            turn_content=turn_content,
            typed=typed,
            conv_id=conv_id,
            model_path=model_path,
            model_label=model_label,
            route_reason=route["reason"] if route.get("switched") or routing_mode == "auto" else "",
            gpu_layers=gpu_layers,
            comp_ctx_blocks=comp_ctx_blocks,
            image_arg=image_arg,
            audio_arg=audio_arg,
            force_web=force_web,
            agent_mode=agent_choice,
        )

    def _start_chat_worker(
        self,
        *,
        turn_content: str,
        typed: str,
        conv_id: str,
        model_path: str,
        model_label: str,
        route_reason: str,
        gpu_layers: int,
        comp_ctx_blocks: list[str],
        image_arg: str,
        audio_arg: str,
        force_web: bool,
        agent_mode: str,
    ) -> None:
        self._append_chat(f"✦  {model_label}\n", "ai_label")
        self._set_running_ui(True, f"Running: {model_label}...")

        self.chat_text.config(state=tk.NORMAL)
        stream_mark = f"stream_{id(turn_content)}_{datetime.now().timestamp()}"
        self.chat_text.mark_set(stream_mark, "end-1c")
        self.chat_text.mark_gravity(stream_mark, tk.LEFT)
        self.chat_text.config(state=tk.DISABLED)

        act_holder: dict[str, ActivityBar | None] = {"bar": None}
        sources_holder: dict[str, list[dict]] = {"list": []}

        def _push_act(step: str) -> None:
            def _ui() -> None:
                if act_holder["bar"] is None:
                    bar = ActivityBar(self.chat_text)
                    act_holder["bar"] = bar
                    self.chat_text.config(state=tk.NORMAL)
                    self.chat_text.insert(stream_mark, " ")
                    self.chat_text.window_create(stream_mark, window=bar)
                    self.chat_text.insert(stream_mark, "\n")
                    self.chat_text.config(state=tk.DISABLED)
                act_holder["bar"].add_step(step)
            self.root.after(0, _ui)

        def _render_md(md_snap: str, *, streaming: bool = False) -> None:
            follow = self._is_near_bottom()
            self.chat_text.config(state=tk.NORMAL)
            self.chat_text.delete(stream_mark, tk.END)
            self.md_renderer.render(md_snap, streaming=streaming)
            if follow:
                self.chat_text.see(tk.END)
            self.chat_text.config(state=tk.DISABLED)

        def _worker() -> None:
            reply_text = ""
            metrics: dict = {}
            task_type = "general"
            diag: dict = {}
            err_msg = ""
            try:
                if route_reason:
                    _push_act(route_reason)

                cfg = self.settings
                ctx_size = int(cfg.get("ctx_size") or 4096)
                max_tokens = int(cfg.get("max_output_tokens") or 1536)
                temp = float(self.chat_temp_var.get())
                top_p = float(cfg.get("top_p") or 0.9)
                top_k = int(cfg.get("top_k") or 40)
                rep_pen = float(cfg.get("repeat_penalty") or 1.15)
                seed = int(cfg.get("seed") if cfg.get("seed") is not None else -1)
                threads = int(cfg.get("cpu_threads") or 6)
                kv_q = str(cfg.get("kv_quant") or "q8_0")
                fa = str(cfg.get("flash_attn") or "on")
                keep_vis = bool(cfg.get("keep_vision_loaded", False))
                beh_preset = str(cfg.get("behavior_preset") or "Standard Assistant")
                web_choice = {"Auto": "auto", "Off": "off", "Always": "always"}.get(self.web_mode_var.get(), "auto")

                if agent_mode in ("Agent", "Research Agent"):
                    res = run_agent_loop(
                        typed,
                        mode="research_agent" if agent_mode == "Research Agent" else "workspace_agent",
                        model_path=model_path,
                        workspace_dir=self.current_project_dir,
                        ctx_size=ctx_size,
                        max_tokens=max_tokens,
                        temperature=0.3,
                        gpu_layers=gpu_layers,
                        threads=threads,
                        kv_quant=kv_q,
                        flash_attn=fa,
                        max_iterations=int(cfg.get("agent_max_iterations") or 6),
                        max_tool_calls=int(cfg.get("agent_max_tool_calls") or 10),
                        max_time_s=float(cfg.get("agent_max_time_s") or 90),
                        permission_level=str(cfg.get("agent_permission_level") or "ask_dangerous"),
                        internet_enabled=(web_choice != "off"),
                        research_depth=str(cfg.get("research_depth") or "standard"),
                        allowed_domains=list(cfg.get("web_allowed_domains") or []),
                        restricted_domains=list(cfg.get("web_restricted_domains") or []),
                        behavior_preset=beh_preset,
                        conversation_id=conv_id,
                        cancel_event=self.cancel_event,
                        approval_callback=self._threadsafe_tool_approval,
                        on_progress=_push_act,
                    )
                    reply_text = res.get("final_answer") or ""
                    sources_holder["list"] = res.get("sources") or []
                    if res.get("files_modified"):
                        _push_act("Modified: " + ", ".join(os.path.basename(p) for p in res["files_modified"]))
                    if res.get("errors"):
                        _push_act("Agent notes: " + "; ".join(res["errors"][:3]))
                    task_type = "agent"
                    self.root.after(0, lambda s=reply_text: _render_md(s))
                else:
                    # Standard / Coding Multi-Turn Chat Pipeline
                    mem_on = bool(cfg.get("memory_enabled", True)) and not self.is_temporary_chat
                    if mem_on:
                        add_or_update_memory(
                            "user_info",
                            "User PC specs: AMD Ryzen 5 5500 CPU, Intel Arc A580 8GB GPU, 16GB DDR4 RAM, 512GB NVMe SSD, Windows 11.",
                            topic_key="pc_hardware_specs", source_type="user_provided", importance=9,
                        )

                    active_state, rolling_sum, sum_cnt = {}, "", 0
                    hist_msgs: list = list(self.chat_history)
                    if conv_id:
                        crow = get_conversation(conv_id)
                        if crow:
                            active_state = get_active_state(conv_id)
                            rolling_sum = crow.get("rolling_summary") or ""
                            sum_cnt = int(crow.get("summary_msg_count") or 0)
                            db_m = get_messages(conv_id, limit=24)
                            if db_m and db_m[-1]["role"] == "user":
                                hist_msgs = db_m[:-1]
                            else:
                                hist_msgs = db_m

                    ctx_state = resolve_context(
                        typed, hist_msgs, active_state,
                        active_project=self.current_project_dir, selected_model=model_label,
                    )
                    resolved_q = ctx_state.get("resolved_query") or typed
                    if ctx_state.get("is_followup"):
                        _push_act(f"Resolved follow-up -> {resolved_q[:64]}")
                    elif ctx_state.get("topic_shifted"):
                        _push_act("Detected new topic")

                    memories = retrieve_relevant(resolved_q, project_dir=self.current_project_dir, limit=6) if mem_on else []
                    proj_ctx = get_project_continuity(self.current_project_dir) if (mem_on and self.current_project_dir) else ""
                    if memories or proj_ctx:
                        _push_act(f"Retrieved {len(memories)} memory item(s)")

                    v_math = evaluate_math_prompt(typed)
                    if v_math:
                        _push_act("Verified math via deterministic AST calculator")

                    tool_blocks = list(comp_ctx_blocks)
                    if needs_time_context(typed) or needs_weather(typed):
                        tool_blocks.append(get_local_datetime_summary())
                        _push_act("Checked local system date & time")

                    web_ctx, web_notes, offline_notice = "", "", ""
                    web_imgs: list[str] = []
                    has_priv = bool(image_arg or audio_arg or "Attached " in turn_content)

                    if needs_weather(typed):
                        wx_loc = extract_weather_location(typed, cfg.get("weather_location", ""))
                        if not wx_loc:
                            tool_blocks.append("Weather notice: No city specified or configured in Settings. Ask the user for their city.")
                        else:
                            _push_act(f"Fetching weather for {wx_loc}...")
                            wx = fetch_weather(wx_loc)
                            if wx["ok"]:
                                tool_blocks.append(wx["summary"])
                                sources_holder["list"].append({"title": f"Open-Meteo: {wx['location']}", "url": wx["source_url"]})
                            else:
                                tool_blocks.append(f"Weather unavailable: {wx['error']}")
                    else:
                        import web_search
                        if web_search.should_search_web(typed, resolved_q, mode=web_choice, has_private_attachment=has_priv, manual_force=force_web):
                            allow_req = True
                            if cfg.get("web_ask_before_request"):
                                allow_req = self._threadsafe_tool_approval("web_search", {"query": resolved_q}, "Send concise query to external web search?")
                            if allow_req:
                                _push_act(f"Researching '{resolved_q[:48]}'...")
                                g = web_search.gather(
                                    resolved_q,
                                    max_results=int(cfg.get("web_max_sources") or 5),
                                    max_images=int(cfg.get("image_search_count") or 1),
                                    deadline=float(cfg.get("web_timeout_s") or 6.5),
                                    page_timeout_s=float(cfg.get("web_page_timeout_s") or 3.5),
                                    max_download_kb=int(cfg.get("web_max_download_kb") or 350),
                                    allowed_domains=list(cfg.get("web_allowed_domains") or []),
                                    restricted_domains=list(cfg.get("web_restricted_domains") or []),
                                    image_search_enabled=bool(cfg.get("image_search_enabled", True)),
                                    has_attachment=has_priv,
                                )
                                if not g["online"]:
                                    offline_notice = g.get("offline_notice") or web_search.OFFLINE_NOTICE_TEXT
                                    _push_act("Offline — answering from local knowledge")
                                else:
                                    sources_holder["list"] = g["results"]
                                    web_imgs = g["images"]
                                    web_notes = g.get("notes") or detect_source_notes(g["results"])
                                    web_ctx = web_search.format_context(g["results"])
                                    _push_act(f"Kept {len(g['results'])} credible source(s), {len(web_imgs)} photo(s)")
                                    for wp in web_imgs:
                                        self.root.after(0, lambda p=wp: self._embed_image_in_chat(p))

                    sys_p, built_p, task_type, diag = build_turn_prompts(
                        turn_content,
                        model_name=os.path.basename(model_path),
                        model_path=model_path,
                        history=hist_msgs,
                        active_state=ctx_state,
                        rolling_summary=rolling_sum,
                        memories=memories,
                        project_context=proj_ctx,
                        verified_math=v_math,
                        tool_results_text="\n\n".join(tool_blocks),
                        web_context=web_ctx,
                        has_attachment=has_priv,
                        has_image=bool(image_arg),
                        behavior_preset=beh_preset,
                        resolved_query=resolved_q,
                        ctx_size=ctx_size,
                        max_output_tokens=max_tokens,
                        offline_notice=offline_notice,
                        web_notes=web_notes,
                    )
                    self._last_ctx_str = f"Ctx {diag['total_prompt_tokens']}/{diag['context_window']} ({diag['usage_pct']}%)"
                    _push_act(f"Task -> {task_type} | {self._last_ctx_str}")
                    if diag.get("trimmed_notice"):
                        _push_act(diag["trimmed_notice"])

                    try:
                        paths = ensure_storage_layout(model_path)
                        diag_save = {k: v for k, v in diag.items() if k != "chat_messages"}
                        diag_save["web_query"] = resolved_q if sources_holder["list"] else ""
                        diag_save["web_sources"] = [{"title": s.get("title", ""), "url": s.get("url", "")} for s in sources_holder["list"]]
                        with open(os.path.join(paths["config"], "last_diagnostics.json"), "w", encoding="utf-8") as df:
                            json.dump(diag_save, df, indent=2, ensure_ascii=False)
                    except Exception:
                        pass

                    if audio_arg:
                        _push_act("Running multimodal audio pass via llama-cli...")
                        get_engine().unload()
                        reply_text = run_chat_cli_fallback(
                            model_path, built_p, temp=temp, top_p=top_p, top_k=top_k, repeat_penalty=rep_pen, seed=seed,
                            system_prompt=sys_p, audio_path=audio_arg, ctx_size=diag["context_window"],
                            max_tokens=diag["max_output_tokens"], gpu_layers=gpu_layers, threads=threads,
                        )
                        self.root.after(0, lambda s=reply_text: _render_md(s))
                    else:
                        eng = get_engine()
                        _push_act(f"Loading/streaming {model_label} ({'CPU' if gpu_layers == 0 else 'Vulkan0'})...")
                        acc: list[str] = []
                        import time as _time
                        last_draw = 0.0
                        for ev in eng.stream_chat(
                            model_path, diag["chat_messages"],
                            ctx_size=diag["context_window"], max_tokens=diag["max_output_tokens"],
                            temperature=temp, top_p=top_p, top_k=top_k, repeat_penalty=rep_pen, seed=seed,
                            gpu_layers=gpu_layers, threads=threads, flash_attn=fa, kv_quant=kv_q,
                            keep_vision_loaded=keep_vis, image_path=image_arg, cancel_event=self.cancel_event,
                        ):
                            if ev["type"] == "token":
                                acc.append(ev["text"])
                                now_t = _time.monotonic()
                                if now_t - last_draw >= 0.075:
                                    snap = "".join(acc)
                                    self.root.after(0, lambda s=snap: _render_md(s, streaming=True))
                                    last_draw = now_t
                            elif ev["type"] == "done":
                                reply_text = ev.get("text") or "".join(acc)
                                metrics = ev.get("metrics") or {}

                    # Verify citations & Python code blocks without touching code indexing!
                    tool_calls = parse_tool_calls(reply_text)
                    if tool_calls and not audio_arg:
                        tool_outputs: list[str] = []
                        for tc in tool_calls[:2]:
                            result = execute_tool(
                                tc["tool"], tc["args"],
                                workspace_dir=self.current_project_dir,
                                permission_level=str(cfg.get("agent_permission_level") or "ask_dangerous"),
                                internet_enabled=(web_choice != "off"),
                                approval_callback=self._threadsafe_tool_approval,
                                allowed_domains=list(cfg.get("web_allowed_domains") or []),
                                restricted_domains=list(cfg.get("web_restricted_domains") or []),
                                conversation_id=conv_id,
                            )
                            _push_act(f"Executed {tc['tool']} -> ok={result.get('ok')}")
                            tool_outputs.append(
                                f"Tool {tc['tool']}: ok={result.get('ok')}\n"
                                f"Result: {result.get('result') or '(none)'}\n"
                                f"Error: {result.get('error') or 'none'}"
                            )
                        followup_messages = list(diag["chat_messages"])
                        followup_messages.append({"role": "assistant", "content": reply_text})
                        followup_messages.append({
                            "role": "user",
                            "content": "Observed tool results:\n\n" + "\n\n".join(tool_outputs)
                            + "\n\nGive a concise final response based only on these results. Do not emit another tool call.",
                        })
                        acc2: list[str] = []
                        for ev in get_engine().stream_chat(
                            model_path, followup_messages,
                            ctx_size=diag["context_window"], max_tokens=diag["max_output_tokens"],
                            temperature=temp, top_p=top_p, top_k=top_k, repeat_penalty=rep_pen, seed=seed,
                            gpu_layers=gpu_layers, threads=threads, flash_attn=fa, kv_quant=kv_q,
                            keep_vision_loaded=keep_vis, cancel_event=self.cancel_event,
                        ):
                            if ev["type"] == "done":
                                reply_text = ev.get("text") or "".join(acc2)
                            elif ev["type"] == "token":
                                acc2.append(ev["text"])

                    reply_text = verify_citations(reply_text, len(sources_holder["list"]) if web_choice != "off" else 0)
                    wants_cites = bool(re.search(r"\b(cite|citation|where\s+did\s+you\s+get|inline\s+sources)\b", typed, re.I))
                    if not wants_cites:
                        reply_text = strip_inline_citations_prose_only(reply_text)
                    for idx, code in enumerate(re.findall(r"```python\s*\n(.*?)```", reply_text, re.DOTALL | re.IGNORECASE), 1):
                        ok_py, err_py = check_python_syntax(code)
                        _push_act(f"Python block #{idx}: {'syntax OK' if ok_py else err_py}")

                    if conv_id and not self.is_temporary_chat and reply_text.strip():
                        append_message(
                            conv_id, "assistant", reply_text,
                            metadata={"task_type": task_type, "sources": [{"title": s.get("title", ""), "url": s.get("url", "")} for s in sources_holder["list"]], "metrics": metrics},
                            model_name=model_label,
                        )
                        all_m = get_messages(conv_id, limit=60)
                        new_sum, new_cnt = build_incremental_summary(rolling_sum, all_m, sum_cnt)
                        update_active_state(conv_id, ctx_state, rolling_summary=new_sum, summary_msg_count=new_cnt)
                    if mem_on and reply_text.strip():
                        saved = extract_and_store(typed, reply_text, project_dir=self.current_project_dir, model_name=model_label, temporary=self.is_temporary_chat)
                        if saved:
                            _push_act(f"Saved {len(saved)} memory update(s)")

            except Exception as exc:
                err_msg = str(exc)

            def _finish() -> None:
                self._cleanup_temps()
                if err_msg:
                    self._append_chat(f"\n[Error] {err_msg}\n", "error")
                elif reply_text:
                    _render_md(reply_text)
                    if sources_holder["list"]:
                        sbar = SourcesBar(self.chat_text, sources_holder["list"], theme_name=self.settings.get("theme", "dark"))
                        self.chat_text.config(state=tk.NORMAL)
                        self.chat_text.insert(tk.END, "\n ")
                        self.chat_text.window_create(tk.END, window=sbar)
                        self.chat_text.insert(tk.END, "\n")
                        self.chat_text.config(state=tk.DISABLED)
                    self.chat_history.append(("user", turn_content))
                    self.chat_history.append(("assistant", reply_text))
                    self._add_turn_actions(reply_text, is_user=False)
                    self._full_transcript.append((model_label, reply_text))
                if metrics:
                    self._last_metrics_str = f"{metrics.get('tok_per_s', 0)} tok/s"
                self._set_running_ui(False, "Cancelled" if self.cancel_event.is_set() else ("Error" if err_msg else "Ready"))
                if hasattr(self, "conv_sidebar"):
                    self.conv_sidebar.refresh()
                self.refresh_status()

            self.root.after(0, _finish)

        self.worker_thread = threading.Thread(target=_worker, daemon=True)
        self.worker_thread.start()

    def _inspect_blender_scene(self) -> None:
        from run_code import inspect_live_scene
        info = inspect_live_scene()
        if not info["connected"]:
            messagebox.showinfo("Blender Offline", info["error"], parent=self.root)
            return
        objs = info.get("objects") or []
        names = "\n".join(f"• {o.get('name')} ({o.get('type')})" for o in objs[:40]) or "(empty scene)"
        self._append_chat(f"✦ Live Blender 5.2 Scene ({len(objs)} objects):\n{names}\n", "success")

    def _submit_blender(self) -> None:
        typed = self._get_prompt_text()
        attached = self.attached_file
        if not typed and not attached:
            messagebox.showwarning("Empty Prompt", "Type a prompt or attach a file for Blender 5.2.")
            return
        payload = self._prepare_attachment_payload(
            typed, attached,
            {
                "image": "Build a 3D Blender scene matching this reference image.",
                "audio": "Build a 3D Blender scene following these spoken instructions.",
                "pdf": "Build a 3D Blender scene based on this PDF specification.",
                "text": "Build or update a 3D Blender scene based on this file.",
            },
        )
        if payload is None:
            return
        display_msg, prompt_body, image_arg, audio_arg = payload
        self._append_user_turn("You  (Blender 5.2)", display_msg, copy_payload=prompt_body)
        self._clear_prompt_input()
        self.clear_attachment()
        get_engine().unload()

        fd, tmp_prompt = tempfile.mkstemp(prefix="blender_prompt_", suffix=".txt")
        os.close(fd)
        with open(tmp_prompt, "w", encoding="utf-8") as f:
            f.write(prompt_body)
        self._temp_files.append(tmp_prompt)

        cmd = [
            PYTHON_EXE, os.path.join(TOOLS_DIR, "run_code.py"),
            "--prompt-file", tmp_prompt,
            "--max-retries", str(int(self.settings.get("blender_max_retries") or 2)),
        ]
        bl_m = self.blender_model_var.get().strip()
        if bl_m and not bl_m.startswith("Auto"):
            cmd.extend(["--model", bl_m])
        if image_arg:
            cmd.extend(["--image", image_arg])
        if audio_arg:
            cmd.extend(["--audio", audio_arg])
        self._run_async("Blender 5.2 Builder", [cmd])

    def _submit_draw(self) -> None:
        model = find_sd_model(self.sd_model_var.get())
        if not model:
            messagebox.showwarning("No 2D Model", "Place a .safetensors model in C:\\AI_Toolkit\\models\\sd first.")
            return
        raw = self._get_prompt_text()
        init_img = self.attached_file if (self.attached_file and os.path.splitext(self.attached_file)[1].lower() in IMAGE_EXTS) else ""
        if not raw:
            messagebox.showwarning("Empty Prompt", "Describe the 2D art, texture, or Img2Img edit.")
            return

        # Free Arc A580 8GB VRAM before launching sd-cli Vulkan!
        get_engine().unload()

        clean_prompt = " ".join(raw.split())
        res_parts = (self.draw_res_var.get() or "512x512").split("x")
        w, h = res_parts[0], res_parts[1] if len(res_parts) > 1 else "512"
        self._append_user_turn("You  (Img2Img)" if init_img else "You  (2D Art)", raw)
        self._clear_prompt_input()
        self.clear_attachment()

        os.makedirs(self.current_project_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_png = os.path.join(self.current_project_dir, f"ai_draw_{ts}.png")
        cmd = [
            SD_CLI_EXE, "-m", model, "-p", clean_prompt,
            "-W", w, "-H", h, "--steps", str(int(self.draw_steps_var.get())),
            "--cfg-scale", str(float(self.draw_cfg_var.get())),
            "--type", "f16",
            "--backend", "diffusion=Vulkan0,te=Vulkan0,vae=Vulkan0",
            "--params-backend", "diffusion=Vulkan0,te=Vulkan0,vae=Vulkan0",
            "--disable-segmented-compute", "--eager-load", "--flash-attn", "off,diffusion=on", "--vae-tiling",
            "-o", out_png,
        ]
        neg = self.draw_neg_var.get().strip()
        if neg:
            cmd.extend(["-n", neg])
        if init_img:
            cmd.extend(["-i", init_img, "--strength", f"{float(self.draw_strength_var.get()):.2f}"])

        cmds = [cmd]
        final_img = out_png
        if self.auto_upscale_var.get() and os.path.exists(REALESRGAN_EXE):
            up_png = os.path.join(self.current_project_dir, f"ai_draw_{ts}_4x.png")
            cmds.append([REALESRGAN_EXE, "-i", out_png, "-o", up_png, "-n", "realesrgan-x4plus"])
            final_img = up_png

        def _after(code: int, _lines: list[str]) -> None:
            if code == 0:
                target = final_img if os.path.exists(final_img) else out_png
                self._embed_image_in_chat(target)

        self._run_async(f"2D Art ({os.path.basename(model)} · Vulkan0)", cmds, on_done=_after)

    def _transcribe_audio_ui(self) -> None:
        audio = self.attached_file
        if not audio or os.path.splitext(audio)[1].lower() not in AUDIO_EXTS:
            audio = filedialog.askopenfilename(
                title="Select Audio File for Offline Transcription (STT)",
                initialdir=self.current_project_dir,
                filetypes=[("Audio Files", "*.wav;*.mp3;*.ogg;*.flac;*.m4a")],
            )
        if not audio:
            return
        self._append_user_turn("You  (Audio STT)", f"Transcribe audio: {os.path.basename(audio)}", copy_payload=audio)
        self.clear_attachment()
        get_engine().unload()
        cmd = [PYTHON_EXE, os.path.join(TOOLS_DIR, "run_stt.py"), audio, "--task", "transcribe"]
        self._run_async("Offline Speech-to-Text", [cmd])

    def _generate_story_and_narrate(self) -> None:
        topic = self._get_prompt_text()
        if not topic:
            messagebox.showwarning("Empty Topic", "Enter a story idea (in Bangla or English) first, then click AI Story + Narrate.")
            return
        self._append_user_turn("You  (AI Story + Narrate)", topic)
        self._clear_prompt_input()
        self._set_running_ui(True, "Writing story with local LLM...")

        def _worker() -> None:
            try:
                route = select_model_for_turn(task_type="creative", routing_mode="auto")
                m = route.get("model")
                if not m:
                    raise RuntimeError("No local LLM installed.")
                has_bn = bool(re.search(r"[\u0980-\u09FF]", topic)) or "bangla" in topic.lower() or "bengali" in topic.lower()
                sys_p = (
                    "Write a vivid, atmospheric story purely in Bengali script without English intro or notes."
                    if has_bn else
                    "Write a vivid, engaging short story directly without meta commentary."
                )
                story = ""
                for ev in get_engine().stream_chat(
                    m["install_path"],
                    [{"role": "system", "content": sys_p}, {"role": "user", "content": topic}],
                    ctx_size=4096, max_tokens=1024, temperature=0.8,
                    gpu_layers=0 if self.cpu_only_var.get() else 99,
                    threads=int(self.settings.get("cpu_threads") or 6),
                ):
                    if ev["type"] == "done":
                        story = ev.get("text") or ""

                def _next() -> None:
                    self._set_running_ui(False, "Ready")
                    if story:
                        self._emit_direct_assistant_message(f"Story ({m['name']})", story, "")
                        self._submit_voice(override_text=story)

                self.root.after(0, _next)
            except Exception as exc:
                self.root.after(0, lambda e=exc: (self._set_running_ui(False, "Error"), self._append_chat(f"[Error] {e}\n", "error")))

        self.worker_thread = threading.Thread(target=_worker, daemon=True)
        self.worker_thread.start()

    def _submit_voice(self, override_text: str | None = None) -> None:
        if override_text is None and self.attached_file and os.path.splitext(self.attached_file)[1].lower() in AUDIO_EXTS:
            self._transcribe_audio_ui()
            return
        text = override_text if override_text is not None else self._get_prompt_text()
        if not text and self.attached_file and os.path.exists(self.attached_file):
            with open(self.attached_file, "r", encoding="utf-8-sig", errors="replace") as f:
                text = f.read().strip()
        if not text:
            messagebox.showwarning("Empty Dialogue", "Paste a story or dialogue, or drop a .txt/.md script first.")
            return
        preview_txt = text if len(text) <= 220 else f"{text[:220]}... ({len(text)} chars total)"
        voice = self.voice_preset_var.get()

        fd, tmp_txt = tempfile.mkstemp(prefix="voice_script_", suffix=".txt")
        os.close(fd)
        with open(tmp_txt, "w", encoding="utf-8") as f:
            f.write(text)
        self._temp_files.append(tmp_txt)
        if override_text is None:
            self._clear_prompt_input()
        self.clear_attachment()

        has_bangla = bool(re.search(r"[\u0980-\u09FF]", text))
        has_hindi = bool(re.search(r"[\u0900-\u097F]", text))
        has_arabic = bool(re.search(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]", text))
        if has_arabic and not has_bangla and voice.startswith("Storyteller"):
            voice = "ar_espeak"
        elif has_bangla and not voice.startswith("Storyteller"):
            voice = "Storyteller (Dynamic)"
        elif has_hindi and not voice.startswith("Storyteller") and not voice.startswith(("hf_", "hm_")):
            voice = "hf_alpha"

        if voice.startswith("Storyteller"):
            narrator = self.story_narrator_var.get()
            spd = f"{float(self.voice_speed_var.get()):.2f}"
            self._append_user_turn(f"You  ({voice} · {narrator} @ {spd}x)", preview_txt, copy_payload=text)
            cmd = [PYTHON_EXE, os.path.join(TOOLS_DIR, "run_story_voice.py"), "--file", tmp_txt, "--mood", voice, "--narrator", narrator, "--speed", spd]
            self._run_async(f"Story Narrator ({voice} · {narrator})", [cmd])
            return

        self._append_user_turn(f"You  (Voice: {voice} @ {self.voice_speed_var.get():.2f}x)", preview_txt, copy_payload=text)
        cmd = [
            PYTHON_EXE, os.path.join(TOOLS_DIR, "run_voice.py"),
            "--file", tmp_txt, "--voice", "af_heart" if voice == "ar_espeak" else voice,
            "--speed", f"{float(self.voice_speed_var.get()):.2f}",
        ]
        self._run_async("Voice Studio", [cmd])

    def _submit_music(self) -> None:
        prompt = self._get_prompt_text()
        style = self.music_style_var.get()
        lyrics = self.music_lyrics_var.get().strip()
        if not prompt and not lyrics:
            prompt = style
        self._append_user_turn(f"You  (Music: {style} · {self.music_dur_var.get()}s @ {self.music_bpm_var.get()} BPM)", prompt or lyrics)
        self._clear_prompt_input()
        cmd = [
            PYTHON_EXE, os.path.join(TOOLS_DIR, "run_music.py"),
            prompt, "--style", style, "--duration", str(int(self.music_dur_var.get())),
            "--bpm", str(int(self.music_bpm_var.get())),
        ]
        if lyrics:
            cmd.extend(["--lyrics", lyrics])
        self._run_async(f"Music Studio ({style})", [cmd])

    def _submit_image3d(self) -> None:
        img = self.attached_file
        if not img or not os.path.exists(img):
            self.on_attach()
            img = self.attached_file
        if not img or not os.path.exists(img):
            return
        ok, reason = validate_file_for_mode("image3d", img)
        if not ok:
            self._refuse_file(img, reason, show_dialog=True)
            return
        op = self.image_op_var.get()
        bat = {"4K Upscale (Real-ESRGAN)": "ai-upscale.bat", "Remove Background (rembg)": "ai-cutout.bat", "Picture to Depth Relief (.obj)": "ai-3d.bat"}.get(op, "ai-upscale.bat")
        self._append_user_turn(f"You  ({op})", f"Input image: {img}", copy_payload=img)
        self._clear_prompt_input()
        self.clear_attachment()
        cmd = ["cmd", "/c", os.path.join(BIN_DIR, bat), img]

        def _after(code: int, lines: list[str]) -> None:
            if code == 0:
                for line in reversed(lines):
                    m = re.search(r"([A-Za-z]:\\[^\"'\r\n]+\.(?:png|jpg|jpeg|webp))", line, re.IGNORECASE)
                    if m and os.path.exists(m.group(1)):
                        self._embed_image_in_chat(m.group(1))
                        break

        self._run_async(op, [cmd], on_done=_after)

    def on_download_heretic(self) -> None:
        if os.path.exists(HERETIC_PATH):
            messagebox.showinfo("Ready", f"Gemma 4 E4B Heretic is installed:\n{HERETIC_PATH}")
            return
        if self.worker_thread and self.worker_thread.is_alive():
            messagebox.showinfo("Busy", "Wait for current task to finish.")
            return
        if not messagebox.askyesno("Download Model", f"Download gemma-4-E4B-it-heretic.Q4_K_M.gguf (~4.97 GB)?"):
            return
        self._append_user_turn("You  (Download Gemma 4 E4B Heretic)", "Download / resume gemma-4-E4B-it-heretic.Q4_K_M.gguf (~4.97 GB)")
        cmd = ["cmd", "/c", os.path.join(BIN_DIR, "ai-fast-dl.bat"), HERETIC_URL, HERETIC_PATH, "--workers", "16", "--chunk-mb", "2.0"]
        self._run_async(
            "Download Gemma 4 E4B Heretic",
            [cmd],
            on_done=lambda code, _lines: self._on_models_changed(os.path.basename(HERETIC_PATH)) if code == 0 else None,
        )

    def _run_async(self, title: str, commands: list[list[str]], on_done=None) -> None:
        self._append_chat(f"✦  {title}\n", "ai_label")
        self._set_running_ui(True, f"Running: {title}...")
        env = os.environ.copy()
        env["AI_OUTPUT_DIR"] = self.current_project_dir
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"

        def _worker() -> None:
            exit_code = 0
            all_lines: list[str] = []
            try:
                for cmd in commands:
                    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    self.active_proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace", env=env, creationflags=creationflags,
                    )
                    if self.active_proc.stdout is not None:
                        for raw_line in self.active_proc.stdout:
                            line = raw_line.rstrip("\r\n")
                            all_lines.append(line)
                            if not line.strip():
                                continue
                            tag = "success" if line.startswith("Saved ") or "live!" in line else "ai_log"
                            self.root.after(0, lambda l=line, t=tag: self._append_chat(l + "\n", t))
                    exit_code = self.active_proc.wait()
                    self.active_proc = None
                    if exit_code != 0:
                        break
            except Exception as exc:
                exit_code = 1
                self.root.after(0, lambda e=exc: self._append_chat(f"[Error] {e}\n", "error"))
            finally:
                self.active_proc = None

                def _finish() -> None:
                    self._cleanup_temps()
                    self._set_running_ui(False, "Ready" if exit_code == 0 else f"Stopped / Failed (exit {exit_code})")
                    if exit_code != 0:
                        self._append_chat(f"[Finished with exit code {exit_code}]\n", "error")
                    if on_done:
                        on_done(exit_code, all_lines)
                    copy_body = "\n".join(all_lines).strip()
                    if copy_body:
                        self._add_turn_actions(copy_body, is_user=False)
                        self._full_transcript.append((title, copy_body))
                    self.refresh_status()

                self.root.after(0, _finish)

        self.worker_thread = threading.Thread(target=_worker, daemon=True)
        self.worker_thread.start()

    def _cleanup_temps(self) -> None:
        for p in self._temp_files:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
        self._temp_files.clear()

    def _on_close(self) -> None:
        self.cancel_event.set()
        try:
            if self.active_proc is not None:
                self.active_proc.terminate()
        except Exception:
            pass
        try:
            get_engine().unload()
        except Exception:
            pass
        self.chat_history.clear()
        self._full_transcript.clear()
        self._chat_images.clear()
        self._cleanup_temps()
        try:
            import web_search
            web_search.clear_cache()
        except Exception:
            pass
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    AIToolkitGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
