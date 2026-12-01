"""ORM-to-API serializers."""

from __future__ import annotations

from pathlib import Path

from ..config import settings
from ..models import Job, Project
from ..schemas import JobOut, ProjectOut
from .frames import count_frame_files


def project_out(project: Project, job_count: int = 0) -> ProjectOut:
    return ProjectOut(
        id=project.id,
        name=project.name,
        original_filename=project.original_filename,
        kind=project.kind,
        size_bytes=project.size_bytes,
        status=project.status,
        blend_relative_path=project.blend_relative_path,
        blend_candidates=project.blend_candidates,
        inspection=project.inspection,
        missing_assets=project.missing_assets,
        error=project.error,
        created_at=project.created_at,
        updated_at=project.updated_at,
        job_count=job_count,
    )


def job_out(job: Job) -> JobOut:
    render_dir = Path(job.render_dir) if job.render_dir else None
    output_format = (job.config or {}).get("output_format", "PNG")
    has_local_artifacts = bool(
        (render_dir and render_dir.is_dir())
        or (job.final_video_path and Path(job.final_video_path).is_file())
    )
    has_preview = bool(render_dir and count_frame_files(render_dir, output_format) > 0)
    return JobOut(
        id=job.id,
        project_id=job.project_id,
        project_name=job.project.name if job.project else "Unknown project",
        name=job.name,
        provider=job.provider,
        status=job.status,
        config=job.config or {},
        total_frames=job.total_frames,
        completed_frames=job.completed_frames,
        failed_frames=job.failed_frames,
        current_frame=job.current_frame,
        progress=job.progress,
        gpu=job.gpu,
        provider_job_id=job.provider_job_id,
        provider_url=job.provider_url,
        drive_output_folder_id=job.drive_output_folder_id,
        drive_output_folder_url=job.drive_output_folder_url,
        drive_final_video_url=job.drive_final_video_url,
        remote_status=job.remote_status,
        error=job.error,
        message=job.message,
        manual_action=job.manual_action,
        drive_upload_progress=job.drive_upload_progress,
        final_video_path=job.final_video_path,
        has_local_artifacts=has_local_artifacts,
        has_preview=has_preview,
        attempt=job.attempt,
        created_at=job.created_at,
        updated_at=job.updated_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        remote_updated_at=job.remote_updated_at,
    )
