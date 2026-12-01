"""Google Colab job preparation, notebook generation, and Drive status sync."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from ..config import settings
from ..constants import ACTIVE_JOB_STATUSES, BLENDER_RELEASES
from ..database import SessionLocal, session_scope
from ..events import notify_job
from ..models import Job, utcnow
from ..schemas import RenderConfig
from . import jobs
from .drive import (
    NOTEBOOK_MIME,
    DriveClient,
    DriveError,
    DriveNotConnected,
    drive_status,
    file_url,
    folder_url,
)
from .paths import sanitize_filename, sanitize_project_name
from .providers import record_colab_status
from .storage import zip_project


class ColabError(RuntimeError):
    pass


_prepare_tasks: dict[str, asyncio.Task[None]] = {}
_monitor_tasks: dict[str, asyncio.Task[None]] = {}


def colab_notebook_url(file_id: str) -> str:
    return f"https://colab.research.google.com/drive/{file_id}"


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _project_version(project) -> tuple[int, int] | None:
    inspection = project.inspection or {}
    raw = inspection.get("file_blender_version")
    if not raw:
        return None
    match = re.match(r"(\d+)\.(\d+)", str(raw))
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _notebook_cells(
    *,
    config_file_id: str,
    runtime_file_id: str,
    job_name: str,
    project_name: str,
    frame_start: int,
    frame_end: int,
    output_format: str,
    blender_version: str,
    run_folder_url: str,
) -> list[dict[str, Any]]:
    title = (
        f"# Renderfarm — {job_name}\n\n"
        f"**Project:** {project_name}  \n"
        f"**Frames:** {frame_start}–{frame_end}  \n"
        f"**Output:** {output_format}  \n"
        f"**Blender:** {blender_version}  \n"
        f"**Drive output:** [open run folder]({run_folder_url})"
    )
    instructions = """\
## Before you run

1. In the Colab menu choose **Runtime → Change runtime type → GPU** (T4 or better if offered), then **Save**.
2. Click **Runtime → Run all**. The first cell prints the actual GPU Colab assigned. This app never assumes a GPU exists.
3. Keep this tab open until the job finishes. Free Colab sessions can stop without warning.

## Resume and limits

- The notebook is idempotent. If the session stops, open it again, choose a GPU runtime, and **Run all**. Frames already uploaded to Drive are downloaded and skipped.
- Free Colab sessions are limited to about 12 hours (availability permitting). Long animations may need several sessions.
- The notebook uses **your own Colab Google authentication**. It never receives the backend's OAuth tokens.
- Blender is downloaded at the start of each session; this takes a few minutes.
- Do not use this notebook to bypass Colab's runtime limits or to run a public service.
"""
    gpu_cell = """\
#@title 1. Check the runtime Colab actually assigned { display-mode: "form" }
!nvidia-smi || true
import torch
if torch.cuda.is_available():
    print("CUDA GPU detected:", torch.cuda.get_device_name(0))
else:
    print("No CUDA GPU detected. GPU-only jobs will fail; Cycles CPU fallback can still run.")
"""
    auth_cell = """\
#@title 2. Authenticate your Google account { display-mode: "form" }
from google.colab import auth
auth.authenticate_user()
print("Google account authenticated. The backend never receives this token.")
"""
    download_cell = f'''\
#@title 3. Download the job config and runtime {{ display-mode: "form" }}
CONFIG_FILE_ID = "{config_file_id}"
RUNTIME_FILE_ID = "{runtime_file_id}"

import os
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

service = build("drive", "v3")
def download_drive_file(file_id, destination):
    request = service.files().get_media(fileId=file_id)
    with open(destination, "wb") as handle:
        downloader = MediaIoBaseDownload(handle, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    print("Downloaded", destination)

os.makedirs("/content/renderfarm", exist_ok=True)
download_drive_file(CONFIG_FILE_ID, "/content/renderfarm_job.json")
download_drive_file(RUNTIME_FILE_ID, "/content/renderfarm_runtime.py")
'''
    run_cell = """\
#@title 4. Render (resumes automatically) { display-mode: "form" }
import json
runtime_globals = {"__name__": "renderfarm_colab_runtime"}
source = open("/content/renderfarm_runtime.py", encoding="utf-8").read()
exec(compile(source, "/content/renderfarm_runtime.py", "exec"), runtime_globals)
result = runtime_globals["main"]("/content/renderfarm_job.json")
print("Job finished with status:", result.get("status"))
"""
    return [
        {"cell_type": "markdown", "metadata": {}, "source": title.splitlines(keepends=True)},
        {"cell_type": "markdown", "metadata": {}, "source": instructions.splitlines(keepends=True)},
        {
            "cell_type": "code",
            "metadata": {"cellView": "form"},
            "execution_count": None,
            "outputs": [],
            "source": gpu_cell.splitlines(keepends=True),
        },
        {
            "cell_type": "code",
            "metadata": {"cellView": "form"},
            "execution_count": None,
            "outputs": [],
            "source": auth_cell.splitlines(keepends=True),
        },
        {
            "cell_type": "code",
            "metadata": {"cellView": "form"},
            "execution_count": None,
            "outputs": [],
            "source": download_cell.splitlines(keepends=True),
        },
        {
            "cell_type": "code",
            "metadata": {"cellView": "form"},
            "execution_count": None,
            "outputs": [],
            "source": run_cell.splitlines(keepends=True),
        },
    ]


def build_notebook(
    *,
    config_file_id: str,
    runtime_file_id: str,
    job_id: str,
    job_name: str,
    project_name: str,
    frame_start: int,
    frame_end: int,
    output_format: str,
    blender_version: str,
    run_folder_url: str,
) -> dict[str, Any]:
    return {
        "nbformat": 4,
        "nbformat_minor": 0,
        "metadata": {
            "colab": {
                "name": f"Renderfarm - {job_name}.ipynb",
                "provenance": [],
                "toc_visible": True,
            },
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
            "language_info": {"name": "python"},
            "renderfarm": {"job_id": job_id, "generated_by": "Renderfarm"},
        },
        "cells": _notebook_cells(
            config_file_id=config_file_id,
            runtime_file_id=runtime_file_id,
            job_name=job_name,
            project_name=project_name,
            frame_start=frame_start,
            frame_end=frame_end,
            output_format=output_format,
            blender_version=blender_version,
            run_folder_url=run_folder_url,
        ),
    }


def _safe_notebook_name(job_name: str) -> str:
    cleaned = sanitize_filename(f"Renderfarm - {job_name}.ipynb", "Renderfarm.ipynb")
    if not cleaned.lower().endswith(".ipynb"):
        cleaned += ".ipynb"
    return cleaned[:180]


def _prepare_sync(job_id: str) -> None:
    db = SessionLocal()
    try:
        job = db.scalar(select(Job).options(joinedload(Job.project)).where(Job.id == job_id))
        if not job or job.provider != "colab":
            return
        if job.status not in {"queued", "preparing", "failed"}:
            return
        config = jobs.job_frame_config(job)
        if not config:
            raise ColabError("Stored render configuration is invalid")
        project = job.project
        if project.status != "ready":
            raise ColabError(f"Project is not ready (status: {project.status})")
        project_version = _project_version(project)
        selected = tuple(int(part) for part in config.blender_version.split(".")[:2])
        if project_version and selected < project_version:
            raise ColabError(
                f"This project was saved with Blender {project_version[0]}.{project_version[1]}, "
                f"but the selected cloud build is {config.blender_version}. "
                "Choose a cloud Blender version that is at least as new as the project."
            )
        if config.blender_version not in BLENDER_RELEASES:
            raise ColabError(f"Blender {config.blender_version} is not available in the cloud catalog")

        job.status = "preparing"
        job.message = "Preparing project bundle and Colab notebook"
        job.error = None
        job.manual_action = None
        job.completed_at = None
        db.commit()

        client = DriveClient(db)
        folders = client.create_job_folders(project.name, job.id, job.created_at)
        job_dir = settings.jobs_dir / job.id
        job_dir.mkdir(parents=True, exist_ok=True)
        bundle_path = job_dir / "input.zip"
        zip_project(jobs.project_source_dir(project), bundle_path)

        bundle = client.upsert_path(folders.internal_folder_id, "input.zip", bundle_path, "application/zip")
        worker = client.upsert_path(
            folders.internal_folder_id,
            "render_worker.py",
            settings.workers_dir / "render_worker.py",
            "text/x-python",
        )
        runtime = client.upsert_path(
            folders.internal_folder_id,
            "colab_runtime.py",
            settings.cloud_dir / "colab_runtime.py",
            "text/x-python",
        )
        release = BLENDER_RELEASES[config.blender_version]
        expected = jobs.expected_frame_names(job)
        cloud_config = {
            "job_id": job.id,
            "job_name": job.name,
            "project_name": project.name,
            "bundle_file_id": bundle["id"],
            "worker_file_id": worker["id"],
            "runtime_file_id": runtime["id"],
            "frames_folder_id": folders.frames_folder_id,
            "final_folder_id": folders.final_folder_id,
            "info_folder_id": folders.info_folder_id,
            "internal_folder_id": folders.internal_folder_id,
            "status_file_id": folders.status_file_id,
            "log_file_id": folders.log_file_id,
            "blend_relative_path": project.blend_relative_path,
            "frame_start": config.frame_start,
            "frame_end": config.frame_end,
            "output_format": config.output_format,
            "fps": config.fps,
            "resolution_x": config.resolution_x,
            "resolution_y": config.resolution_y,
            "resolution_percentage": config.resolution_percentage,
            "engine": config.engine,
            "device": config.device,
            "allow_cpu_fallback": config.allow_cpu_fallback,
            "samples": config.samples,
            "denoise": config.denoise,
            "assemble_video": config.assemble_video,
            "acknowledge_missing_assets": config.acknowledge_missing_assets,
            "max_frame_retries": config.max_frame_retries,
            "blender_version": config.blender_version,
            "blender_label": release["label"],
            "blender_download_url": release["linux_url"],
            "expected_frames": expected,
            "created_at": utcnow().isoformat(),
        }
        config_path = job_dir / "colab_job.json"
        config_path.write_text(json.dumps(cloud_config, indent=2), encoding="utf-8")
        config_file = client.upsert_path(
            folders.internal_folder_id,
            "colab_job.json",
            config_path,
            "application/json",
        )

        notebook = build_notebook(
            config_file_id=config_file["id"],
            runtime_file_id=runtime["id"],
            job_id=job.id,
            job_name=job.name,
            project_name=project.name,
            frame_start=config.frame_start,
            frame_end=config.frame_end,
            output_format=config.output_format,
            blender_version=release["label"],
            run_folder_url=folders.run_folder_url,
        )
        notebook_path = job_dir / _safe_notebook_name(job.name)
        notebook_path.write_text(json.dumps(notebook, indent=2), encoding="utf-8")
        notebook_file = client.upsert_path(
            folders.run_folder_id,
            notebook_path.name,
            notebook_path,
            NOTEBOOK_MIME,
        )

        initial_status = {
            "job_id": job.id,
            "status": "awaiting_launch",
            "message": "Notebook ready — waiting for it to be started in Colab",
            "updated_at": utcnow().isoformat(),
            "total_frames": config.frame_count,
            "completed_frames": 0,
            "failed_frames": 0,
            "current_frame": None,
            "progress": 0.0,
            "output_format": config.output_format,
            "frame_start": config.frame_start,
            "frame_end": config.frame_end,
            "missing_frames": [],
            "completed_frame_numbers": [],
            "gpu": None,
            "notebook_file_id": notebook_file["id"],
        }
        client.update_text_file(folders.status_file_id, json.dumps(initial_status, indent=2), "application/json")

        job.drive_output_folder_id = folders.run_folder_id
        job.drive_output_folder_url = folders.run_folder_url
        job.drive_frames_folder_id = folders.frames_folder_id
        job.drive_final_folder_id = folders.final_folder_id
        job.drive_info_folder_id = folders.info_folder_id
        job.drive_internal_folder_id = folders.internal_folder_id
        job.drive_status_file_id = folders.status_file_id
        job.drive_log_file_id = folders.log_file_id
        job.drive_bundle_file_id = bundle["id"]
        job.drive_notebook_file_id = notebook_file["id"]
        job.provider_job_id = notebook_file["id"]
        job.provider_url = colab_notebook_url(notebook_file["id"])
        job.status = "awaiting_launch"
        job.message = "Colab notebook is ready"
        job.manual_action = (
            "Open the generated Colab notebook, choose Runtime → Change runtime type → GPU, "
            "then Run all. Keep the tab open; rerun all cells to resume after a disconnect."
        )
        job.remote_status = initial_status
        job.remote_updated_at = utcnow()
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _mark_prepare_failed(job_id: str, exc: Exception) -> None:
    with session_scope() as db:
        job = jobs.get_job(db, job_id)
        if not job or job.status in {"cancelled", "completed"}:
            return
        job.status = "failed"
        job.error = f"Colab preparation failed: {type(exc).__name__}: {exc}"
        job.message = "Could not prepare the Colab notebook"
        job.manual_action = (
            "Check Google Drive connectivity and the backend log, then retry the job. "
            "If this persists, reconnect Google Drive."
        )
        job.completed_at = utcnow()
        if not job.logs_path:
            job.logs_path = str(settings.jobs_dir / job.id / "render.log")
        db.commit()
        jobs.append_log(job, f"\nCOLAB PREPARATION FAILED\n{type(exc).__name__}: {exc}\n")


async def prepare_job(job_id: str) -> None:
    if job_id in _prepare_tasks and not _prepare_tasks[job_id].done():
        return
    task = asyncio.create_task(_prepare_job_async(job_id), name=f"colab-prepare-{job_id}")
    _prepare_tasks[job_id] = task

    def _done(finished: asyncio.Task[None]) -> None:
        if _prepare_tasks.get(job_id) is finished:
            _prepare_tasks.pop(job_id, None)

    task.add_done_callback(_done)


async def _prepare_job_async(job_id: str) -> None:
    await notify_job(job_id, status="preparing")
    try:
        await asyncio.to_thread(_prepare_sync, job_id)
    except Exception as exc:
        _mark_prepare_failed(job_id, exc)
        await notify_job(job_id, status="failed")
        return
    await notify_job(job_id, status="awaiting_launch")
    ensure_monitor(job_id)


# ----------------------------------------------------------------------
# Drive status monitoring
# ----------------------------------------------------------------------
def ensure_monitor(job_id: str) -> None:
    existing = _monitor_tasks.get(job_id)
    if existing and not existing.done():
        return
    task = asyncio.create_task(_monitor_loop(job_id), name=f"colab-monitor-{job_id}")
    _monitor_tasks[job_id] = task

    def _done(finished: asyncio.Task[None]) -> None:
        if _monitor_tasks.get(job_id) is finished:
            _monitor_tasks.pop(job_id, None)

    task.add_done_callback(_done)


async def _monitor_loop(job_id: str) -> None:
    while True:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job or job.provider != "colab" or job.status in {"completed", "failed", "cancelled"}:
                return
            awaiting = job.status in {"awaiting_launch", "queued", "preparing"}
        try:
            changed = await monitor_once(job_id)
        except Exception:
            changed = False
        await asyncio.sleep(15 if awaiting else 8)
        if not changed:
            continue


async def monitor_once(job_id: str) -> bool:
    result = await asyncio.to_thread(_sync_remote_sync, job_id)
    if result:
        await notify_job(job_id, status=result.get("status"))
    return bool(result)


def _sync_remote_sync(job_id: str) -> dict[str, Any] | None:
    db = SessionLocal()
    try:
        job = jobs.get_job(db, job_id)
        if not job or job.provider != "colab" or not job.drive_status_file_id:
            return None
        if job.status in {"completed", "failed", "cancelled"}:
            return None
        client = DriveClient(db)
        try:
            remote = client.read_json(job.drive_status_file_id)
        except Exception as exc:
            job.message = f"Could not read Colab status: {type(exc).__name__}: {exc}"
            job.manual_action = "Check Drive connectivity. The Colab session may still be running."
            db.commit()
            return {"status": job.status, "error": str(exc)}
        if not isinstance(remote, dict):
            return None

        # Cache the log for the dashboard.
        if job.drive_log_file_id:
            try:
                log_text = client.read_text(job.drive_log_file_id, limit=1_000_000)
                if log_text:
                    job.logs_path = str(settings.jobs_dir / job.id / "render.log")
                    path = Path(job.logs_path)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(log_text, encoding="utf-8", errors="replace")
            except Exception:
                pass

        remote_status = str(remote.get("status") or "")
        job.remote_status = remote
        job.remote_updated_at = _parse_time(remote.get("updated_at")) or utcnow()
        job.completed_frames = int(remote.get("completed_frames") or 0)
        job.failed_frames = int(remote.get("failed_frames") or 0)
        job.current_frame = remote.get("current_frame")
        job.progress = float(remote.get("progress") or 0.0)
        if remote.get("total_frames"):
            job.total_frames = int(remote["total_frames"])
        if remote.get("gpu"):
            job.gpu = remote["gpu"]
            try:
                record_colab_status(db, remote)
            except Exception:
                pass
        if remote.get("final_video_file_id"):
            job.drive_final_video_file_id = remote["final_video_file_id"]
        if remote.get("final_video_url"):
            job.drive_final_video_url = remote["final_video_url"]
        message = remote.get("message")
        if message:
            job.message = str(message)[:2000]
        error = remote.get("error")
        warnings = remote.get("warnings") or []

        if remote_status in {"preparing", "rendering", "uploading"}:
            job.status = remote_status
            if job.started_at is None:
                job.started_at = utcnow()
            job.error = None
            job.manual_action = "Keep the Colab tab open. If it disconnects, reopen the notebook and Run all to resume."
        elif remote_status == "paused":
            job.status = "paused"
            job.manual_action = "Reopen the Colab notebook and Run all to resume."
        elif remote_status == "failed":
            job.status = "failed"
            job.error = str(error or "Colab reported a render failure")
            job.manual_action = (
                "Open the notebook to inspect the error. Rerun all cells after fixing it, or delete this job."
            )
            job.completed_at = utcnow()
        elif remote_status == "completed":
            missing = _verify_remote_frames(client, job)
            if missing is None:
                job.message = "Colab reports completion; waiting for Google Drive frame listing"
                job.manual_action = "Refresh the job in a moment to verify every frame is present."
            elif missing:
                job.status = "failed"
                job.error = (
                    f"Colab reported completion, but {len(missing)} frame(s) are missing from Drive: "
                    + ", ".join(missing[:20])
                )
                job.message = "Colab reported completion but Drive is missing frames"
                job.manual_action = "Reopen the notebook and Run all to resume the missing frames."
                job.completed_at = utcnow()
            else:
                job.status = "completed"
                job.progress = 100.0
                job.current_frame = None
                job.completed_frames = job.total_frames
                job.failed_frames = 0
                job.completed_at = utcnow()
                job.manual_action = None
                job.error = None
                if warnings:
                    job.message = f"{job.message or 'Render completed'} · " + "; ".join(str(w) for w in warnings[:3])
        elif remote_status == "awaiting_launch":
            if job.status not in {"awaiting_launch", "queued", "preparing"}:
                job.status = "awaiting_launch"
            job.manual_action = (
                "Open the generated Colab notebook, choose a GPU runtime, then Run all. "
                "Rerun all cells to resume after a disconnect."
            )

        # Flag a stale heartbeat without changing the reported status.
        if job.status == "rendering" and job.remote_updated_at:
            updated = job.remote_updated_at
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            age = utcnow() - updated
            if age > timedelta(minutes=15):
                minutes = int(age.total_seconds() // 60)
                job.manual_action = (
                    f"No Colab heartbeat for {minutes} minutes. The session may have stopped. "
                    "Reopen the notebook and Run all to resume."
                )
        db.commit()
        return {"status": job.status}
    except DriveNotConnected as exc:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if job:
                job.message = f"Drive connection lost: {exc}"
                job.manual_action = "Reconnect Google Drive in Settings to keep monitoring this job."
                db.commit()
        return None
    except DriveError as exc:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if job:
                job.message = f"Drive status refresh failed: {exc}"
                job.manual_action = "Check Google Drive connectivity; the Colab session may still be running."
                db.commit()
        return None
    finally:
        db.close()


def _verify_remote_frames(client: DriveClient, job: Job) -> list[str] | None:
    expected = jobs.expected_frame_names(job)
    if not expected or not job.drive_frames_folder_id:
        return []
    try:
        names = {item["name"] for item in client.list_files(job.drive_frames_folder_id)}
    except Exception:
        return None
    return [name for name in expected if name not in names]


async def refresh(job_id: str) -> None:
    await monitor_once(job_id)


async def cancel(job_id: str) -> None:
    with session_scope() as db:
        job = jobs.get_job(db, job_id)
        if not job:
            raise ColabError("Job not found")
        if job.provider != "colab":
            raise ColabError("This action is for Colab jobs")
        if job.status in {"completed", "failed", "cancelled"}:
            raise ColabError(f"Job is already {job.status}")
        job.status = "cancelled"
        job.message = "Monitoring stopped. If the notebook is still running, stop it in Colab."
        job.manual_action = "Delete the job or retry to reopen the notebook and resume missing frames."
        job.completed_at = utcnow()
        db.commit()
    await notify_job(job_id, status="cancelled")


async def retry(job_id: str) -> None:
    with session_scope() as db:
        job = jobs.get_job(db, job_id)
        if not job:
            raise ColabError("Job not found")
        if job.provider != "colab":
            raise ColabError("This action is for Colab jobs")
        if job.status not in {"failed", "cancelled", "paused"}:
            raise ColabError(f"Job cannot be retried while it is {job.status}")
        job.attempt += 1
        job.error = None
        job.completed_at = None
        job.current_frame = None
        if job.drive_notebook_file_id:
            job.status = "awaiting_launch"
            job.message = "Notebook is ready — rerun all cells in Colab to resume"
            job.manual_action = (
                "Open the Colab notebook, choose a GPU runtime, and Run all. "
                "Frames already on Drive are skipped."
            )
        else:
            job.status = "queued"
            job.message = "Rebuilding the Colab notebook"
            job.manual_action = None
        db.commit()
        needs_prepare = not bool(job.drive_notebook_file_id)
    await notify_job(job_id, status="queued" if needs_prepare else "awaiting_launch")
    if needs_prepare:
        await prepare_job(job_id)
    else:
        ensure_monitor(job_id)


async def recover() -> None:
    with session_scope() as db:
        rows = list(
            db.scalars(
                select(Job).where(
                    Job.provider == "colab",
                    Job.status.in_(ACTIVE_JOB_STATUSES),
                )
            )
        )
        states = [(job.id, job.status, bool(job.drive_notebook_file_id)) for job in rows]
    for job_id, status, has_notebook in states:
        if status in {"queued", "preparing"}:
            await prepare_job(job_id)
        elif has_notebook:
            ensure_monitor(job_id)


async def shutdown() -> None:
    for task in list(_monitor_tasks.values()):
        task.cancel()
    for task in list(_prepare_tasks.values()):
        task.cancel()
    if _monitor_tasks or _prepare_tasks:
        await asyncio.gather(*_monitor_tasks.values(), *_prepare_tasks.values(), return_exceptions=True)
    _monitor_tasks.clear()
    _prepare_tasks.clear()
