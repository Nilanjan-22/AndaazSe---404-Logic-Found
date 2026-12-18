import math
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path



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
    side = min(1080, max_width)
    scale = f"scale='min(iw,{side})':'min(ih,{side})':force_original_aspect_ratio=decrease:flags=lanczos"
    qscale = max(2, round(31 - 29 * quality / 100))
    # A seek after the last presentation timestamp can succeed with empty output.
    seek = timestamp_sec
    backoff = 0.04
    while True:
        frame = _run(
            "ffmpeg", "-v", "error", "-ss", f"{seek:.6f}", "-i", str(Path(video_path).resolve()),
            "-map", "0:v:0", "-frames:v", "1", "-vf", scale,
            "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", str(qscale), "pipe:1",
        ).stdout
        if frame:
            break
        if seek == 0:
            raise ValueError("No decodable video frames")
        seek = max(0.0, timestamp_sec - backoff)
        backoff *= 2

    return seek, frame


def extract_frame_at(
    video_path: str | Path, timestamp_sec: float,
    max_width: int = 1080, quality: int = 100,
) -> bytes:
    timestamp = min(max(0.0, timestamp_sec), get_video_duration(video_path))
    return _frame(video_path, timestamp, max_width, quality)[1]


def _sample_frames(video_path: str | Path, times: list[float]) -> list[tuple[float, bytes]]:
    # map preserves timestamp order even if a later seek completes first.
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(lambda t: _frame(video_path, t, 1080, 100), times))


def extract_subtitle_sweep(video_path: str | Path, duration: float) -> list[tuple[float, bytes]]:
    """Bound the initial full-height scan to three four-frame OCR requests."""
    interval = max(2.0, duration / 12)
    return _sample_frames(video_path, [i * interval for i in range(12) if i * interval < duration])


def extract_dense_sweep(
    video_path: str | Path, duration: float, mentions: list[tuple[float, float]],
) -> list[tuple[float, bytes]]:
    """Reserve coverage for isolated additions before filling half-second clusters."""
    groups: list[list[tuple[float, float]]] = []
    for start, end in sorted(mentions):
        if start >= duration or end < start:
            continue
        # Bound by the first mention so a chain of additions cannot swallow a later cluster.
        if groups and start - groups[-1][0][0] <= 5:
            groups[-1].append((start, end))
        else:
            groups.append([(start, end)])

    windows = []
    for group in groups:
        start = group[0][0]
        if len(group) == 1:
            windows.append([max(0.0, start - 0.5), min(start + 0.5, max(0.0, duration - 0.04))])
            continue
        end = max(t for _, t in group)
        first = max(0.0, start - 0.5)
        times = [first + i * 0.5 for i in range(10) if first + i * 0.5 < duration
                 and first + i * 0.5 <= end + 1.5]
        # When multiple clusters compete for the cap, cover both ends before filling gaps.
        windows.append(times[::2] + times[1::2])
    chosen: set[float] = set()
    for index in range(10):
        for window in windows:
            if index < len(window) and len(chosen) < 24:
                chosen.add(window[index])
    return _sample_frames(video_path, sorted(chosen))


def extract_micro_burst(
    video_path: str | Path, timestamp_sec: float, offset_sec: float = 1.5, *, wide: bool = False
) -> list[tuple[str, float, bytes]]:
    if offset_sec < 0:
        raise ValueError("offset_sec must be nonnegative")
    duration = get_video_duration(video_path)
    burst = []
    offsets = (-2.0, -1.0, 0.0, 1.0, 2.0) if wide else (-offset_sec, 0.0, offset_sec)
    for offset in offsets:
        label = "exact (0.0s)" if not offset else (
            f"before ({offset:g}s)" if offset < 0 else f"after (+{offset:g}s)"
        )
        timestamp = min(max(0.0, timestamp_sec + offset), duration)
        seek, data = _frame(video_path, timestamp, 1080, 100)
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
