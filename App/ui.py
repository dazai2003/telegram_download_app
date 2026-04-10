"""
ui.py — CustomTkinter GUI for the Telegram Media Downloader.

Dark-mode interface with credentials, channel config, progress tracking,
and controls for multi-day download operations.
"""

import asyncio
import os
import threading
from typing import Optional

import customtkinter as ctk
from dotenv import load_dotenv

from downloader import run_download
from utils import format_size

# Load .env for API credentials
load_dotenv()


class App(ctk.CTk):
    """
    Main application window for the Telegram Media Downloader.
    """

    WIDTH = 720
    HEIGHT = 880

    def __init__(self):
        super().__init__()

        # ── Window setup ──────────────────────────────────────────────
        self.title("Telegram Media Downloader")
        self.geometry(f"{self.WIDTH}x{self.HEIGHT}")
        self.minsize(580, 650)
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # ── Internal state ────────────────────────────────────────────
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None

        # Download data folder (relative to project root)
        self._download_base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "Download Data",
        )

        # ── Scrollable container ─────────────────────────────────────
        self._outer = ctk.CTkScrollableFrame(self, corner_radius=0)
        self._outer.pack(fill="both", expand=True)

        # ── Build UI sections ─────────────────────────────────────────
        self._build_title()
        self._build_credentials()
        self._build_channel()
        self._build_options()
        self._build_controls()
        self._build_stats()
        self._build_log()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ==================================================================
    # UI BUILDERS
    # ==================================================================

    def _build_title(self):
        ctk.CTkLabel(
            self._outer,
            text="📥  Telegram Media Downloader",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).pack(pady=(18, 2))
        ctk.CTkLabel(
            self._outer,
            text="Download photos & videos from restricted channels",
            font=ctk.CTkFont(size=13),
            text_color="gray",
        ).pack(pady=(0, 10))

    def _build_credentials(self):
        frame = ctk.CTkFrame(self._outer, corner_radius=12)
        frame.pack(padx=16, pady=(4, 5), fill="x")

        ctk.CTkLabel(
            frame, text="🔑  API Credentials",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 4))

        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(padx=14, pady=(0, 10), fill="x")
        row.columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(row, text="API ID").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.api_id_entry = ctk.CTkEntry(row, placeholder_text="e.g. 12345678")
        self.api_id_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))

        ctk.CTkLabel(row, text="API Hash").grid(row=0, column=1, sticky="w")
        self.api_hash_entry = ctk.CTkEntry(
            row, placeholder_text="e.g. abcdef1234567890", show="•",
        )
        self.api_hash_entry.grid(row=1, column=1, sticky="ew")

        # Pre-fill from .env
        env_id = os.getenv("API_ID", "")
        env_hash = os.getenv("API_HASH", "")
        if env_id:
            self.api_id_entry.insert(0, env_id)
        if env_hash:
            self.api_hash_entry.insert(0, env_hash)

    def _build_channel(self):
        frame = ctk.CTkFrame(self._outer, corner_radius=12)
        frame.pack(padx=16, pady=(4, 5), fill="x")

        ctk.CTkLabel(
            frame, text="📡  Source Channel",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 4))

        inner = ctk.CTkFrame(frame, fg_color="transparent")
        inner.pack(padx=14, pady=(0, 10), fill="x")
        inner.columnconfigure(0, weight=1)

        ctk.CTkLabel(
            inner,
            text="Channel (@username or -100xxxxxxxxxx)",
            font=ctk.CTkFont(size=12),
            text_color="gray",
        ).grid(row=0, column=0, sticky="w")
        self.source_entry = ctk.CTkEntry(
            inner, placeholder_text="@channel or -100xxxxxxxxxx",
            height=36,
        )
        self.source_entry.grid(row=1, column=0, sticky="ew", pady=(2, 0))

    def _build_options(self):
        frame = ctk.CTkFrame(self._outer, corner_radius=12)
        frame.pack(padx=16, pady=(4, 5), fill="x")

        ctk.CTkLabel(
            frame, text="⚙️  Options",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 2))

        inner = ctk.CTkFrame(frame, fg_color="transparent")
        inner.pack(padx=14, pady=(0, 10), fill="x")
        inner.columnconfigure(1, weight=1)

        # Row 0: Delay slider
        ctk.CTkLabel(inner, text="Delay between downloads (s):").grid(
            row=0, column=0, sticky="w",
        )
        self.delay_label = ctk.CTkLabel(inner, text="0.5")
        self.delay_label.grid(row=0, column=2, padx=(8, 0))
        self.delay_slider = ctk.CTkSlider(
            inner, from_=0, to=5, number_of_steps=50,
            command=self._on_delay_change,
        )
        self.delay_slider.set(0.5)
        self.delay_slider.grid(row=0, column=1, sticky="ew", padx=8)

        # Row 1: Concurrent downloads slider
        ctk.CTkLabel(inner, text="Concurrent downloads:").grid(
            row=1, column=0, sticky="w", pady=(8, 0),
        )
        self.workers_label = ctk.CTkLabel(inner, text="2")
        self.workers_label.grid(row=1, column=2, padx=(8, 0), pady=(8, 0))
        self.workers_slider = ctk.CTkSlider(
            inner, from_=1, to=5, number_of_steps=4,
            command=self._on_workers_change,
        )
        self.workers_slider.set(2)
        self.workers_slider.grid(row=1, column=1, sticky="ew", padx=8, pady=(8, 0))

        # Row 2: Media type filter
        ctk.CTkLabel(inner, text="Download:").grid(
            row=2, column=0, sticky="w", pady=(10, 0),
        )
        self.media_filter_var = ctk.StringVar(value="both")
        filter_frame = ctk.CTkFrame(inner, fg_color="transparent")
        filter_frame.grid(row=2, column=1, columnspan=2, sticky="w", pady=(10, 0), padx=8)

        for text, val in [("📷 Photos Only", "photos"), ("🎬 Videos Only", "videos"), ("📷+🎬 Both", "both")]:
            ctk.CTkRadioButton(
                filter_frame, text=text, variable=self.media_filter_var, value=val,
            ).pack(side="left", padx=(0, 16))

        # Row 3: Dark mode toggle
        self.theme_var = ctk.BooleanVar(value=True)
        ctk.CTkSwitch(
            inner, text="Dark mode",
            variable=self.theme_var,
            command=self._on_theme_toggle,
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(10, 0))

    def _on_delay_change(self, value):
        self.delay_label.configure(text=f"{value:.1f}")

    def _on_workers_change(self, value):
        self.workers_label.configure(text=f"{int(value)}")

    def _on_theme_toggle(self):
        ctk.set_appearance_mode("dark" if self.theme_var.get() else "light")

    def _build_controls(self):
        frame = ctk.CTkFrame(self._outer, fg_color="transparent")
        frame.pack(padx=16, pady=(4, 5), fill="x")

        self.start_btn = ctk.CTkButton(
            frame,
            text="▶  Start Download",
            font=ctk.CTkFont(size=14, weight="bold"),
            height=42, corner_radius=10,
            command=self._on_start,
            fg_color="#1f8b4c", hover_color="#166f3b",
        )
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))

        self.pause_btn = ctk.CTkButton(
            frame,
            text="⏸  Pause",
            font=ctk.CTkFont(size=14, weight="bold"),
            height=42, corner_radius=10,
            command=self._on_pause,
            state="disabled",
            fg_color="#b45309", hover_color="#92400e",
        )
        self.pause_btn.pack(side="left", expand=True, fill="x", padx=(4, 4))

        self.stop_btn = ctk.CTkButton(
            frame,
            text="⏹  Stop",
            font=ctk.CTkFont(size=14, weight="bold"),
            height=42, corner_radius=10,
            command=self._on_stop,
            state="disabled",
            fg_color="#b91c1c", hover_color="#991b1b",
        )
        self.stop_btn.pack(side="right", expand=True, fill="x", padx=(4, 0))

    def _build_stats(self):
        frame = ctk.CTkFrame(self._outer, corner_radius=12)
        frame.pack(padx=16, pady=(4, 5), fill="x")

        ctk.CTkLabel(
            frame, text="📊  Progress",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self.progress_bar = ctk.CTkProgressBar(frame, height=14, corner_radius=6)
        self.progress_bar.set(0)
        self.progress_bar.pack(padx=14, fill="x")

        # Row 1: percent + count + ETA
        row1 = ctk.CTkFrame(frame, fg_color="transparent")
        row1.pack(padx=14, pady=(6, 2), fill="x")
        row1.columnconfigure((0, 1, 2), weight=1)

        self.percent_label = ctk.CTkLabel(row1, text="0 %", font=ctk.CTkFont(size=13))
        self.percent_label.grid(row=0, column=0, sticky="w")

        self.count_label = ctk.CTkLabel(row1, text="0 / 0 files", font=ctk.CTkFont(size=13))
        self.count_label.grid(row=0, column=1)

        self.eta_label = ctk.CTkLabel(row1, text="ETA: —", font=ctk.CTkFont(size=13))
        self.eta_label.grid(row=0, column=2, sticky="e")

        # Row 2: photos + videos + size + speed
        row2 = ctk.CTkFrame(frame, fg_color="transparent")
        row2.pack(padx=14, pady=(0, 4), fill="x")
        row2.columnconfigure((0, 1, 2, 3), weight=1)

        self.photos_label = ctk.CTkLabel(
            row2, text="📷 0", font=ctk.CTkFont(size=13),
            text_color="#60a5fa",
        )
        self.photos_label.grid(row=0, column=0, sticky="w")

        self.videos_label = ctk.CTkLabel(
            row2, text="🎬 0", font=ctk.CTkFont(size=13),
            text_color="#a78bfa",
        )
        self.videos_label.grid(row=0, column=1, sticky="w")

        self.size_label = ctk.CTkLabel(
            row2, text="💾 0 B", font=ctk.CTkFont(size=13),
            text_color="#34d399",
        )
        self.size_label.grid(row=0, column=2, sticky="e")

        self.speed_label = ctk.CTkLabel(
            row2, text="⚡ 0 B/s", font=ctk.CTkFont(size=13),
            text_color="#fbbf24",
        )
        self.speed_label.grid(row=0, column=3, sticky="e")

        # Row 3: errors
        self.errors_label = ctk.CTkLabel(
            frame, text="",
            font=ctk.CTkFont(size=12),
            text_color="#f87171",
        )
        self.errors_label.pack(padx=14, pady=(0, 2))

        # FloodWait countdown
        self.flood_label = ctk.CTkLabel(
            frame, text="",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#f59e0b",
        )
        self.flood_label.pack(padx=14, pady=(0, 8))

    def _build_log(self):
        frame = ctk.CTkFrame(self._outer, corner_radius=12)
        frame.pack(padx=16, pady=(4, 14), fill="x")

        ctk.CTkLabel(
            frame, text="📝  Log",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self.log_box = ctk.CTkTextbox(
            frame, height=300, corner_radius=8, state="disabled",
            font=ctk.CTkFont(family="Consolas", size=13),
            wrap="word",
        )
        self.log_box.pack(padx=14, pady=(0, 14), fill="x")

    # ==================================================================
    # ACTIONS
    # ==================================================================

    def _on_start(self):
        api_id = self.api_id_entry.get().strip()
        api_hash = self.api_hash_entry.get().strip()
        source = self.source_entry.get().strip()

        if not api_id or not api_hash:
            self._log("❌ Please enter both API ID and API Hash.")
            return
        if not source:
            self._log("❌ Please enter a source channel.")
            return
        try:
            api_id_int = int(api_id)
        except ValueError:
            self._log("❌ API ID must be a number.")
            return

        self._set_ui_state("running")
        self._stop_event.clear()
        self._pause_event.clear()
        self.progress_bar.set(0)
        self.percent_label.configure(text="0 %")
        self.count_label.configure(text="0 / 0 files")
        self.eta_label.configure(text="ETA: —")
        self.photos_label.configure(text="📷 0")
        self.videos_label.configure(text="🎬 0")
        self.size_label.configure(text="💾 0 B")
        self.speed_label.configure(text="⚡ 0 B/s")
        self.errors_label.configure(text="")
        self.flood_label.configure(text="")

        self._worker_thread = threading.Thread(
            target=self._run_download,
            args=(api_id_int, api_hash, source),
            daemon=True,
        )
        self._worker_thread.start()

    def _on_pause(self):
        if self._pause_event.is_set():
            self._pause_event.clear()
            self._set_ui_state("running")
            self._log("▶ Resuming download…")
        else:
            self._pause_event.set()
            self._set_ui_state("paused")
            self._log("⏸ Paused — click Resume to continue.")

    def _on_stop(self):
        self._stop_event.set()
        self._pause_event.clear()
        self._log("🛑 Stop requested — finishing current download…")
        self.stop_btn.configure(state="disabled")

    def _set_ui_state(self, state):
        if state == "idle":
            self.start_btn.configure(state="normal")
            self.pause_btn.configure(state="disabled", text="⏸  Pause")
            self.stop_btn.configure(state="disabled")
        elif state == "running":
            self.start_btn.configure(state="disabled")
            self.pause_btn.configure(state="normal", text="⏸  Pause")
            self.stop_btn.configure(state="normal")
        elif state == "paused":
            self.start_btn.configure(state="disabled")
            self.pause_btn.configure(state="normal", text="▶  Resume")
            self.stop_btn.configure(state="normal")

    # ==================================================================
    # WORKER
    # ==================================================================

    def _run_download(self, api_id, api_hash, source):
        try:
            asyncio.run(
                run_download(
                    api_id=api_id,
                    api_hash=api_hash,
                    source=source,
                    download_base=self._download_base,
                    media_filter=self.media_filter_var.get(),
                    stop_event=self._stop_event,
                    pause_event=self._pause_event,
                    get_delay=lambda: self.delay_slider.get(),
                    get_workers=lambda: int(self.workers_slider.get()),
                    progress_callback=self._update_progress,
                    floodwait_callback=self._update_floodwait,
                    log_callback=self._log,
                )
            )
        except Exception as e:
            self._log(f"❌ Error: {e}")
        finally:
            self.after(0, lambda: self._set_ui_state("idle"))

    # ==================================================================
    # UI HELPERS (thread-safe)
    # ==================================================================

    def _log(self, message):
        def _do():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", message + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(0, _do)

    def _update_progress(
        self, downloaded, total, percent, eta,
        photos, videos, total_bytes, speed, errors,
    ):
        def _do():
            self.progress_bar.set(percent / 100)
            self.percent_label.configure(text=f"{percent:.1f} %")
            self.count_label.configure(text=f"{downloaded} / {total} files")
            self.eta_label.configure(text=f"ETA: {eta}")
            self.photos_label.configure(text=f"📷 {photos}")
            self.videos_label.configure(text=f"🎬 {videos}")
            self.size_label.configure(text=f"💾 {format_size(total_bytes)}")
            self.speed_label.configure(text=f"⚡ {format_size(int(speed))}/s")
            if errors > 0:
                self.errors_label.configure(text=f"⚠ {errors} errors")
            else:
                self.errors_label.configure(text="")
        self.after(0, _do)

    def _update_floodwait(self, remaining, total_wait):
        def _do():
            if remaining > 0:
                self.flood_label.configure(
                    text=f"⏳ FloodWait: {remaining}s / {total_wait}s remaining"
                )
            else:
                self.flood_label.configure(text="")
        self.after(0, _do)

    def _on_close(self):
        self._stop_event.set()
        self._pause_event.clear()
        self.destroy()
