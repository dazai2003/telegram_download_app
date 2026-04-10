"""
video_utils.py — Helper to extract duration, width, height, and thumbnail from videos.
"""
import os
import time
import subprocess
import cv2
from PIL import Image

def get_video_metadata(filepath: str) -> dict:
    """
    Returns a dict with:
      - duration (int)
      - width (int)
      - height (int)
      - thumb (str) -> path to generated thumbnail image
    """
    if not os.path.exists(filepath):
        return {}
        
    meta = {"duration": 0, "width": 0, "height": 0, "thumb": None}
    
    try:
        cap = cv2.VideoCapture(filepath)
        if not cap.isOpened():
            return meta
            
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        
        if fps > 0 and frame_count > 0:
            meta["duration"] = int(frame_count / fps)
            
        meta["width"] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        meta["height"] = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        
        # Grab a frame at 1 second (or halfway if very short)
        target_frame = int(fps) if meta["duration"] >= 2 else int(frame_count / 2)
        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        
        ret, frame = cap.read()
        if ret:
            # Convert BGR to RGB
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = Image.fromarray(frame_rgb)
            
            # Telegram thumbs must be <= 320x320 and < 200KB. 
            # We scale the image to max 320 on its longest side.
            img.thumbnail((320, 320))
            
            thumb_path = filepath + "_thumb.jpg"
            img.save(thumb_path, "JPEG", quality=85)
            meta["thumb"] = thumb_path
            
        cap.release()
    except Exception as e:
        print(f"Failed to extract metadata for {filepath}: {e}")
        
    return meta

def cleanup_thumb(filepath: str):
    """Deletes the temporary thumbnail file."""
    if filepath and os.path.exists(filepath):
        try:
            os.remove(filepath)
        except:
            pass
