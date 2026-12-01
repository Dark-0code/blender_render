"""Render job routes and artifact access."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..config import settings
from ..constants import ACTIVE_JOB_STATUSES, OUTPUT_FORMATS
from ..database import get_db
from ..models import Job
from ..schemas import (
    JobCreate,
    JobFramesOut,
    JobOut,
    LogsOut,
    MessageOut,
)
from ..services import colab, jobs
from ..services.drive import DriveClient, DriveError, DriveNotConnected
from ..services.frames import existing_frames, frame_path, is_valid_image
from ..services.local_runner import LocalRunnerError, runner
from ..services.serializers import job_out

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


def _get(db: Session, job_id: str) -> Job:
    job = jobs.get_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.get("", response_model=list[JobOut])
def list_jobs(
    status: str | None = Query(default=None),
    provider: Literal["colab", "kaggle", "local"] | None = Query(default=None),
    project_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[JobOut]:
    query = select(Job).options(joinedload(Job.project)).order_by(Job.created_at.desc()).limit(limit)
    if status:
        query = query.where(Job.status == status)
    if provider:
        query = query.where(Job.provider == provider)
    if project_id:
        query = query.where(Job.project_id == project_id)
    return [job_out(job) for job in db.scalars(query)]


@router.post("", response_model=JobOut, status_code=201)
async def create_job(payload: JobCreate, db: Session = Depends(get_db)) -> JobOut:
    try:
        project, warnings = jobs.validate_new_job(db, payload)
        job = jobs.create_job(db, payload, project, warnings)
    except (jobs.JobValidationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not create job: {type(exc).__name__}: {exc}") from exc

    job = jobs.get_job(db, job.id)
    if not job:
        raise HTTPException(status_code=500, detail="Job was created but could not be loaded")
    if job.provider == "local":
        runner.schedule(job.id)
    elif job.provider == "colab":
        await colab.prepare_job(job.id)
    return job_out(job)


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    return job_out(_get(db, job_id))


@router.get("/{job_id}/logs", response_model=LogsOut)
def get_logs(
    job_id: str,
    max_bytes: int = Query(default=256_000, ge=1024, le=2_000_000),
    db: Session = Depends(get_db),
) -> LogsOut:
    job = _get(db, job_id)
    text, truncated = jobs.read_logs(job, max_bytes=max_bytes)
    return LogsOut(job_id=job.id, logs=text, path=job.logs_path, truncated=truncated)


@router.get("/{job_id}/frames", response_model=JobFramesOut)
def get_frames(job_id: str, db: Session = Depends(get_db)) -> JobFramesOut:
    job = _get(db, job_id)
    config = jobs.job_frame_config(job)
    if not config:
        raise HTTPException(status_code=400, detail="Stored render configuration is invalid")
    completed, missing = jobs.frame_progress(job)
    return JobFramesOut(
        job_id=job.id,
        frame_start=config.frame_start,
        frame_end=config.frame_end,
        output_format=config.output_format,
        previewable=jobs.previewable(job),
        completed=completed,
        missing=missing,
        total=config.frame_count,
    )


def _pick_preview_frame(job: Job, config) -> int | None:
    if job.current_frame and config.frame_start <= job.current_frame <= config.frame_end:
        # Prefer the newest frame that is actually complete.
        pass
    completed, _ = jobs.frame_progress(job)
    if not completed:
        return None
    if job.current_frame in completed:
        return int(job.current_frame)
    return max(completed)


@router.get("/{job_id}/preview")
async def get_preview(
    job_id: str,
    frame: int | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
):
    job = _get(db, job_id)
    config = jobs.job_frame_config(job)
    if not config:
        raise HTTPException(status_code=400, detail="Stored render configuration is invalid")
    if not jobs.previewable(job):
        raise HTTPException(status_code=400, detail="OpenEXR frames are not previewable in a browser")
    frame_number = frame if frame is not None else _pick_preview_frame(job, config)
    if frame_number is None:
        raise HTTPException(status_code=404, detail="No completed frames are available yet")
    if not (config.frame_start <= frame_number <= config.frame_end):
        raise HTTPException(status_code=400, detail="Frame is outside this job's range")

    if job.render_dir:
        local = frame_path(Path(job.render_dir), frame_number, config.output_format, config.frame_end)
        if is_valid_image(local, config.output_format):
            return FileResponse(
                local,
                media_type=OUTPUT_FORMATS[config.output_format]["mime"],
                headers={"Cache-Control": "no-store"},
            )

    if job.provider != "colab" or not job.drive_frames_folder_id:
        raise HTTPException(status_code=404, detail="Preview frame is not available locally")
    try:
        def _download() -> Path:
            client = DriveClient(db)
            name = frame_path(
                Path("."), frame_number, config.output_format, config.frame_end
            ).name
            files = client.list_files(job.drive_frames_folder_id)
            item = next((entry for entry in files if entry.get("name") == name), None)
            if not item:
                raise FileNotFoundError(f"{name} is not on Google Drive yet")
            render_dir = Path(job.render_dir) if job.render_dir else settings.jobs_dir / job.id / "frames"
            render_dir.mkdir(parents=True, exist_ok=True)
            target = render_dir / name
            tmp = target.with_suffix(target.suffix + ".part")
            tmp.write_bytes(client.read_bytes(item["id"]))
            if not is_valid_image(tmp, config.output_format):
                tmp.unlink(missing_ok=True)
                raise ValueError("Downloaded frame failed image validation")
            tmp.replace(target)
            job.render_dir = str(render_dir)
            db.commit()
            return target

        import asyncio

        target = await asyncio.to_thread(_download)
        return FileResponse(
            target,
            media_type=OUTPUT_FORMATS[config.output_format]["mime"],
            headers={"Cache-Control": "no-store"},
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (DriveError, DriveNotConnected, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"Could not fetch preview from Drive: {exc}") from exc


@router.get("/{job_id}/video")
def get_video(job_id: str, db: Session = Depends(get_db)):
    job = _get(db, job_id)
    if job.final_video_path:
        path = Path(job.final_video_path)
        if path.is_file():
            return FileResponse(path, media_type="video/mp4", filename=path.name)
    if job.drive_final_video_url:
        return RedirectResponse(job.drive_final_video_url, status_code=307)
    raise HTTPException(status_code=404, detail="No assembled video is available")


@router.post("/{job_id}/pause", response_model=JobOut)
async def pause_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    if job.provider != "local":
        raise HTTPException(status_code=400, detail="Colab jobs are paused by stopping the notebook")
    try:
        await runner.pause(job_id)
    except LocalRunnerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.post("/{job_id}/resume", response_model=JobOut)
async def resume_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    if job.provider != "local":
        raise HTTPException(status_code=400, detail="Reopen the Colab notebook to resume a cloud job")
    try:
        await runner.resume(job_id)
    except LocalRunnerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.post("/{job_id}/cancel", response_model=JobOut)
async def cancel_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    try:
        if job.provider == "local":
            await runner.cancel(job_id)
        else:
            await colab.cancel(job_id)
    except (LocalRunnerError, colab.ColabError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.post("/{job_id}/retry", response_model=JobOut)
async def retry_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    try:
        if job.provider == "local":
            await runner.retry(job_id)
        elif job.provider == "colab":
            await colab.retry(job_id)
        else:
            raise HTTPException(status_code=400, detail="Kaggle jobs are not supported")
    except (LocalRunnerError, colab.ColabError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.post("/{job_id}/refresh", response_model=JobOut)
async def refresh_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    if job.provider != "colab":
        raise HTTPException(status_code=400, detail="Only Colab jobs use Drive status refresh")
    try:
        await colab.monitor_once(job_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not refresh Colab status: {exc}") from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.post("/{job_id}/assemble", response_model=JobOut)
async def assemble_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    if job.provider != "local":
        raise HTTPException(status_code=400, detail="Colab assembles video inside the notebook")
    try:
        await runner.assemble_completed(job_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.post("/{job_id}/upload", response_model=JobOut)
async def upload_job(job_id: str, db: Session = Depends(get_db)) -> JobOut:
    job = _get(db, job_id)
    if job.provider != "local":
        raise HTTPException(status_code=400, detail="Colab uploads its own frames to Drive")
    try:
        await runner.upload_completed(job_id)
    except LocalRunnerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    return job_out(_get(db, job_id))


@router.delete("/{job_id}", response_model=MessageOut)
def delete_job(job_id: str, db: Session = Depends(get_db)) -> MessageOut:
    job = _get(db, job_id)
    if job.status in ACTIVE_JOB_STATUSES:
        raise HTTPException(status_code=409, detail="Cancel the job before deleting it")
    jobs.remove_job_files(job)
    db.delete(job)
    db.commit()
    return MessageOut(message="Job deleted. Files already uploaded to Google Drive were left untouched.")
