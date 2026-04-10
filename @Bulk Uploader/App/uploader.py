"""
uploader.py — Fast, resilient Pyrogram uploader for massive bulk queues.
"""

import asyncio
import os
import time
import threading
from typing import Callable, Optional

from pyrogram import Client
from pyrogram.errors import FloodWait
from pyrogram.types import InputMediaPhoto, InputMediaVideo

from utils import (setup_logger, save_resume_state, load_resume_state, 
                   format_eta, format_size)
from queue_builder import build_unique_queue, pad_queue_to_target

# Suppress noisy Pyrogram interns
import logging
for _name in ("pyrogram", "pyrogram.session", "pyrogram.client", "pyrogram.connection"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)

MAX_RETRIES = 5
RETRY_BASE_DELAY = 3
RECONNECT_DELAY = 5

def _get_input_media(filepath: str):
    """Helper to wrap a file in the correct Pyrogram InputMedia object for albums."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext in [".jpg", ".jpeg", ".png"]:
        return InputMediaPhoto(filepath)
    else:
        return InputMediaVideo(filepath)

async def run_upload(
    api_id: int,
    api_hash: str,
    target_channel: str,
    source_dir: str,
    target_count: int,
    queue_data: list,
    stop_event: Optional[threading.Event] = None,
    pause_event: Optional[threading.Event] = None,
    get_delay: Optional[Callable[[], float]] = None,
    progress_callback: Optional[Callable] = None,
    log_callback: Optional[Callable[[str], None]] = None,
) -> None:
    logger = setup_logger(log_callback)
    if not get_delay:
        get_delay = lambda: 0.5

    app = Client(
        name="uploader_session",
        api_id=api_id,
        api_hash=api_hash,
        workdir=os.path.dirname(os.path.abspath(__file__)),
        no_updates=True
    )

    reconnect_lock = asyncio.Lock()

    async def _ensure_connected():
        if app.is_connected: return
        async with reconnect_lock:
            if app.is_connected: return
            for attempt in range(1, 100):
                try:
                    logger.info("🔄 Reconnecting to Telegram…")
                    try: await app.stop()
                    except Exception: pass
                    await asyncio.sleep(2)
                    await app.start()
                    logger.info("✓ Reconnected!")
                    await asyncio.sleep(1)
                    return
                except Exception as e:
                    wait = min(RECONNECT_DELAY * attempt, 60)
                    logger.warning(f"⚠ Reconnect failed: {e}. Retrying in {wait}s…")
                    await asyncio.sleep(wait)

    try:
        logger.info("Connecting to Telegram…")
        await app.start()
        logger.info("✓ Connected!")

        # ── Load channel pool so Pyrogram learns '-100' peer IDs ──
        logger.info("Loading your chats to resolve channels…")
        from pyrogram.enums import ChatType
        channel_map = {}
        async for dialog in app.get_dialogs():
            chat = dialog.chat
            if chat.type in (ChatType.CHANNEL, ChatType.SUPERGROUP, ChatType.GROUP):
                channel_map[chat.id] = chat.title or str(chat.id)
        logger.info(f"✓ Found {len(channel_map)} groups/channels.")

        # Resolve target channel
        resolved_channel = None
        try:
            resolved_channel = int(target_channel)
        except ValueError:
            resolved_channel = target_channel
        
        try:
            if isinstance(resolved_channel, int) and resolved_channel in channel_map:
                logger.info(f"✓ Target resolved from cache: {channel_map[resolved_channel]}")
            else:
                chat = await app.get_chat(resolved_channel)
                resolved_channel = chat.id
                logger.info(f"✓ Target resolved: {chat.title or chat.id}")
        except Exception as e:
            logger.error(
                f"❌ Cannot resolve target channel '{target_channel}': {e}\n"
                f"   💡 You must be an admin/member of the channel, or use its public @username."
            )
            return

        total_queue_units = len(queue_data)
        if total_queue_units == 0:
            logger.info("✅ Queue is empty! Nothing to upload.")
            return

        start_index = load_resume_state() + 1
        if start_index > 0:
            logger.info(f"📌 Resuming upload from index {start_index} out of {total_queue_units} total slots.")
        else:
            logger.info(f"🚀 Starting fresh upload of {total_queue_units} items.")

        start_time = time.time()
        
        # Concurrency state
        completed_indices = set()
        lowest_incomplete_idx = start_index
        state_lock = asyncio.Lock()
        
        # Pyrogram throws floodwaits extremely fast for uploads, so we limit strictly to 3 concurrent uploads
        semaphore = asyncio.Semaphore(3)

        async def _worker(idx: int, item: dict):
            nonlocal lowest_incomplete_idx
            
            async with semaphore:
                if stop_event and stop_event.is_set():
                    return
                if pause_event and pause_event.is_set():
                    while pause_event.is_set() and not (stop_event and stop_event.is_set()):
                        await asyncio.sleep(0.5)

                files = item["files"]
                abs_files = [os.path.join(source_dir, f) for f in files]

                await _ensure_connected()
                # Extract video metadata in a separate thread to prevent blocking Pyrogram network loop
                metadata_cache = {}
                for f in abs_files:
                    ext = os.path.splitext(f)[1].lower()
                    if ext in [".mp4", ".mkv", ".mov", ".avi", ".webm"]:
                        meta = await asyncio.to_thread(get_video_metadata, f)
                        if meta:
                            metadata_cache[f] = meta

                success = await _upload_with_retry(
                    app, resolved_channel, item["type"], abs_files, logger, _ensure_connected, metadata_cache
                )

                if success:
                    async with state_lock:
                        completed_indices.add(idx)
                        # Advance the lowest incomplete index
                        while lowest_incomplete_idx in completed_indices:
                            completed_indices.remove(lowest_incomplete_idx)
                            lowest_incomplete_idx += 1
                            save_resume_state(lowest_incomplete_idx - 1, total_queue_units)
                        
                        # ETA should be based on total items finished this session
                        uploaded_so_far = lowest_incomplete_idx - start_index + len(completed_indices)
                        progress = ((start_index + uploaded_so_far) / total_queue_units) * 100
                        elapsed = time.time() - start_time
                        avg_time = elapsed / uploaded_so_far if uploaded_so_far > 0 else 0
                        remaining = total_queue_units - (start_index + uploaded_so_far)
                        eta = format_eta(remaining * avg_time)
                        
                        if progress_callback:
                            progress_callback(start_index + uploaded_so_far, total_queue_units, progress, eta)

                delay = get_delay()
                if delay > 0:
                    await asyncio.sleep(delay)

        # Build and run tasks concurrently
        tasks = []
        for idx in range(start_index, total_queue_units):
            tasks.append(asyncio.create_task(_worker(idx, queue_data[idx])))
            
        if tasks:
            await asyncio.gather(*tasks)

        elapsed_total = time.time() - start_time
        logger.info(f"\n{'='*50}\n  ✅ UPLOAD RUN FINISHED\n  Time: {format_eta(elapsed_total)}\n{'='*50}")

    except Exception as e:
        logger.error(f"❌ Fatal Error: {e}")
    finally:
        try:
            if app.is_connected:
                await app.stop()
            logger.info("Disconnected.")
        except Exception:
            pass


from video_utils import get_video_metadata, cleanup_thumb

async def _upload_progress(current, total, name, logger, last_percent):
    if total == 0: return
    percent = int((current / total) * 100)
    if percent >= last_percent[0] + 25 and percent < 100:
        logger.info(f"   ⏳ {name} — {percent}% ({format_size(current)} / {format_size(total)})")
        last_percent[0] = percent

async def _upload_with_retry(app, chat_id, item_type, filepaths, logger, ensure_connected, metadata_cache) -> bool:
    """Uploads a single file or a Pyrogram album with resilience and manual videometadata generation."""
    
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            missing = [f for f in filepaths if not os.path.exists(f)]
            if missing:
                logger.error(f"   ✗ File missing from disk: {missing[0]}")
                return False

            if item_type == "album":
                media_group = []
                total_album_size = 0
                for f in filepaths:
                    total_album_size += os.path.getsize(f)
                    ext = os.path.splitext(f)[1].lower()
                    if ext in [".mp4", ".mkv", ".mov", ".avi", ".webm"]:
                        meta = metadata_cache.get(f, {})
                        media_group.append(InputMediaVideo(
                            f, 
                            duration=meta.get("duration", 0),
                            width=meta.get("width", 0),
                            height=meta.get("height", 0),
                            thumb=meta.get("thumb")
                        ))
                    else:
                        media_group.append(InputMediaPhoto(f))
                
                await app.send_media_group(chat_id, media=media_group)
                logger.info(f"   [Album - {len(filepaths)} files] — {format_size(total_album_size)} ✓")
            else:
                filepath = filepaths[0]
                ext = os.path.splitext(filepath)[1].lower()
                name = os.path.basename(filepath)
                file_size = os.path.getsize(filepath)
                
                last_percent = [0]
                if ext in [".jpg", ".jpeg", ".png"]:
                    await app.send_photo(
                        chat_id, 
                        filepath,
                        progress=_upload_progress,
                        progress_args=(name, logger, last_percent)
                    )
                    logger.info(f"   [Photo] {name} — {format_size(file_size)} ✓")
                else:
                    meta = metadata_cache.get(filepath, {})
                    await app.send_video(
                        chat_id, 
                        filepath,
                        duration=meta.get("duration", 0),
                        width=meta.get("width", 0),
                        height=meta.get("height", 0),
                        thumb=meta.get("thumb"),
                        progress=_upload_progress,
                        progress_args=(name, logger, last_percent)
                    )
                    logger.info(f"   [Video - {meta.get('duration', 0)}s] {name} — {format_size(file_size)} ✓")

            # Cleanup
            for f, meta in metadata_cache.items():
                if meta.get("thumb"):
                    cleanup_thumb(meta["thumb"])
                    
            return True

        except FloodWait as e:
            wait_time = e.value
            logger.warning(f"⏳ FloodWait: Pause {wait_time}s…")
            await asyncio.sleep(wait_time)

        except (ConnectionError, OSError) as e:
            logger.warning(f"   ⚠ Connection dropped during upload: {e}")
            await ensure_connected()

        except Exception as e:
            if attempt == MAX_RETRIES:
                logger.error(f"   ✗ Upload failed permanently: {e}")
            else:
                wait = RETRY_BASE_DELAY * attempt
                logger.warning(f"   ⚠ Upload error: {e}. Retry {attempt}/{MAX_RETRIES} in {wait}s…")
                await asyncio.sleep(wait)

    # Cleanup on permanent failure
    for f, meta in metadata_cache.items():
        if meta.get("thumb"):
            cleanup_thumb(meta["thumb"])
                
    return False
