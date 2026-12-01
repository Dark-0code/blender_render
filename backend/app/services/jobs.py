"""Job validation, state helpers, statistics, and log access."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..constants import (
    ACTIVE_JOB_STATUSES,
    KAGGLE_BLOCK_REASON,
    OUTPUT_FORMATS,
    TERMINAL_JOB_STATUSES,
)
from ..models import Job, Project, utcnow
from ..schemas import DashboardStats, JobCreate, RenderConfig
from . import blender
from .drive import DriveNotConfigured, has_google_token
from .frames import existing_frames, frame_filename, load_manifest
from .paths import ensure_within


class JobError(RuntimeError):
    pass


class JobValidationError(JobError):
    pass


def project_source_dir(project: Project) -> Path:
    return settings.projects_dir / project.id / "source"


def project_blend_path(project: Project) -> Path:
    if not project.blend_relative_path:
        raise JobValidationError("This project does not have a selected .blend file")
    source = project_source_dir(project)
    candidate = ensure_within(source, source / project.blend_relative_path)
    if not candidate.is_file():
        raise JobValidationError("The selected .blend file is missing from project storage")
    return candidate


def drive_connected(db: Session) -> bool:
    return bool(settings.google_configured and has_google_token(db))


def validate_new_job(db: Session, payload: JobCreate) -> tuple[Project, list[str]]:
    project = db.get(Project, payload.project_id)
    if not project:
        raise JobValidationError("Project not found")
    if project.status != "ready":
        raise JobValidationError(
            f"Project is not ready to render (status: {project.status}). Finish project validation first."
        )
    blend_path = project_blend_path(project)
    if not blend_path.is_file():
        raise JobValidationError("Project .blend file is missing")

    if payload.provider == "kaggle":
        raise JobValidationError(KAGGLE_BLOCK_REASON)
    if payload.provider == "local":
        if not settings.enable_local_rendering:
            raise JobValidationError(
                "Local rendering is disabled. Set ENABLE_LOCAL_RENDERING=true in .env and restart the backend."
            )
        info = blender.find_blender()
        if not info.available:
            raise JobValidationError(
                info.error or "Blender was not found. Set BLENDER_PATH in .env."
            )
    elif payload.provider == "colab":
        if not settings.google_configured:
            raise JobValidationError(
                "Google OAuth is not configured. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env."
            )
        if not has_google_token(db):
            raise JobValidationError("Connect Google Drive before creating a Colab job.")
        if not payload.config.upload_to_drive:
            raise JobValidationError("Colab jobs require Google Drive output")
        if payload.config.frame_count > settings.colab_max_frames_per_job:
            raise JobValidationError(
                f"Colab jobs are limited to {settings.colab_max_frames_per_job} frames by this app"
            )
        raw_version = (project.inspection or {}).get("file_blender_version")
        if raw_version:
            import re

            match = re.match(r"(\d+)\.(\d+)", str(raw_version))
            if match:
                project_version = (int(match.group(1)), int(match.group(2)))
                selected = tuple(int(part) for part in payload.config.blender_version.split(".")[:2])
                if selected < project_version:
                    raise JobValidationError(
                        f"This project was saved with Blender {project_version[0]}.{project_version[1]}. "
                        f"Choose a cloud version at least as new as the project "
                        f"(currently {payload.config.blender_version})."
                    )
    else:
        raise JobValidationError("Unknown provider")

    if payload.config.upload_to_drive and not drive_connected(db):
        raise JobValidationError(
            "Google Drive upload was requested but Drive is not connected. Connect Drive or disable the upload toggle."
        )

    missing = project.missing_assets or []
    if missing and not payload.config.acknowledge_missing_assets:
        preview = ", ".join(
            f"{entry.get('type', 'asset')}:{entry.get('name', '?')}" for entry in missing[:5]
        )
        raise JobValidationError(
            f"This project has {len(missing)} missing external asset(s): {preview}. "
            "Fix the paths and re-inspect, or explicitly acknowledge the warning before rendering."
        )

    warnings = payload.config.cloud_validation(payload.provider)
    if payload.provider == "local":
        warnings.append(
            "Local rendering runs Blender on this computer. Only render projects you trust."
        )
    if payload.provider == "colab":
        warnings.append(
            "Colab cannot be started by this app. After creating the job, open the generated notebook, "
            "select a GPU runtime, and run all cells."
        )
    return project, warnings


def create_job(db: Session, payload: JobCreate, project: Project, warnings: list[str]) -> Job:
    config = payload.config.model_dump()
    if warnings:
        config["warnings"] = warnings
    frame_label = (
        f"frame {payload.config.frame_start}"
        if payload.config.frame_mode == "single"
        else f"frames {payload.config.frame_start}-{payload.config.frame_end}"
    )
    name = (payload.name or f"{project.name} · {frame_label}").strip()[:255]
    job = Job(
        project_id=project.id,
        name=name,
        provider=payload.provider,
        status="queued",
        config=config,
        total_frames=payload.config.frame_count,
        progress=0.0,
        message="Waiting to start",
        manual_action=None,
        attempt=1,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_job(db: Session, job_id: str) -> Job | None:
    return db.scalar(
        select(Job).options(joinedload(Job.project)).where(Job.id == job_id)
    )


def get_project(db: Session, project_id: str) -> Project | None:
    return db.get(Project, project_id)


def set_job_fields(db: Session, job: Job, *, commit: bool = True, **fields: Any) -> Job:
    for key, value in fields.items():
        if not hasattr(job, key):
            raise AttributeError(f"Job has no field {key!r}")
        setattr(job, key, value)
    if commit:
        db.commit()
        db.refresh(job)
    return job


def mark_terminal(job: Job, status: str, *, error: str | None = None, message: str | None = None) -> None:
    job.status = status
    job.error = error
    if message is not None:
        job.message = message
    job.completed_at = utcnow()
    if status == "completed":
        job.progress = 100.0
        job.current_frame = None


def append_log(job: Job, text: str) -> None:
    if not text:
        return
    path = Path(job.logs_path) if job.logs_path else None
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", errors="replace") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


def write_log_header(job: Job, lines: list[str]) -> None:
    if not job.logs_path:
        return
    path = Path(job.logs_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n" + "=" * 72 + "\n")
        handle.write(f"Renderfarm job {job.id} · attempt {job.attempt}\n")
        handle.write(f"Started: {datetime.now(timezone.utc).isoformat()}\n")
        for line in lines:
            handle.write(line + "\n")
        handle.write("=" * 72 + "\n")


def read_logs(job: Job, max_bytes: int = 256_000) -> tuple[str, bool]:
    path = Path(job.logs_path) if job.logs_path else None
    if not path or not path.is_file():
        return "", False
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size > max_bytes:
            handle.seek(size - max_bytes)
        data = handle.read()
    return data.decode("utf-8", errors="replace"), size > max_bytes


def sync_manifest_to_job(db: Session, job: Job, manifest_path: Path | None = None) -> dict[str, Any] | None:
    manifest = load_manifest(manifest_path or (Path(job.manifest_path) if job.manifest_path else None))
    if not manifest:
        return None
    job.completed_frames = int(manifest.get("completed_frames") or 0)
    job.failed_frames = int(manifest.get("failed_frames") or 0)
    job.current_frame = manifest.get("current_frame")
    job.progress = float(manifest.get("progress") or 0.0)
    if manifest.get("gpu"):
        job.gpu = manifest["gpu"]
    if manifest.get("error"):
        job.error = manifest["error"]
    missing = manifest.get("missing_frames") or []
    if missing:
        job.message = f"{len(missing)} frame(s) still missing"
    db.commit()
    return manifest


def job_frame_config(job: Job) -> RenderConfig | None:
    try:
        return RenderConfig.model_validate(job.config or {})
    except Exception:
        return None


def frame_progress(job: Job) -> tuple[list[int], list[int]]:
    config = job_frame_config(job)
    if not config:
        return [], []
    output_dir = Path(job.render_dir) if job.render_dir else None
    if output_dir and output_dir.is_dir():
        found = existing_frames(output_dir, config.frame_start, config.frame_end, config.output_format)
        completed = sorted(found)
        missing = [f for f in range(config.frame_start, config.frame_end + 1) if f not in found]
        return completed, missing
    remote = job.remote_status or {}
    completed_raw = remote.get("completed_frame_numbers") or []
    completed = sorted(
        int(value)
        for value in completed_raw
        if isinstance(value, (int, float, str)) and str(value).isdigit()
    )
    if not completed and job.completed_frames:
        # Older status payloads may not include the exact list.
        completed = list(range(config.frame_start, config.frame_start + min(job.completed_frames, config.frame_count)))
    missing = [f for f in range(config.frame_start, config.frame_end + 1) if f not in set(completed)]
    return completed, missing


def job_stats(db: Session) -> DashboardStats:
    rows = db.execute(select(Job.status, func.count(Job.id)).group_by(Job.status)).all()
    counts = {status: count for status, count in rows}
    total_frames = db.scalar(select(func.coalesce(func.sum(Job.completed_frames), 0))) or 0
    return DashboardStats(
        total_jobs=sum(counts.values()),
        completed_jobs=counts.get("completed", 0),
        failed_jobs=counts.get("failed", 0),
        running_jobs=counts.get("rendering", 0) + counts.get("uploading", 0),
        queued_jobs=counts.get("queued", 0)
        + counts.get("preparing", 0)
        + counts.get("awaiting_launch", 0),
        paused_jobs=counts.get("paused", 0),
        total_frames_rendered=int(total_frames),
    )


def active_jobs(db: Session, limit: int = 20) -> list[Job]:
    return list(
        db.scalars(
            select(Job)
            .options(joinedload(Job.project))
            .where(Job.status.in_(ACTIVE_JOB_STATUSES))
            .order_by(Job.created_at.desc())
            .limit(limit)
        )
    )


def recent_jobs(db: Session, limit: int = 6) -> list[Job]:
    return list(
        db.scalars(
            select(Job)
            .options(joinedload(Job.project))
            .order_by(Job.created_at.desc())
            .limit(limit)
        )
    )


def recent_projects(db: Session, limit: int = 5) -> list[Project]:
    return list(
        db.scalars(select(Project).order_by(Project.created_at.desc()).limit(limit))
    )


def remove_job_files(job: Job) -> None:
    if job.render_dir:
        shutil.rmtree(Path(job.render_dir).parent, ignore_errors=True)
    elif job.logs_path:
        shutil.rmtree(Path(job.logs_path).parent, ignore_errors=True)


def ensure_terminal(status: str) -> bool:
    return status in TERMINAL_JOB_STATUSES


def job_output_format(job: Job) -> str:
    return (job.config or {}).get("output_format", "PNG")


def expected_frame_names(job: Job) -> list[str]:
    config = job_frame_config(job)
    if not config:
        return []
    return [
        frame_filename(frame, config.output_format, config.frame_end)
        for frame in range(config.frame_start, config.frame_end + 1)
    ]


def previewable(job: Job) -> bool:
    return job_output_format(job) in OUTPUT_FORMATS and job_output_format(job) != "OPEN_EXR"


def parse_progress_line(line: str) -> dict[str, Any] | None:
    marker = "RENDERFARM_PROGRESS "
    if marker not in line:
        return None
    payload = line.split(marker, 1)[1].strip()
    try:
        value = json.loads(payload)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def config_dict(job: Job) -> dict[str, Any]:
    return dict(job.config or {})
