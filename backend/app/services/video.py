"""FFmpeg video assembly."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from ..config import settings
from ..constants import OUTPUT_FORMATS
from .frames import frame_number_width, missing_frames


class VideoAssemblyError(RuntimeError):
    pass


def ffmpeg_available() -> bool:
    if Path(settings.ffmpeg_path).is_file():
        return True
    return shutil.which(settings.ffmpeg_path) is not None


def assemble_video(
    frames_dir: Path,
    output_path: Path,
    frame_start: int,
    frame_end: int,
    fps: int,
    output_format: str,
    log_path: Path | None = None,
) -> Path:
    if output_format not in OUTPUT_FORMATS or not OUTPUT_FORMATS[output_format]["video"]:
        raise VideoAssemblyError(f"{output_format} sequences cannot be assembled into MP4")
    missing = missing_frames(frames_dir, frame_start, frame_end, output_format)
    if missing:
        preview = ", ".join(str(f) for f in missing[:12])
        suffix = "..." if len(missing) > 12 else ""
        raise VideoAssemblyError(f"Cannot assemble video: missing frames {preview}{suffix}")
    if not ffmpeg_available():
        raise VideoAssemblyError("FFmpeg is not installed or FFMPEG_PATH is invalid")

    width = frame_number_width(frame_end)
    ext = OUTPUT_FORMATS[output_format]["extension"].lstrip(".")
    pattern = f"frame_%0{width}d.{ext}"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        settings.ffmpeg_path,
        "-hide_banner",
        "-y",
        "-framerate",
        str(fps),
        "-start_number",
        str(frame_start),
        "-i",
        str(frames_dir / pattern),
        "-frames:v",
        str(frame_end - frame_start + 1),
        "-vf",
        "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60 * 60)
    if log_path:
        with log_path.open("a", encoding="utf-8") as log:
            log.write("\n--- FFmpeg assembly ---\n")
            log.write(" ".join(command) + "\n")
            log.write(result.stdout or "")
            log.write(result.stderr or "")
    if result.returncode != 0:
        tail = (result.stderr or result.stdout or "")[-3000:]
        raise VideoAssemblyError(f"FFmpeg failed with exit code {result.returncode}: {tail}")
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise VideoAssemblyError("FFmpeg reported success but produced no video")
    return output_path
