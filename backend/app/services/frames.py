"""Frame numbering and validation helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..constants import OUTPUT_FORMATS, frame_filename


def frame_numbers(start: int, end: int) -> list[int]:
    if end < start:
        raise ValueError("end must be >= start")
    return list(range(start, end + 1))


def frame_number_width(frame_end: int) -> int:
    return max(4, len(str(abs(frame_end))))


def frame_path(output_dir: Path, frame: int, output_format: str, frame_end: int) -> Path:
    return output_dir / frame_filename(frame, output_format, frame_end)


def is_valid_image(path: Path, output_format: str) -> bool:
    if not path.is_file() or path.stat().st_size < 16:
        return False
    with path.open("rb") as handle:
        head = handle.read(16)
    if output_format == "PNG":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if output_format == "JPEG":
        return head.startswith(b"\xff\xd8\xff")
    if output_format == "OPEN_EXR":
        return head.startswith(b"\x76\x2f\x31\x01")
    return False


def existing_frames(
    output_dir: Path, frame_start: int, frame_end: int, output_format: str
) -> dict[int, Path]:
    found: dict[int, Path] = {}
    for frame in range(frame_start, frame_end + 1):
        path = frame_path(output_dir, frame, output_format, frame_end)
        if is_valid_image(path, output_format):
            found[frame] = path
    return found


def missing_frames(
    output_dir: Path, frame_start: int, frame_end: int, output_format: str
) -> list[int]:
    found = existing_frames(output_dir, frame_start, frame_end, output_format)
    return [frame for frame in range(frame_start, frame_end + 1) if frame not in found]


def expected_frame_names(frame_start: int, frame_end: int, output_format: str) -> list[str]:
    return [frame_filename(f, output_format, frame_end) for f in range(frame_start, frame_end + 1)]


def load_manifest(path: Path | None) -> dict[str, Any] | None:
    if not path or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def count_frame_files(directory: Path | None, output_format: str) -> int:
    if not directory or not directory.is_dir():
        return 0
    ext = OUTPUT_FORMATS[output_format]["extension"]
    count = 0
    for path in directory.iterdir():
        if path.is_file() and path.suffix.lower() == ext and path.name.startswith("frame_"):
            if is_valid_image(path, output_format):
                count += 1
    return count
