"""
ui.py — CustomTkinter UI for configured mass media uploading.
"""

import asyncio
import os
import threading
from tkinter import filedialog, messagebox

import customtkinter as ctk
from dotenv import load_dotenv, set_key

from uploader import run_upload
from queue_builder import build_unique_queue, pad_queue_to_target
from utils import save_queue, load_queue, clear_queue, load_resume_state

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

class BulkUploaderApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Telegram Bulk Media Uploader")
        self.geometry("750x850")

        self.env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env")
        load_dotenv(self.env_path)

        # Threading
        self._upload_thread = None
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._queue_data = None
        self._source_dir = ""

        # Layout
        self.grid_rowconfigure(2, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._build_auth_frame()
        self._build_config_frame()
        self._build_console()
        self._build_controls()

        self._check_resume_queue()

    def _build_auth_frame(self):
        frame = ctk.CTkFrame(self)
        frame.grid(row=0, column=0, padx=20, pady=(20, 10), sticky="ew")

        ctk.CTkLabel(frame, text="Telegram API Credentials", font=("", 14, "bold")).pack(pady=(10, 5))

        creds = ctk.CTkFrame(frame, fg_color="transparent")
        creds.pack(fill="x", padx=10, pady=5)

        ctk.CTkLabel(creds, text="API ID:").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.api_id_var = ctk.StringVar(value=os.getenv("API_ID", ""))
        ctk.CTkEntry(creds, textvariable=self.api_id_var, width=150).grid(row=0, column=1, sticky="w")

        ctk.CTkLabel(creds, text="API Hash:").grid(row=0, column=2, sticky="w", padx=(20, 10))
        self.api_hash_var = ctk.StringVar(value=os.getenv("API_HASH", ""))
        ctk.CTkEntry(creds, textvariable=self.api_hash_var, width=250).grid(row=0, column=3, sticky="w")

    def _build_config_frame(self):
        frame = ctk.CTkFrame(self)
        frame.grid(row=1, column=0, padx=20, pady=10, sticky="ew")
        frame.columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Upload Configuration", font=("", 14, "bold")).grid(
            row=0, column=0, columnspan=3, pady=(10, 5)
        )

        ctk.CTkLabel(frame, text="Source Folder:").grid(row=1, column=0, sticky="w", padx=10, pady=5)
        self.folder_var = ctk.StringVar(value="")
        ctk.CTkEntry(frame, textvariable=self.folder_var, state="readonly").grid(
            row=1, column=1, sticky="ew", padx=10, pady=5
        )
        ctk.CTkButton(frame, text="Browse", width=80, command=self._browse_folder).grid(
            row=1, column=2, padx=10, pady=5
        )

        ctk.CTkLabel(frame, text="Target Channel:").grid(row=2, column=0, sticky="w", padx=10, pady=5)
        self.target_var = ctk.StringVar()
        ctk.CTkEntry(frame, textvariable=self.target_var, placeholder_text="Username or Chat ID").grid(
            row=2, column=1, columnspan=2, sticky="ew", padx=10, pady=5
        )

        ctk.CTkLabel(frame, text="Pad to Total Size:").grid(row=3, column=0, sticky="w", padx=10, pady=5)
        self.target_count_var = ctk.StringVar(value="25000")
        ctk.CTkEntry(frame, textvariable=self.target_count_var, width=150).grid(
            row=3, column=1, sticky="w", padx=10, pady=5
        )

        self.prep_btn = ctk.CTkButton(
            frame, text="1. Build Queue", fg_color="#F39C12", hover_color="#D68910", command=self._start_queue_build
        )
        self.prep_btn.grid(row=4, column=0, columnspan=3, pady=(15, 10))

    def _build_console(self):
        frame = ctk.CTkFrame(self)
        frame.grid(row=2, column=0, padx=20, pady=10, sticky="nsew")
        frame.rowconfigure(1, weight=1)
        frame.columnconfigure(0, weight=1)

        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=10, pady=5)
        
        self.prog_label = ctk.CTkLabel(header, text="Ready | ETA: --")
        self.prog_label.pack(side="left")

        self.prog_bar = ctk.CTkProgressBar(frame)
        self.prog_bar.set(0)
        self.prog_bar.grid(row=1, column=0, sticky="n", padx=10, pady=5)

        self.log_box = ctk.CTkTextbox(frame, state="disabled", font=("Consolas", 12))
        self.log_box.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))

    def _build_controls(self):
        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.grid(row=3, column=0, padx=20, pady=(0, 20), sticky="ew")
        frame.columnconfigure((0,1,2,3), weight=1)

        self.start_btn = ctk.CTkButton(
            frame, text="2. Start Upload", fg_color="#27AE60", hover_color="#229954", command=self._start_upload, state="disabled"
        )
        self.start_btn.grid(row=0, column=0, padx=5)

        self.pause_btn = ctk.CTkButton(
            frame, text="⏸ Pause", command=self._toggle_pause, state="disabled"
        )
        self.pause_btn.grid(row=0, column=1, padx=5)

        self.stop_btn = ctk.CTkButton(
            frame, text="⏹ Stop", fg_color="#C0392B", hover_color="#922B21", command=self._stop_upload, state="disabled"
        )
        self.stop_btn.grid(row=0, column=2, padx=5)
        
        ctk.CTkButton(
            frame, text="🔄 Reset State", fg_color="#7F8C8D", hover_color="#616A6B", command=self._reset_state
        ).grid(row=0, column=3, padx=5)

    def _browse_folder(self):
        folder = filedialog.askdirectory(title="Select Media Folder")
        if folder:
            self.folder_var.set(folder)

    def _log(self, text: str):
        def _update():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", text + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(0, _update)

    def _save_creds(self):
        set_key(self.env_path, "API_ID", self.api_id_var.get())
        set_key(self.env_path, "API_HASH", self.api_hash_var.get())

    def _check_resume_queue(self):
        existing = load_queue()
        if existing:
            self._queue_data = existing
            self._log(f"📌 Found existing padded queue ({len(existing)} units). Ready to resume.")
            self.prep_btn.configure(text="✅ Queue Ready", fg_color="#27AE60", state="disabled")
            self.start_btn.configure(state="normal")

    def _reset_state(self):
        if messagebox.askyesno("Reset", "This deletes the current upload queue and progress. Continue?"):
            clear_queue()
            self._queue_data = None
            self.prep_btn.configure(text="1. Build Queue", fg_color="#F39C12", state="normal")
            self.start_btn.configure(state="disabled")
            self.prog_bar.set(0)
            self.prog_label.configure(text="Ready | ETA: --")
            self._log("🗑 Queue and progress wiped. Select folder and Build Queue again.")

    # ==========================
    # QUEUE BUILDER
    # ==========================
    def _start_queue_build(self):
        if not self.folder_var.get():
            messagebox.showerror("Error", "Select a source folder first.")
            return
        try:
            target = int(self.target_count_var.get().strip())
        except ValueError:
            messagebox.showerror("Error", "Pad count must be a number.")
            return

        self._source_dir = self.folder_var.get()
        self.prep_btn.configure(state="disabled", text="Building...")
        
        threading.Thread(target=self._run_queue_build_sync, args=(target,), daemon=True).start()

    def _run_queue_build_sync(self, target_count):
        self._log("\n⚙ Analyzing media files...")
        
        # We need a logger that pipes to the UI
        import logging
        logger = logging.getLogger("QueueTemp")
        logger.setLevel(logging.INFO)
        for h in logger.handlers: logger.removeHandler(h)
        from utils import _UILogHandler
        h = _UILogHandler(self._log)
        h.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(h)

        unique_queue = build_unique_queue(self._source_dir, logger)
        if not unique_queue:
            self.after(0, lambda: self.prep_btn.configure(state="normal", text="1. Build Queue"))
            return

        final_queue = pad_queue_to_target(unique_queue, target_count, logger)
        
        self._queue_data = final_queue
        save_queue(final_queue)

        self.after(0, self._on_queue_built)

    def _on_queue_built(self):
        self._log("✅ Queue locked and saved to disk.")
        self.prep_btn.configure(text="✅ Queue Ready", fg_color="#27AE60", state="disabled")
        self.start_btn.configure(state="normal")

    # ==========================
    # UPLOAD ENGINE
    # ==========================
    def _start_upload(self):
        self._save_creds()
        self._stop_event.clear()
        self._pause_event.clear()

        self.start_btn.configure(state="disabled")
        self.pause_btn.configure(state="normal", text="⏸ Pause")
        self.stop_btn.configure(state="normal")

        args = (
            int(self.api_id_var.get()),
            self.api_hash_var.get(),
            self.target_var.get(),
            self._source_dir,
            int(self.target_count_var.get()),
            self._queue_data,
            self._stop_event,
            self._pause_event,
            lambda: 0.5, # delay
            self._update_progress,
            self._log,
        )

        self._upload_thread = threading.Thread(target=self._run_async_loop, args=args, daemon=True)
        self._upload_thread.start()

    def _run_async_loop(self, *args):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run_upload(*args))
        finally:
            loop.close()
            self.after(0, self._on_upload_stopped)

    def _toggle_pause(self):
        if self._pause_event.is_set():
            self._pause_event.clear()
            self.pause_btn.configure(text="⏸ Pause")
        else:
            self._pause_event.set()
            self.pause_btn.configure(text="▶ Resume")

    def _stop_upload(self):
        self._stop_event.set()
        self.stop_btn.configure(state="disabled", text="Stopping...")

    def _on_upload_stopped(self):
        self.start_btn.configure(state="normal")
        self.pause_btn.configure(state="disabled", text="⏸ Pause")
        self.stop_btn.configure(state="disabled", text="⏹ Stop")

    def _update_progress(self, uploaded_idx, total_idx, percent, eta):
        # Must schedule GUI updates on main thread
        def _update():
            self.prog_bar.set(percent / 100)
            self.prog_label.configure(text=f"Uploaded {uploaded_idx}/{total_idx} | {percent:.1f}% | ETA: {eta}")
        self.after(0, _update)

if __name__ == "__main__":
    app = BulkUploaderApp()
    app.mainloop()
