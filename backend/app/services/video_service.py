"""Compatibility imports for existing pipeline and FFmpeg clients."""
from .video_processor import (
    detect_scene_change_timestamps,
    extract_audio,
    extract_frame_at,
    extract_micro_burst,
    get_video_duration,
)

__all__ = [
    "detect_scene_change_timestamps", "extract_audio", "extract_frame_at",
    "extract_micro_burst", "get_video_duration",
]
