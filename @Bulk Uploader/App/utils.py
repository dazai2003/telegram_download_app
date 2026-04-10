"""
utils.py — Logging, formatting, and JSON state management for the Bulk Uploader.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable, Optional

# File paths (relative to App/ directory)
RESUME_FILE = "upload_state.json"
QUEUE_FILE = "queue.json"
LOG_FILE = "uploader.log"

def setup_logger(ui_callback: Optional[Callable[[str], None]] = None) -> logging.Logger:
    logger = logging.getLogger("BulkUploader")
    logger.setLevel(logging.DEBUG)
    if logger.handlers:
        logger.handlers.clear()

    fmt = logging.Formatter("[%(asctime)s] %(message)s", datefmt="%H:%M:%S")
    
    fh = logging.FileHandler(LOG_FILE, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    if ui_callback:
        uh = _UILogHandler(ui_callback)
        uh.setLevel(logging.INFO)
        uh.setFormatter(fmt)
        logger.addHandler(uh)

    return logger

class _UILogHandler(logging.Handler):
    def __init__(self, callback: Callable[[str], None]):
        super().__init__()
        self.callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.callback(self.format(record))
        except Exception:
            self.handleError(record)

def save_queue(queue_data: list) -> None:
    """Save the mathematically padded upload queue to disk so it survives restarts."""
    with open(QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue_data, f, indent=2)

def load_queue() -> Optional[list]:
    """Load the pre-computed upload queue."""
    if os.path.exists(QUEUE_FILE):
        try:
            with open(QUEUE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return None

def clear_queue() -> None:
    """Delete the current queue and state files to start fresh."""
    for f in (QUEUE_FILE, RESUME_FILE):
        if os.path.exists(f):
            os.remove(f)

def save_resume_state(last_uploaded_index: int, total_items: int) -> None:
    """Save index of the last successfully uploaded item in the queue."""
    data = {
        "last_index": last_uploaded_index,
        "total_items": total_items,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S")
    }
    with open(RESUME_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def load_resume_state() -> int:
    """Return the index of the last uploaded item, or -1 if starting fresh."""
    if os.path.exists(RESUME_FILE):
        try:
            with open(RESUME_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("last_index", -1)
        except Exception:
            pass
    return -1

def format_eta(seconds: float) -> str:
    if seconds < 0: return "calculating…"
    seconds = int(seconds)
    if seconds < 60: return f"{seconds}s"
    elif seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}m {s}s"
    else:
        h, rem = divmod(seconds, 3600)
        m, _ = divmod(rem, 60)
        return f"{h}h {m}m"

def format_size(size_bytes: int) -> str:
    if size_bytes < 1024: return f"{size_bytes} B"
    elif size_bytes < 1024 ** 2: return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 ** 3: return f"{size_bytes / (1024 ** 2):.1f} MB"
    else: return f"{size_bytes / (1024 ** 3):.2f} GB"
