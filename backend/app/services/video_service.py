import math
import re
import shutil
import subprocess
from io import BytesIO
from pathlib import Path

from PIL import Image

from ..config import settings


def _run(name: str, *args: str) -> subprocess.CompletedProcess[bytes]:
    executable = shutil.which(name)
    if not executable:
        raise FileNotFoundError(f"{name} is missing. Install FFmpeg and add its bin directory to PATH.")
    result = subprocess.run(
        [executable, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=180
    )
    if result.returncode:
        raise RuntimeError(f"{name} failed: {result.stderr.decode(errors='replace')[-1500:]}")
    return result


def extract_audio(path: Path, output: Path) -> None:
    """Give Transcribe a lossless audio stream for QuickTime uploads."""
    _run("ffmpeg", "-v", "error", "-n", "-i", str(path), "-map", "0:a:0",
         "-ac", "1", "-c:a", "flac", str(output))


def get_video_duration(video_path: str | Path) -> float:
    probe = _run(
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(Path(video_path).resolve()),
    )
    duration = float(probe.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Video must have a positive, finite duration")
    return duration


def _frame(
    video_path: str | Path, timestamp_sec: float, max_width: int, quality: int
) -> tuple[float, bytes]:
    if max_width < 1 or not 1 <= quality <= 100:
        raise ValueError("Use a positive width and JPEG quality between 1 and 100")
    # A seek after the last presentation timestamp can succeed with empty output.
    seek = timestamp_sec
    backoff = 0.04
    while True:
        frame = _run(
            "ffmpeg", "-v", "error", "-ss", f"{seek:.6f}", "-i", str(Path(video_path).resolve()),
            "-map", "0:v:0", "-frames:v", "1", "-vf", f"scale='min(iw,{max_width})':-1",
            "-f", "image2pipe", "-c:v", "png", "pipe:1",
        ).stdout
        if frame:
            break
        if seek == 0:
            raise ValueError("No decodable video frames")
        seek = max(0.0, timestamp_sec - backoff)
        backoff *= 2

    output = BytesIO()
    with Image.open(BytesIO(frame)) as image:
        image.convert("RGB").save(output, format="JPEG", quality=quality)
    return seek, output.getvalue()


def extract_frame_at(
    video_path: str | Path, timestamp_sec: float,
    max_width: int = settings.FRAME_MAX_WIDTH, quality: int = settings.FRAME_JPEG_QUALITY,
) -> bytes:
    timestamp = min(max(0.0, timestamp_sec), get_video_duration(video_path))
    return _frame(video_path, timestamp, max_width, quality)[1]


def extract_micro_burst(
    video_path: str | Path, timestamp_sec: float, offset_sec: float = 1.5
) -> list[tuple[str, float, bytes]]:
    if offset_sec < 0:
        raise ValueError("offset_sec must be nonnegative")
    duration = get_video_duration(video_path)
    burst = []
    for label, offset in (
        (f"before (-{offset_sec}s)", -offset_sec),
        ("exact (0.0s)", 0.0),
        (f"after (+{offset_sec}s)", offset_sec),
    ):
        timestamp = min(max(0.0, timestamp_sec + offset), duration)
        seek, data = _frame(video_path, timestamp, settings.FRAME_MAX_WIDTH, settings.FRAME_JPEG_QUALITY)
        burst.append((label, seek, data))
    return burst


def detect_scene_change_timestamps(video_path: str | Path, max_scenes: int = 8) -> list[float]:
    if max_scenes <= 0:
        return []
    result = _run(
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(Path(video_path).resolve()),
        "-an", "-vf", "select='gt(scene,0.3)',showinfo", "-f", "null", "-",
    )
    times = [float(t) for t in re.findall(rb"pts_time:\s*([0-9.eE+-]+)", result.stderr)]
    if len(times) <= max_scenes:
        return times
    if max_scenes == 1:
        return [times[len(times) // 2]]
    return [times[round(i * (len(times) - 1) / (max_scenes - 1))] for i in range(max_scenes)]
