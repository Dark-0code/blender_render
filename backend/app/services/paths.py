"""Filesystem path helpers with containment checks."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from ..config import settings


class UnsafePathError(ValueError):
    pass


def project_dir(project_id: str) -> Path:
    return settings.projects_dir / project_id


def job_dir(job_id: str) -> Path:
    return settings.jobs_dir / job_id


def ensure_within(root: Path, candidate: Path) -> Path:
    root = root.resolve()
    candidate = candidate.resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise UnsafePathError(f"Path escapes its root: {candidate}") from exc
    return candidate


def safe_join(root: Path, *parts: str) -> Path:
    candidate = root
    for part in parts:
        candidate = candidate / part
    return ensure_within(root, candidate)


def sanitize_filename(name: str, fallback: str = "file") -> str:
    name = unicodedata.normalize("NFKC", name or "").strip()
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]", "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name or name in {".", ".."}:
        return fallback
    return name[:240]


def sanitize_folder_name(name: str, fallback: str = "Untitled") -> str:
    cleaned = sanitize_filename(name, fallback)
    # Keep readable names for Drive, strip trailing dots/spaces.
    return cleaned.strip(" .") or fallback


def sanitize_project_name(name: str) -> str:
    base = Path(name or "Untitled").stem
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]+", "", base).strip(" ._-")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return (cleaned or "Untitled")[:120]


def relative_posix(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def is_safe_archive_name(name: str) -> bool:
    if not name or "\x00" in name:
        return False
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or normalized.startswith("//"):
        return False
    if re.match(r"^[A-Za-z]:", normalized):
        return False
    parts = normalized.split("/")
    if any(part in {"..", ""} for part in parts[:-1] if part):
        return False
    if ".." in parts:
        return False
    # Windows reserved device names in any path segment.
    reserved = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
    for part in parts:
        stem = part.split(".")[0].upper()
        if stem in reserved:
            return False
    return True
