"""
queue_builder.py — Analyzes folder, groups albums by timestamp, and pads duplicates to hit the target count.
"""

import os
import random
from typing import List, Dict

def _get_files_sorted_by_time(directory: str) -> List[tuple]:
    """Return a list of (filepath, modification_time, size) sorted chronologically."""
    files = []
    valid_exts = {".jpg", ".jpeg", ".png", ".mp4", ".mkv", ".mov", ".avi", ".webm"}
    for root, _, filenames in os.walk(directory):
        for fname in filenames:
            ext = os.path.splitext(fname)[1].lower()
            if ext in valid_exts:
                path = os.path.join(root, fname)
                mtime = os.path.getmtime(path)
                size = os.path.getsize(path)
                files.append((path, mtime, size))
    # Sort from oldest to newest
    files.sort(key=lambda x: x[1])
    return files

def build_unique_queue(directory: str, logger) -> List[Dict]:
    """
    Scans the directory, drops identical files, and groups files saved 
    within 5 seconds of each other into "albums".
    Returns a list of dicts: {"type": "single"|"album", "files": [filepaths]}
    """
    raw_files = _get_files_sorted_by_time(directory)
    if not raw_files:
        return []

    # 1. Deduplication by exact size
    seen_sizes = set()
    unique_files = []
    skipped = 0
    for file_info in raw_files:
        size = file_info[2]
        if size in seen_sizes:
            skipped += 1
            continue
        seen_sizes.add(size)
        unique_files.append(file_info)
    
    logger.info(f"🔍 Found {len(unique_files)} unique files (skipped {skipped} existing duplicates).")

    # 2. Group albums by time proximity (5 seconds)
    ALBUM_THRESHOLD_SECONDS = 5.0
    MAX_ALBUM_SIZE = 10  # Telegram limit
    
    queue = []
    current_album = []
    
    for i in range(len(unique_files)):
        path, mtime, _ = unique_files[i]
        
        if not current_album:
            current_album.append((path, mtime))
            continue
            
        last_mtime = current_album[-1][1]
        
        # If within 5 seconds and album not full, add to album
        if (mtime - last_mtime) <= ALBUM_THRESHOLD_SECONDS and len(current_album) < MAX_ALBUM_SIZE:
            current_album.append((path, mtime))
        else:
            # Complete the previous album and start a new one
            if len(current_album) == 1:
                queue.append({"type": "single", "files": [current_album[0][0]]})
            else:
                queue.append({"type": "album", "files": [p[0] for p in current_album]})
            
            current_album = [(path, mtime)]
            
    # Add the last one
    if current_album:
        if len(current_album) == 1:
            queue.append({"type": "single", "files": [current_album[0][0]]})
        else:
            queue.append({"type": "album", "files": [p[0] for p in current_album]})

    total_files = sum(len(item["files"]) for item in queue)
    logger.info(f"📦 Grouped into {len(queue)} upload units (Total files: {total_files}).")
    return queue

def pad_queue_to_target(unique_queue: List[Dict], target_count: int, logger) -> List[Dict]:
    """
    Takes the sequential unique queue and mathematically interleaves 
    duplicate random items to bump the total file count up to `target_count`.
    """
    current_file_count = sum(len(item["files"]) for item in unique_queue)
    if current_file_count >= target_count:
        logger.info("✅ Target count already met or exceeded. No padding needed.")
        return unique_queue
        
    padding_needed = target_count - current_file_count
    logger.info(f"➕ Need to insert {padding_needed} duplicate files to reach target {target_count}.")
    
    # We will pick random "single" items from the unique queue to duplicate
    singles = [item for item in unique_queue if item["type"] == "single"]
    
    if not singles:
        logger.warning("No single files available to duplicate! Padding math failed.")
        return unique_queue

    # Pick exact number of random items to inject
    duplicates_to_inject = random.choices(singles, k=padding_needed)
    
    # We want to evenly spread these duplicates throughout the queue so they don't clump.
    # We do a mathematical merge of the unique_queue and the duplicates_to_inject.
    
    padded_queue = []
    total_slots = len(unique_queue) + len(duplicates_to_inject)
    
    # Use a ratio to determine when to pull from original vs duplicate stacks
    # e.g., if 10 original and 5 duplicates, ratio is 2:1
    orig_idx = 0
    dup_idx = 0
    
    for _ in range(total_slots):
        # Calculate expected vs actual progress for both lists
        orig_progress = orig_idx / len(unique_queue) if unique_queue else 1
        dup_progress = dup_idx / len(duplicates_to_inject) if duplicates_to_inject else 1
        
        if orig_progress <= dup_progress:
            padded_queue.append(unique_queue[orig_idx])
            orig_idx += 1
        else:
            padded_queue.append(duplicates_to_inject[dup_idx])
            dup_idx += 1

    final_file_count = sum(len(item["files"]) for item in padded_queue)
    logger.info(f"🚀 Final queue prepared: {len(padded_queue)} upload units ({final_file_count} total files).")
    
    return padded_queue
