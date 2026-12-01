"""Upload validation, safe archive extraction, and project packaging."""

from __future__ import annotations

import os
import shutil
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile

from ..config import settings
from .paths import ensure_within, is_safe_archive_name, sanitize_filename, sanitize_project_name


class UploadValidationError(ValueError):
    pass


@dataclass
class SavedUpload:
    path: Path
    filename: str
    size_bytes: int
    kind: str


def _detect_kind(filename: str) -> str:
    lower = filename.lower()
    if lower.endswith(".blend"):
        return "blend"
    if lower.endswith(".zip"):
        return "zip"
    raise UploadValidationError("Only .blend files and .zip archives are accepted")


def _looks_like_blend(path: Path) -> bool:
    with path.open("rb") as handle:
        head = handle.read(8)
    return (
        head.startswith(b"BLENDER")
        or head.startswith(b"\x1f\x8b")  # gzip-compressed .blend
        or head.startswith(b"\x28\xb5\x2f\xfd")  # zstd-compressed .blend
    )


def _looks_like_zip(path: Path) -> bool:
    with path.open("rb") as handle:
        head = handle.read(4)
    return head in {b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"}


async def save_upload(upload: UploadFile, project_id: str) -> SavedUpload:
    original = sanitize_filename(upload.filename or "upload")
    kind = _detect_kind(original)
    target_dir = settings.projects_dir / project_id / "_upload"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / original
    temp = target.with_suffix(target.suffix + ".part")
    total = 0
    try:
        with temp.open("wb") as output:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > settings.max_upload_bytes:
                    raise UploadValidationError(
                        f"Upload exceeds the {settings.max_upload_mb} MB limit"
                    )
                output.write(chunk)
        if total == 0:
            raise UploadValidationError("Uploaded file is empty")
        if kind == "blend" and not _looks_like_blend(temp):
            raise UploadValidationError("The file does not look like a valid Blender project")
        if kind == "zip" and not _looks_like_zip(temp):
            raise UploadValidationError("The file does not look like a valid ZIP archive")
        os.replace(temp, target)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    return SavedUpload(path=target, filename=original, size_bytes=total, kind=kind)


def _validate_zip_entries(zip_file: zipfile.ZipFile) -> int:
    infos = zip_file.infolist()
    if len(infos) > settings.max_zip_entries:
        raise UploadValidationError(
            f"ZIP contains {len(infos)} entries; the limit is {settings.max_zip_entries}"
        )
    total = 0
    seen: set[str] = set()
    for info in infos:
        name = info.filename.replace("\\", "/")
        if not name or name.endswith("/"):
            continue
        if info.flag_bits & 0x1:
            raise UploadValidationError("Encrypted ZIP archives are not supported")
        if not is_safe_archive_name(name):
            raise UploadValidationError(f"Unsafe path in ZIP: {info.filename!r}")
        parts = name.split("/")
        if any(part in {"__MACOSX"} for part in parts):
            continue
        if any(part.endswith((" ", ".")) for part in parts):
            raise UploadValidationError(f"ZIP entry has an invalid Windows path: {info.filename!r}")
        if any(any(ch in part for ch in '<>:"|?*') for part in parts):
            raise UploadValidationError(f"ZIP entry contains unsupported characters: {info.filename!r}")
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise UploadValidationError(f"Symlinks are not allowed in ZIP archives: {info.filename!r}")
        key = name.casefold()
        if key in seen:
            raise UploadValidationError(f"Duplicate ZIP entry: {info.filename!r}")
        seen.add(key)
        total += info.file_size
        if total > settings.max_extracted_bytes:
            raise UploadValidationError(
                f"Extracted contents exceed the {settings.max_extracted_mb} MB limit"
            )
    return total


def safe_extract_zip(archive: Path, destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = destination.with_name(destination.name + ".tmp")
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)
    try:
        with zipfile.ZipFile(archive) as zip_file:
            _validate_zip_entries(zip_file)
            written = 0
            for info in zip_file.infolist():
                raw_name = info.filename.replace("\\", "/")
                if not raw_name or raw_name.endswith("/"):
                    continue
                if "__MACOSX" in raw_name.split("/"):
                    continue
                rel = raw_name.lstrip("/")
                target = ensure_within(temp_dir, temp_dir / rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zip_file.open(info) as source, target.open("xb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > settings.max_extracted_bytes:
                            raise UploadValidationError(
                                f"Extracted contents exceed the {settings.max_extracted_mb} MB limit"
                            )
                        output.write(chunk)
        if destination.exists():
            shutil.rmtree(destination)
        temp_dir.replace(destination)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return destination


def find_blend_candidates(source_dir: Path) -> list[str]:
    candidates: list[str] = []
    for path in source_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() != ".blend":
            continue
        rel = path.relative_to(source_dir).as_posix()
        if rel.startswith("__MACOSX/"):
            continue
        candidates.append(rel)
    candidates.sort(key=lambda value: (value.count("/"), value.lower()))
    return candidates


def prepare_single_blend(upload: SavedUpload, project_id: str) -> tuple[Path, str, str]:
    source_dir = settings.projects_dir / project_id / "source"
    source_dir.mkdir(parents=True, exist_ok=True)
    destination = source_dir / upload.filename
    if upload.path.resolve() != destination.resolve():
        shutil.move(str(upload.path), str(destination))
    rel = destination.relative_to(source_dir).as_posix()
    return source_dir, rel, sanitize_project_name(Path(upload.filename).stem)


def prepare_zip(upload: SavedUpload, project_id: str) -> tuple[Path, list[str], str]:
    source_dir = settings.projects_dir / project_id / "source"
    safe_extract_zip(upload.path, source_dir)
    upload.path.unlink(missing_ok=True)
    try:
        upload.path.parent.rmdir()
    except OSError:
        pass
    candidates = find_blend_candidates(source_dir)
    if not candidates:
        raise UploadValidationError("ZIP does not contain a .blend project")
    return source_dir, candidates, sanitize_project_name(Path(upload.filename).stem)


def zip_project(source_dir: Path, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(source_dir.rglob("*")):
            if not path.is_file():
                continue
            arcname = path.relative_to(source_dir).as_posix()
            archive.write(path, arcname)
    return output_path
