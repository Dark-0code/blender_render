"""In-process local Blender runner with pause, resume, retry, and Drive upload."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import settings
from ..constants import OUTPUT_FORMATS
from ..database import SessionLocal, session_scope
from ..events import notify_job
from ..models import Job, utcnow
from ..schemas import RenderConfig
from . import blender, jobs, video
from .drive import DriveClient, DriveError
from .frames import frame_number_width, load_manifest, missing_frames
from .paths import ensure_within


class LocalRunnerError(RuntimeError):
    pass


class LocalRunner:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._intentions: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._shutting_down = False

    # ------------------------------------------------------------------
    # Public controls
    # ------------------------------------------------------------------
    def schedule(self, job_id: str) -> None:
        if self._shutting_down:
            return
        existing = self._tasks.get(job_id)
        if existing and not existing.done():
            return
        task = asyncio.create_task(self._run(job_id), name=f"local-render-{job_id}")
        self._tasks[job_id] = task

        def _done(finished: asyncio.Task[None]) -> None:
            if self._tasks.get(job_id) is finished:
                self._tasks.pop(job_id, None)

        task.add_done_callback(_done)

    async def pause(self, job_id: str) -> str:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            if job.provider != "local":
                raise LocalRunnerError("Pause is only available for local jobs")
            if job.status == "paused":
                return "Job is already paused"
            if job.status in {"queued", "preparing"}:
                job.status = "paused"
                job.message = "Paused before rendering started"
                job.manual_action = "Resume this job when you are ready."
                db.commit()
                job_id_value = job.id
            elif job.status == "rendering":
                flag = self._pause_flag(job)
                flag.parent.mkdir(parents=True, exist_ok=True)
                flag.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
                job.message = "Pause requested — finishing the current frame"
                job.manual_action = "The job will pause automatically after the current frame."
                db.commit()
                job_id_value = job.id
            else:
                raise LocalRunnerError(f"Job cannot be paused while it is {job.status}")
        await notify_job(job_id_value, status="pause_requested")
        return "Pause requested. The job will stop after the current frame."

    async def resume(self, job_id: str) -> str:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            if job.provider != "local":
                raise LocalRunnerError("Resume is only available for local jobs")
            if job.status != "paused":
                raise LocalRunnerError(f"Only paused jobs can be resumed (current status: {job.status})")
            flag = self._pause_flag(job)
            flag.unlink(missing_ok=True)
            job.status = "queued"
            job.message = "Resuming — completed frames will be skipped"
            job.manual_action = None
            job.error = None
            job.completed_at = None
            db.commit()
        await notify_job(job_id, status="queued")
        self.schedule(job_id)
        return "Job resumed"

    async def cancel(self, job_id: str) -> str:
        process: asyncio.subprocess.Process | None = None
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            if job.provider != "local":
                raise LocalRunnerError("Use the Colab controls for cloud jobs")
            if job.status in {"completed", "failed", "cancelled"}:
                raise LocalRunnerError(f"Job is already {job.status}")
            if job.status == "uploading":
                raise LocalRunnerError("The render is complete and is uploading to Drive; wait for the upload to finish")
            self._intentions[job_id] = "cancel"
            job.status = "cancelled"
            job.message = "Cancelled by user. Completed frames were kept on disk."
            job.manual_action = "Delete the job or retry to render the missing frames."
            job.current_frame = None
            job.completed_at = utcnow()
            process = self._processes.get(job_id)
            db.commit()
        await notify_job(job_id, status="cancelled")
        if process and process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=8)
            except asyncio.TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        return "Job cancelled"

    async def retry(self, job_id: str) -> str:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            if job.provider != "local":
                raise LocalRunnerError("This endpoint is for local jobs")
            if job.status not in {"failed", "cancelled", "paused"}:
                raise LocalRunnerError(f"Job cannot be retried while it is {job.status}")
            flag = self._pause_flag(job)
            flag.unlink(missing_ok=True)
            self._intentions.pop(job_id, None)
            job.status = "queued"
            job.attempt += 1
            job.message = "Retry queued — completed frames will be kept"
            job.manual_action = None
            job.error = None
            job.current_frame = None
            job.completed_at = None
            db.commit()
        await notify_job(job_id, status="queued")
        self.schedule(job_id)
        return "Retry queued"

    async def recover(self) -> None:
        """Reconcile jobs after a backend restart."""

        with session_scope() as db:
            rows = list(
                db.query(Job)
                .filter(Job.provider == "local", Job.status.in_(["queued", "preparing", "rendering", "uploading"]))
                .all()
            )
            queued: list[str] = []
            for job in rows:
                if job.status == "queued":
                    queued.append(job.id)
                    continue
                job.status = "paused"
                job.message = "Backend restarted while this local job was active"
                job.manual_action = "Resume the job to continue; completed frames are kept."
                job.current_frame = None
                db.commit()
        for job_id in queued:
            self.schedule(job_id)

    async def shutdown(self) -> None:
        self._shutting_down = True
        tasks = list(self._tasks.values())
        for job_id, process in list(self._processes.items()):
            self._intentions[job_id] = "shutdown"
            try:
                process.terminate()
            except ProcessLookupError:
                pass
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._processes.clear()
        with session_scope() as db:
            rows = list(
                db.query(Job)
                .filter(
                    Job.provider == "local",
                    Job.status.in_(["queued", "preparing", "rendering"]),
                )
                .all()
            )
            for job in rows:
                job.status = "paused"
                job.message = "Backend stopped while this local job was active"
                job.manual_action = "Resume the job to continue; completed frames are kept."
                job.current_frame = None
            db.commit()

    # ------------------------------------------------------------------
    # Runner
    # ------------------------------------------------------------------
    async def _run(self, job_id: str) -> None:
        async with self._lock:
            if self._shutting_down:
                return
            try:
                await self._run_locked(job_id)
            except Exception as exc:
                process = self._processes.get(job_id)
                if process and process.returncode is None:
                    try:
                        process.terminate()
                    except ProcessLookupError:
                        pass
                await self._fail_unexpected(job_id, exc)
            finally:
                self._processes.pop(job_id, None)

    async def _run_locked(self, job_id: str) -> None:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job or job.provider != "local":
                return
            if job.status != "queued":
                return
            config = jobs.job_frame_config(job)
            if not config:
                job.status = "failed"
                job.error = "Stored render configuration is invalid"
                job.completed_at = utcnow()
                db.commit()
                await notify_job(job_id, status="failed")
                return
            project = job.project
            blend_path = jobs.project_blend_path(project)
            missing = project.missing_assets or []
            if missing and not config.acknowledge_missing_assets:
                job.status = "failed"
                job.error = (
                    f"{len(missing)} missing external asset(s) were detected. "
                    "Fix them and re-inspect, or create a new job with the warning acknowledged."
                )
                job.completed_at = utcnow()
                db.commit()
                await notify_job(job_id, status="failed")
                return
            job_dir = settings.jobs_dir / job.id
            frames_dir = job_dir / "frames"
            frames_dir.mkdir(parents=True, exist_ok=True)
            job.render_dir = str(frames_dir)
            job.manifest_path = str(job_dir / "manifest.json")
            job.logs_path = str(job_dir / "render.log")
            pause_flag = self._pause_flag(job)
            pause_flag.unlink(missing_ok=True)
            worker_config_path = job_dir / "worker_config.json"
            worker_config = {
                "job_id": job.id,
                "blend_path": str(blend_path),
                "output_dir": str(frames_dir),
                "manifest_path": job.manifest_path,
                "frame_start": config.frame_start,
                "frame_end": config.frame_end,
                "fps": config.fps,
                "resolution_x": config.resolution_x,
                "resolution_y": config.resolution_y,
                "resolution_percentage": config.resolution_percentage,
                "output_format": config.output_format,
                "engine": config.engine,
                "device": config.device,
                "allow_cpu_fallback": config.allow_cpu_fallback,
                "samples": config.samples,
                "denoise": config.denoise,
                "acknowledge_missing_assets": config.acknowledge_missing_assets,
                "max_frame_retries": config.max_frame_retries,
                "pause_flag_path": str(pause_flag),
            }
            worker_config_path.write_text(json.dumps(worker_config, indent=2), encoding="utf-8")
            job.status = "rendering"
            job.message = "Starting Blender"
            job.manual_action = None
            job.error = None
            job.current_frame = None
            job.completed_at = None
            job.started_at = job.started_at or utcnow()
            job.progress = 0.0
            db.commit()
            info = blender.find_blender()
            if not info.available or not info.path:
                raise LocalRunnerError(info.error or "Blender is not available")
            jobs.write_log_header(
                job,
                [
                    f"Blender: {info.path} ({info.version})",
                    f"Project: {project.original_filename}",
                    f"Blend: {blend_path}",
                    f"Frames: {config.frame_start}-{config.frame_end}",
                    f"Engine: {config.engine} / device: {config.device}",
                ],
            )
            job_id_value = job.id

        await notify_job(job_id_value, status="rendering")

        process: asyncio.subprocess.Process | None = None
        try:
            process = await self._spawn(job_id_value, worker_config_path)
            self._processes[job_id_value] = process
            reader = asyncio.create_task(self._consume_output(job_id_value, process))
            timeout_seconds = settings.local_render_timeout_minutes * 60
            try:
                returncode = await asyncio.wait_for(process.wait(), timeout=timeout_seconds)
            except asyncio.TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
                await reader
                await self._set_failed(
                    job_id_value,
                    f"Local render timed out after {settings.local_render_timeout_minutes} minutes",
                )
                return
            await reader
            self._processes.pop(job_id_value, None)
            await self._finish_process(job_id_value, returncode)
        except asyncio.CancelledError:
            if process and process.returncode is None:
                try:
                    process.terminate()
                except ProcessLookupError:
                    pass
            raise
        except Exception as exc:
            await self._fail_unexpected(job_id_value, exc)
        finally:
            self._processes.pop(job_id_value, None)
            self._intentions.pop(job_id_value, None)

    async def _spawn(self, job_id: str, worker_config: Path) -> asyncio.subprocess.Process:
        info = blender.find_blender()
        if not info.available or not info.path:
            raise LocalRunnerError(info.error or "Blender is not available")
        job_dir = settings.jobs_dir / job_id
        env = os.environ.copy()
        env["BLENDER_USER_CONFIG"] = str(job_dir / "blender-config")
        env["BLENDER_USER_SCRIPTS"] = str(job_dir / "blender-scripts")
        env["PYTHONNOUSERSITE"] = "1"
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        Path(env["BLENDER_USER_CONFIG"]).mkdir(parents=True, exist_ok=True)
        Path(env["BLENDER_USER_SCRIPTS"]).mkdir(parents=True, exist_ok=True)
        command = [
            info.path,
            "--background",
            "--factory-startup",
            "-Y",
            "--python-exit-code",
            "1",
            "--python",
            str(settings.workers_dir / "render_worker.py"),
            "--",
            "--config",
            str(worker_config),
        ]
        return await asyncio.create_subprocess_exec(
            *command,
            cwd=str(job_dir),
            env=env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=2 * 1024 * 1024,
        )

    async def _consume_output(self, job_id: str, process: asyncio.subprocess.Process) -> None:
        if not process.stdout:
            return
        log_path = settings.jobs_dir / job_id / "render.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8", errors="replace") as log:
            while True:
                raw = await process.stdout.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    continue
                log.write(line + "\n")
                log.flush()
                progress = jobs.parse_progress_line(line)
                if progress:
                    await self._apply_progress(job_id, progress)

    async def _apply_progress(self, job_id: str, progress: dict[str, Any]) -> None:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job or job.status not in {"rendering"}:
                return
            job.completed_frames = int(progress.get("completed_frames") or job.completed_frames)
            job.failed_frames = int(progress.get("failed_frames") or job.failed_frames)
            job.current_frame = progress.get("current_frame")
            job.progress = float(progress.get("progress") or 0.0)
            if job.current_frame:
                job.message = f"Rendering frame {job.current_frame} of {job.total_frames}"
            if progress.get("gpu"):
                job.gpu = progress["gpu"]
            db.commit()
            status = job.status
            completed = job.completed_frames
            current = job.current_frame
            value = job.progress
        await notify_job(
            job_id,
            status=status,
            completed_frames=completed,
            current_frame=current,
            progress=value,
        )

    async def _finish_process(self, job_id: str, returncode: int) -> None:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                return
            if job.status == "cancelled":
                return
            manifest = jobs.sync_manifest_to_job(db, job)
            paused = returncode == 3 or (manifest and manifest.get("status") == "paused")
            if self._shutting_down:
                job.status = "paused"
                job.message = "Backend stopped while this local job was active"
                job.manual_action = "Resume the job to continue; completed frames are kept."
                job.current_frame = None
                db.commit()
                job_id_value = job.id
                paused = True
            elif paused:
                job.status = "paused"
                job.message = "Paused after completing the current frame"
                job.manual_action = "Resume this job when you are ready."
                job.current_frame = None
                db.commit()
                job_id_value = job.id
            else:
                job_id_value = job.id
        if paused:
            await notify_job(job_id_value, status="paused")
            return

        if returncode != 0:
            error = (manifest or {}).get("error") if manifest else None
            await self._set_failed(
                job_id_value,
                error or f"Blender exited with code {returncode}. See the job log for details.",
            )
            return
        if not manifest:
            await self._set_failed(job_id_value, "Blender exited without writing a render manifest")
            return

        config = jobs.job_frame_config(job)
        if not config:
            await self._set_failed(job_id_value, "Stored render configuration is invalid")
            return
        output_dir = Path(job.render_dir or "")
        missing = missing_frames(output_dir, config.frame_start, config.frame_end, config.output_format)
        if missing:
            await self._set_failed(
                job_id_value,
                f"{len(missing)} frame(s) are missing after rendering: {', '.join(str(f) for f in missing[:20])}",
            )
            return

        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                return
            job.progress = 100.0
            job.current_frame = None
            job.completed_frames = job.total_frames
            job.failed_frames = 0
            job.message = "Frames rendered"
            job.error = None
            db.commit()

        # Optional video assembly.
        final_video_path: Path | None = None
        assembly_error: str | None = None
        if config.assemble_video and config.frame_count > 1 and OUTPUT_FORMATS[config.output_format]["video"]:
            with session_scope() as db:
                job = jobs.get_job(db, job_id)
                if job:
                    job.message = "Assembling video with FFmpeg"
                    job.status = "uploading"
                    db.commit()
            await notify_job(job_id_value, status="uploading")
            video_path = settings.jobs_dir / job_id / "final" / f"{_safe_stem(job.name)}.mp4"
            try:
                await asyncio.to_thread(
                    video.assemble_video,
                    output_dir,
                    video_path,
                    config.frame_start,
                    config.frame_end,
                    config.fps,
                    config.output_format,
                    Path(job.logs_path) if job.logs_path else None,
                )
                final_video_path = video_path
                with session_scope() as db:
                    job = jobs.get_job(db, job_id)
                    if job:
                        job.final_video_path = str(video_path)
                        db.commit()
            except Exception as exc:
                assembly_error = f"Video assembly failed: {exc}. Frames are still available."
                jobs.append_log(job, f"\nFFmpeg assembly failed: {type(exc).__name__}: {exc}\n")
                with session_scope() as db:
                    job = jobs.get_job(db, job_id)
                    if job:
                        job.error = assembly_error
                        job.manual_action = "Install FFmpeg and use the assembly action to try again."
                        db.commit()

        # Optional Drive upload.
        upload_error: str | None = None
        if config.upload_to_drive:
            with session_scope() as db:
                job = jobs.get_job(db, job_id)
                if job:
                    job.status = "uploading"
                    job.message = "Uploading frames and render information to Google Drive"
                    db.commit()
            await notify_job(job_id_value, status="uploading")
            try:
                await asyncio.to_thread(self._drive_upload_sync, job_id)
            except Exception as exc:
                upload_error = f"Google Drive upload failed: {type(exc).__name__}: {exc}"
                jobs.append_log(job, f"\n{upload_error}\n")
                with session_scope() as db:
                    job = jobs.get_job(db, job_id)
                    if job:
                        job.error = upload_error
                        job.manual_action = "Frames are safe locally. Reconnect Drive and use Retry upload."
                        db.commit()

        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                return
            job.status = "completed"
            job.progress = 100.0
            job.current_frame = None
            job.completed_frames = job.total_frames
            job.failed_frames = 0
            job.completed_at = utcnow()
            if upload_error:
                job.error = upload_error
                job.manual_action = "Frames are safe locally. Reconnect Drive and use Upload to Drive."
                job.message = "Render completed locally; Google Drive upload failed"
            elif assembly_error:
                job.error = assembly_error
                job.manual_action = "Frames are safe. Install FFmpeg and use Assemble video."
                job.message = "Render completed locally; video assembly failed"
            else:
                job.error = None
                job.manual_action = None
                job.message = (
                    "Render completed and uploaded to Google Drive"
                    if config.upload_to_drive
                    else "Render completed locally"
                )
            if final_video_path:
                job.final_video_path = str(final_video_path)
            db.commit()
        await notify_job(job_id_value, status="completed")

    async def _set_failed(self, job_id: str, error: str) -> None:
        if self._shutting_down:
            with session_scope() as db:
                job = jobs.get_job(db, job_id)
                if job and job.status not in {"cancelled", "completed"}:
                    job.status = "paused"
                    job.message = "Backend stopped while this local job was active"
                    job.manual_action = "Resume the job to continue; completed frames are kept."
                    job.current_frame = None
                    db.commit()
            await notify_job(job_id, status="paused")
            return
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job or job.status in {"cancelled", "completed"}:
                return
            job.status = "failed"
            job.error = error
            job.message = "Render failed"
            job.current_frame = None
            job.completed_at = utcnow()
            job.manual_action = "Fix the issue and retry; completed frames will be kept."
            jobs.append_log(job, f"\nFATAL: {error}\n")
            db.commit()
        await notify_job(job_id, status="failed")

    async def _fail_unexpected(self, job_id: str, exc: Exception) -> None:
        trace = traceback.format_exc()
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if job:
                jobs.append_log(job, f"\nRUNNER ERROR\n{trace}\n")
        await self._set_failed(job_id, f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _pause_flag(self, job: Job) -> Path:
        base = Path(job.logs_path).parent if job.logs_path else settings.jobs_dir / job.id
        return base / "pause.flag"

    def _drive_upload_sync(self, job_id: str) -> None:
        db = SessionLocal()
        try:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            config = jobs.job_frame_config(job)
            if not config or not job.render_dir:
                raise LocalRunnerError("Render output is missing")
            frames_dir = Path(job.render_dir)
            final_video = Path(job.final_video_path) if job.final_video_path else None
            client = DriveClient(db)
            folders = client.create_job_folders(job.project.name, job.id, job.created_at)
            job.drive_output_folder_id = folders.run_folder_id
            job.drive_output_folder_url = folders.run_folder_url
            job.drive_frames_folder_id = folders.frames_folder_id
            job.drive_final_folder_id = folders.final_folder_id
            job.drive_info_folder_id = folders.info_folder_id
            job.drive_internal_folder_id = folders.internal_folder_id
            job.drive_status_file_id = folders.status_file_id
            job.drive_log_file_id = folders.log_file_id
            job.drive_upload_progress = {"state": "uploading", "started_at": utcnow().isoformat()}
            db.commit()

            render_info = {
                "job_id": job.id,
                "job_name": job.name,
                "project": job.project.original_filename,
                "provider": "local",
                "render_config": config.model_dump(),
                "gpu": job.gpu,
                "blender": blender.find_blender().to_dict(),
                "frames": {
                    "start": config.frame_start,
                    "end": config.frame_end,
                    "total": config.frame_count,
                    "format": config.output_format,
                },
                "generated_at": utcnow().isoformat(),
            }
            result = client.upload_artifacts(
                job,
                frames_dir,
                final_video,
                render_info,
                Path(job.logs_path) if job.logs_path else None,
                folders,
            )
            job.drive_final_video_file_id = result.get("video_file_id")
            job.drive_final_video_url = result.get("video_url")
            job.drive_upload_progress = {
                "state": "completed",
                "frames_uploaded": result.get("frames_uploaded", 0),
                "frames_skipped": result.get("frames_skipped", 0),
                "frames_total": result.get("frames_total", 0),
                "completed_at": utcnow().isoformat(),
            }
            client.update_text_file(
                folders.status_file_id,
                json.dumps(
                    {
                        "job_id": job.id,
                        "status": "completed",
                        "provider": "local",
                        "progress": 100,
                        "completed_frames": job.total_frames,
                        "total_frames": job.total_frames,
                        "updated_at": utcnow().isoformat(),
                    },
                    indent=2,
                ),
                "application/json",
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    async def upload_completed(self, job_id: str) -> str:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            if job.provider != "local":
                raise LocalRunnerError("This action is for local jobs")
            if job.status != "completed":
                raise LocalRunnerError("Only completed local jobs can be uploaded")
            if not job.render_dir or not Path(job.render_dir).is_dir():
                raise LocalRunnerError("Local render output is missing")
            config = dict(job.config or {})
            config["upload_to_drive"] = True
            job.config = config
            job.message = "Uploading existing render to Google Drive"
            job.manual_action = None
            db.commit()
        await notify_job(job_id, status="completed")
        try:
            await asyncio.to_thread(self._drive_upload_sync, job_id)
        except Exception as exc:
            with session_scope() as db:
                job = jobs.get_job(db, job_id)
                if job:
                    job.error = f"Google Drive upload failed: {type(exc).__name__}: {exc}"
                    job.manual_action = "Reconnect Drive and use Upload to Drive again."
                    job.message = "Render completed locally; Drive upload failed"
                    db.commit()
            await notify_job(job_id, status="completed")
            raise LocalRunnerError(f"Drive upload failed: {type(exc).__name__}: {exc}") from exc
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if job:
                job.error = None
                job.message = "Render completed and uploaded to Google Drive"
                job.manual_action = None
                db.commit()
        await notify_job(job_id, status="completed")
        return "Uploaded to Google Drive"

    async def assemble_completed(self, job_id: str) -> str:
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if not job:
                raise LocalRunnerError("Job not found")
            if job.provider != "local":
                raise LocalRunnerError("This action is for local jobs")
            if job.status != "completed":
                raise LocalRunnerError("Video assembly is only available for completed local jobs")
            config = jobs.job_frame_config(job)
            if not config or not job.render_dir:
                raise LocalRunnerError("Render output is missing")
            if config.output_format == "OPEN_EXR":
                raise LocalRunnerError("OpenEXR sequences cannot be assembled into an MP4")
            output_dir = Path(job.render_dir)
            video_path = settings.jobs_dir / job.id / "final" / f"{_safe_stem(job.name)}.mp4"
            logs_path = Path(job.logs_path) if job.logs_path else None
            name = job.name
            db.commit()
        await asyncio.to_thread(
            video.assemble_video,
            output_dir,
            video_path,
            config.frame_start,
            config.frame_end,
            config.fps,
            config.output_format,
            logs_path,
        )
        with session_scope() as db:
            job = jobs.get_job(db, job_id)
            if job:
                job.final_video_path = str(video_path)
                job.message = f"Video assembled for {name}"
                job.error = None
                job.manual_action = None
                db.commit()
        await notify_job(job_id, status="completed")
        return "Video assembled"


def _safe_stem(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in " -_." else "_" for ch in value).strip(" .")
    return (cleaned or "render")[:120]


runner = LocalRunner()
