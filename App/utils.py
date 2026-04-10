"""
utils.py — Logging, resume state, and formatting helpers for the downloader.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# File paths (relative to App/ directory)
# ---------------------------------------------------------------------------
RESUME_FILE = "download_state.json"
LOG_FILE = "downloader.log"


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def setup_logger(
    ui_callback: Optional[Callable[[str], None]] = None,
) -> logging.Logger:
    """
    Logger that writes to file, console, and optionally a UI callback.
    """
    logger = logging.getLogger("TelegramDownloader")
    logger.setLevel(logging.DEBUG)

    if logger.handlers:
        logger.handlers.clear()

    fmt = logging.Formatter(
        "[%(asctime)s] %(levelname)s — %(message)s",
        datefmt="%H:%M:%S",
    )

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
    """Pipes formatted log lines to a GUI callback."""

    def __init__(self, callback: Callable[[str], None]):
        super().__init__()
        self.callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.callback(self.format(record))
        except Exception:
            self.handleError(record)


# ---------------------------------------------------------------------------
# Resume / checkpoint state
# ---------------------------------------------------------------------------
def save_resume_state(
    channel_id: str,
    last_message_id_photos: int,
    last_message_id_videos: int,
    stats: dict
) -> None:
    """
    Persist the last downloaded message ID + stats so we can resume later.
    Tracks photos and videos separately so switching filters doesn't skip files.
    """
    data = _load_resume_file()
    
    # Calculate a legacy fallback ID (minimum of the two)
    if last_message_id_photos == 0:
        legacy_id = last_message_id_videos
    elif last_message_id_videos == 0:
        legacy_id = last_message_id_photos
    else:
        legacy_id = min(last_message_id_photos, last_message_id_videos)

    data[str(channel_id)] = {
        "last_message_id": legacy_id,
        "last_message_id_photos": last_message_id_photos,
        "last_message_id_videos": last_message_id_videos,
        "photos_downloaded": stats.get("photos", 0),
        "videos_downloaded": stats.get("videos", 0),
        "total_bytes": stats.get("total_bytes", 0),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with open(RESUME_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_resume_state(channel_id: str) -> Optional[dict]:
    """
    Return the resume state dict for this channel, or None if no state exists.
    """
    data = _load_resume_file()
    return data.get(str(channel_id))


def clear_resume_state(channel_id: str) -> None:
    """Remove the resume checkpoint for a channel."""
    data = _load_resume_file()
    data.pop(str(channel_id), None)
    with open(RESUME_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _load_resume_file() -> dict:
    if os.path.exists(RESUME_FILE):
        try:
            with open(RESUME_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {}
    return {}


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------
def format_eta(seconds: float) -> str:
    """Convert seconds to '2m 35s' or '1h 12m' style."""
    if seconds < 0:
        return "calculating…"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    elif seconds < 3600:
        m, s = divmod(seconds, 60)
        return f"{m}m {s}s"
    else:
        h, remainder = divmod(seconds, 3600)
        m, _ = divmod(remainder, 60)
        return f"{h}h {m}m"


def format_size(size_bytes: int) -> str:
    """Convert bytes to human-readable string."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 ** 2:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 ** 3:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    else:
        return f"{size_bytes / (1024 ** 3):.2f} GB"
