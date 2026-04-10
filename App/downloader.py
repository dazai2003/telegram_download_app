"""
downloader.py — Efficient Pyrogram-based media downloader for restricted channels.

Built for long-running, unattended downloads of 30,000+ files:
  - Auto-reconnect on connection drops (unlimited retries)
  - Per-file retry with exponential backoff (3 attempts)
  - Fresh file_reference via get_messages() before each download
  - FloodWait auto-wait with countdown
  - Concurrent downloads via asyncio.Semaphore (configurable)
  - Checkpoint saved after EVERY file for safe resume
  - Smart sorting: photos → Images/, videos → Videos/
  - Duplicate skip via message-ID-based filenames
"""

import asyncio
import os
import sys
import time
import logging
import threading
from pathlib import Path
from typing import Callable, Optional

from pyrogram import Client
from pyrogram.errors import FloodWait
from pyrogram.enums import MessageMediaType, ChatType

from utils import (
    setup_logger,
    save_resume_state,
    load_resume_state,
    format_eta,
    format_size,
)

# Suppress noisy Pyrogram internals
for _name in ("pyrogram", "pyrogram.session", "pyrogram.client",
              "pyrogram.connection", "pyrogram.crypto"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)

# Media types we download
PHOTO_TYPES = {MessageMediaType.PHOTO}
VIDEO_TYPES = {MessageMediaType.VIDEO, MessageMediaType.VIDEO_NOTE}
ALL_MEDIA_TYPES = PHOTO_TYPES | VIDEO_TYPES

# Resilience constants
MAX_RETRIES = 3
RETRY_BASE_DELAY = 2
RECONNECT_DELAY = 5

# Photo extensions from Telegram are always JPEG
PHOTO_EXT = ".jpg"
# Video extension guessed from mime or default
DEFAULT_VIDEO_EXT = ".mp4"


def _get_video_ext(msg) -> str:
    """Extract file extension from video mime type or filename."""
    video = getattr(msg, "video", None) or getattr(msg, "video_note", None)
    if video:
        fname = getattr(video, "file_name", None)
        if fname and "." in fname:
            return os.path.splitext(fname)[1].lower()
        mime = getattr(video, "mime_type", "")
        if mime:
            ext_map = {
                "video/mp4": ".mp4",
                "video/x-matroska": ".mkv",
                "video/webm": ".webm",
                "video/quicktime": ".mov",
                "video/x-msvideo": ".avi",
            }
            return ext_map.get(mime, DEFAULT_VIDEO_EXT)
    return DEFAULT_VIDEO_EXT


def _get_file_size(msg) -> int:
    """Extract file size in bytes from a message."""
    for attr in ("photo", "video", "video_note"):
        media = getattr(msg, attr, None)
        if media:
            return getattr(media, "file_size", 0) or 0
    return 0


def _classify_media(msg) -> Optional[str]:
    """Classify message media as 'photo', 'video', or None."""
    if msg.media in PHOTO_TYPES:
        return "photo"
    elif msg.media in VIDEO_TYPES:
        return "video"
    return None


async def run_download(
    api_id: int,
    api_hash: str,
    source: str,
    download_base: str,
    media_filter: str = "both",
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
    get_delay: Optional[Callable[[], float]] = None,
    get_workers: Optional[Callable[[], int]] = None,
    progress_callback: Optional[Callable] = None,
    floodwait_callback: Optional[Callable[[int, int], None]] = None,
    log_callback: Optional[Callable[[str], None]] = None,
) -> None:
    """
    Connect to Telegram, scan source channel, download all photos/videos
    to local folders. Supports concurrent downloads for speed.
    """
    logger = setup_logger(log_callback)
    if get_delay is None:
        get_delay = lambda: 0.5
    if get_workers is None:
        get_workers = lambda: 2

    source_id = _parse_chat_id(source)
    images_dir = os.path.join(download_base, "Images")
    videos_dir = os.path.join(download_base, "Videos")
    os.makedirs(images_dir, exist_ok=True)
    os.makedirs(videos_dir, exist_ok=True)

    if media_filter == "photos":
        target_types = PHOTO_TYPES
    elif media_filter == "videos":
        target_types = VIDEO_TYPES
    else:
        target_types = ALL_MEDIA_TYPES

    app = Client(
        name="downloader_session",
        api_id=api_id,
        api_hash=api_hash,
        workdir=os.path.dirname(os.path.abspath(__file__)),
        no_updates=True
    )

    # Lock so only one worker handles reconnection at a time
    reconnect_lock = asyncio.Lock()

    async def _ensure_connected():
        """
        Reconnect if the connection dropped.
        Uses a lock so only one coroutine reconnects while others wait.
        """
        if app.is_connected:
            return
        async with reconnect_lock:
            # Double-check: another worker may have reconnected while we waited
            if app.is_connected:
                return
            for attempt in range(1, 100):
                try:
                    logger.info("🔄 Reconnecting to Telegram…")
                    try:
                        await app.stop()
                    except Exception:
                        pass
                    await asyncio.sleep(2)
                    await app.start()
                    logger.info("✓ Reconnected!")
                    # Small cooldown to let the connection stabilise
                    await asyncio.sleep(1)
                    return
                except Exception as e:
                    wait = min(RECONNECT_DELAY * attempt, 60)
                    logger.warning(f"⚠ Reconnect attempt {attempt} failed: {e}. Retrying in {wait}s…")
                    await asyncio.sleep(wait)

    # Shared mutable stats — protected by asyncio lock
    stats_lock = asyncio.Lock()
    stats = {"photos": 0, "videos": 0, "total_bytes": 0}
    counters = {"downloaded": 0, "errors": 0, "highest_msg_id": 0}

    try:
        logger.info("Connecting to Telegram…")
        await app.start()
        logger.info("✓ Connected!")

        # ── Load channels list ──────────────────────────────────────
        logger.info("Loading your chats…")
        channel_map = {}
        async for dialog in app.get_dialogs():
            chat = dialog.chat
            if chat.type in (ChatType.CHANNEL, ChatType.SUPERGROUP, ChatType.GROUP):
                channel_map[chat.id] = chat.title or str(chat.id)
        logger.info(f"✓ Found {len(channel_map)} groups/channels.")

        # ── Resolve source ──────────────────────────────────────────
        source_id = await _resolve_peer(app, source_id, source, channel_map, logger)
        if source_id is None:
            return

        # ── Scan message IDs (lightweight) ──────────────────────────
        logger.info("📡 Scanning channel for media… (this may take a moment for large channels)")
        all_media = []
        scan_count = 0
        async for msg in app.get_chat_history(source_id):
            if stop_event and stop_event.is_set():
                logger.info("⏹ Stopped during scan.")
                return
            scan_count += 1
            if scan_count % 5000 == 0:
                logger.info(f"   Scanned {scan_count} messages…")
            if msg.media and msg.media in target_types:
                category = _classify_media(msg)
                if category:
                    all_media.append((msg.id, category))

        all_media.reverse()
        logger.info(f"✓ Found {len(all_media)} media files in {scan_count} total messages.")

        # ── Check resume state & existing folders ──────────────────
        resume = load_resume_state(str(source_id))
        
        resume_id_photos = 0
        resume_id_videos = 0
        
        if resume:
            legacy_id = resume.get("last_message_id", 0)
            resume_id_photos = resume.get("last_message_id_photos", legacy_id)
            resume_id_videos = resume.get("last_message_id_videos", legacy_id)
            
            stats["photos"] = resume.get("photos_downloaded", 0)
            stats["videos"] = resume.get("videos_downloaded", 0)
            stats["total_bytes"] = resume.get("total_bytes", 0)

        counters["highest_msg_id_photos"] = resume_id_photos
        counters["highest_msg_id_videos"] = resume_id_videos

        existing_ids = _scan_existing_files(images_dir, videos_dir)
        before_count = len(all_media)
        
        # Filter all_media based on the category's resume ID AND physical file existence
        filtered_media = []
        for mid, cat in all_media:
            # Skip if physically on disk
            if mid in existing_ids:
                continue
            
            # Skip if checkpoint says we already passed it
            if cat == "photo" and mid <= resume_id_photos:
                continue
            elif cat == "video" and mid <= resume_id_videos:
                continue
                
            filtered_media.append((mid, cat))
        
        all_media = filtered_media
        skipped_count = before_count - len(all_media)
        
        # Log the duplicate and remaining counts
        if skipped_count > 0:
            logger.info(f"📌 Skipped {skipped_count} duplicate files (already downloaded or on disk).")
        logger.info(f"🎯 Total media queue without duplicates: {len(all_media)} files")

        total = len(all_media)
        if total == 0:
            logger.info("✅ Nothing to download — all caught up!")
            return

        workers = get_workers()
        logger.info(f"📥 Starting download of {total} files with {workers} concurrent workers…")
        start_time = time.time()

        # ── Concurrent download worker ──────────────────────────────
        semaphore = asyncio.Semaphore(workers)

        async def _download_one(msg_id, category):
            """Download a single file, guarded by the semaphore."""
            if stop_event and stop_event.is_set():
                return

            # Pause support (checked before acquiring semaphore)
            if pause_event and pause_event.is_set():
                logger.info("⏸ Paused — click Resume to continue.")
                while pause_event.is_set():
                    if stop_event and stop_event.is_set():
                        return
                    await asyncio.sleep(0.3)
                logger.info("▶ Resumed!")

            async with semaphore:
                if stop_event and stop_event.is_set():
                    return

                await _ensure_connected()

                success, file_size = await _download_with_retry(
                    app, msg_id, source_id, category,
                    images_dir, videos_dir,
                    logger, _ensure_connected, floodwait_callback,
                )

                async with stats_lock:
                    if success:
                        counters["downloaded"] += 1
                        stats["total_bytes"] += file_size
                        if category == "photo":
                            stats["photos"] += 1
                            if msg_id > counters["highest_msg_id_photos"]:
                                counters["highest_msg_id_photos"] = msg_id
                        else:
                            stats["videos"] += 1
                            if msg_id > counters["highest_msg_id_videos"]:
                                counters["highest_msg_id_videos"] = msg_id
                                
                        # Save checkpoint after every successful download
                        save_resume_state(
                            str(source_id),
                            counters["highest_msg_id_photos"],
                            counters["highest_msg_id_videos"],
                            stats
                        )
                    else:
                        counters["errors"] += 1

                    # Progress update
                    dl = counters["downloaded"]
                    errs = counters["errors"]
                    progress = (dl / total) * 100 if total > 0 else 0
                    elapsed = time.time() - start_time
                    avg_time = elapsed / dl if dl > 0 else 0
                    remaining = total - dl - errs
                    eta = format_eta(remaining * avg_time) if dl > 0 else "…"
                    speed = stats["total_bytes"] / elapsed if elapsed > 0 else 0

                    if dl % 10 == 0 or dl == total:
                        logger.info(
                            f"[{dl}/{total}] {progress:.1f}% | "
                            f"📷 {stats['photos']} 🎬 {stats['videos']} | "
                            f"💾 {format_size(stats['total_bytes'])} | "
                            f"⚡ {format_size(int(speed))}/s | "
                            f"ETA: {eta} | Errors: {errs}"
                        )

                    if progress_callback:
                        progress_callback(
                            dl, total, progress, eta,
                            stats["photos"], stats["videos"],
                            stats["total_bytes"], speed, errs,
                        )

                # Small delay between downloads to be kind to Telegram API
                delay = get_delay()
                if delay > 0:
                    await asyncio.sleep(delay)

        # ── Launch downloads in batches ─────────────────────────────
        # Process in chunks to keep memory bounded and allow pause/stop
        BATCH_CHUNK = 50  # submit 50 tasks at a time
        for batch_start in range(0, total, BATCH_CHUNK):
            if stop_event and stop_event.is_set():
                break

            chunk = all_media[batch_start : batch_start + BATCH_CHUNK]
            tasks = [_download_one(mid, cat) for mid, cat in chunk]
            await asyncio.gather(*tasks)

        # ── Summary ─────────────────────────────────────────────────
        elapsed_total = time.time() - start_time
        logger.info(
            f"\n{'=' * 50}\n"
            f"  ✅ DOWNLOAD COMPLETE\n"
            f"  Photos:     {stats['photos']}\n"
            f"  Videos:     {stats['videos']}\n"
            f"  Total size: {format_size(stats['total_bytes'])}\n"
            f"  Errors:     {counters['errors']}\n"
            f"  Time:       {format_eta(elapsed_total)}\n"
            f"{'=' * 50}"
        )

    except Exception as e:
        logger.error(f"❌ Fatal error: {e}")
    finally:
        try:
            if app.is_connected:
                await app.stop()
            logger.info("Disconnected.")
        except Exception:
            pass


# ======================================================================
# DOWNLOAD WITH RETRY
# ======================================================================

async def _download_with_retry(
    app, msg_id, source_id, category,
    images_dir, videos_dir,
    logger, ensure_connected, floodwait_callback,
) -> tuple:
    """
    Download a single media file with retry logic.
    Returns (success: bool, file_size: int).
    """
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            msg = await app.get_messages(source_id, msg_id)
            if not msg or not msg.media:
                return (False, 0)

            if category == "photo":
                ext = PHOTO_EXT
                out_dir = images_dir
            else:
                ext = _get_video_ext(msg)
                out_dir = videos_dir

            filename = f"{abs(source_id)}_{msg_id}{ext}"
            filepath = os.path.join(out_dir, filename)

            if os.path.exists(filepath):
                return (True, os.path.getsize(filepath))

            result = await app.download_media(
                msg,
                file_name=filepath,
            )

            if result and os.path.exists(filepath):
                file_size = os.path.getsize(filepath)
                label = "📷" if category == "photo" else "🎬"
                date_str = msg.date.strftime("%Y-%m-%d %H:%M:%S") if msg.date else "unknown date"
                logger.info(f"   {label} {filename} (posted {date_str}) — {format_size(file_size)} ✓")
                return (True, file_size)
            else:
                if attempt == MAX_RETRIES:
                    logger.warning(f"   ⚠ msg {msg_id} — download empty after {MAX_RETRIES} tries")
                    return (False, 0)

        except FloodWait as e:
            wait_time = e.value
            logger.warning(f"⏳ FloodWait — pausing {wait_time}s…")
            for remaining in range(wait_time, 0, -1):
                if floodwait_callback:
                    floodwait_callback(remaining, wait_time)
                await asyncio.sleep(1)
            if floodwait_callback:
                floodwait_callback(0, 0)

        except (ConnectionError, OSError) as e:
            logger.warning(f"   ⚠ Connection error on msg {msg_id}: {e}")
            await ensure_connected()

        except Exception as e:
            if attempt == MAX_RETRIES:
                logger.error(f"   ✗ msg {msg_id} failed after {MAX_RETRIES} tries: {e}")
                return (False, 0)
            wait = RETRY_BASE_DELAY * (2 ** (attempt - 1))
            logger.warning(f"   ⚠ msg {msg_id} attempt {attempt} failed, retry in {wait}s…")
            await asyncio.sleep(wait)

    return (False, 0)


# ======================================================================
# HELPERS
# ======================================================================

def _scan_existing_files(images_dir: str, videos_dir: str) -> set:
    """
    Scan download folders for already-downloaded files.
    Returns a set of message IDs that are already on disk.
    """
    existing = set()
    for folder in (images_dir, videos_dir):
        if not os.path.exists(folder):
            continue
        for fname in os.listdir(folder):
            name = os.path.splitext(fname)[0]
            parts = name.rsplit("_", 1)
            if len(parts) == 2:
                try:
                    existing.add(int(parts[1]))
                except ValueError:
                    pass
    return existing


async def _resolve_peer(app, peer_id, original_input, channel_map, logger):
    """Resolve a channel peer using multiple strategies."""
    for strategy_name, fn in [
        ("get_chat", lambda: app.get_chat(peer_id)),
        ("resolve_peer", lambda: app.resolve_peer(peer_id)),
    ]:
        try:
            result = await fn()
            title = getattr(result, "title", None) or peer_id
            logger.info(f"✓ Source resolved: {title}")
            return result.id if hasattr(result, "id") else peer_id
        except Exception:
            pass

    if isinstance(peer_id, int) and peer_id in channel_map:
        logger.info(f"✓ Source found: {channel_map[peer_id]} ({peer_id})")
        return peer_id

    logger.error(
        f"❌ Cannot resolve source '{original_input}'.\n"
        f"   📋 Your available channels/groups:"
    )
    for cid, title in sorted(channel_map.items(), key=lambda x: x[1].lower()):
        logger.info(f"      {cid}  →  {title}")
    logger.info(f"\n   💡 Copy the correct ID into the source field.")
    return None


def _parse_chat_id(chat_id: str):
    """Numeric strings become ints; usernames stay as strings."""
    chat_id = chat_id.strip()
    try:
        return int(chat_id)
    except ValueError:
        return chat_id
