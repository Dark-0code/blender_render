"""Renderfarm Colab runtime.

This file is uploaded to Google Drive by the Renderfarm backend and executed in
an official Google Colab notebook. It never receives backend OAuth tokens. The
notebook authenticates the user's own Google account with Colab's normal Google
auth flow, then downloads the job bundle and renders inside the Colab VM.

The runtime is intentionally idempotent: frames already present in the Drive
Frames folder are downloaded and skipped, so rerunning the notebook resumes an
interrupted job. It can also be run from a manually created Colab notebook by
passing a job config JSON that contains the Drive file/folder IDs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import traceback
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google.auth import default as google_auth_default
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

WORK_ROOT = Path("/content/renderfarm")
BLENDER_ROOT = Path("/content/renderfarm-blender")
FORMAT_EXT = {"PNG": ".png", "JPEG": ".jpg", "OPEN_EXR": ".exr"}
FORMAT_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "OPEN_EXR": "image/x-exr"}
FOLDER_MIME = "application/vnd.google-apps.folder"
STATUS_INTERVAL = 5.0
LOG_INTERVAL = 15.0
APT_PACKAGES = [
    "libxi6",
    "libxrender1",
    "libxxf86vm1",
    "libxfixes3",
    "libgl1",
    "libxkbcommon0",
    "libsm6",
    "libice6",
    "libxext6",
    "libx11-6",
    "libxcb1",
    "libxau6",
    "libxdmcp6",
    "libegl1",
    "libgomp1",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def log(message: str) -> None:
    print(f"[renderfarm] {message}", flush=True)


def safe_extract_zip(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            name = info.filename.replace("\\", "/")
            if not name or name.endswith("/"):
                continue
            if name.startswith("/") or ".." in Path(name).parts:
                raise RuntimeError(f"Unsafe path in project bundle: {name!r}")
            target = (destination / name).resolve()
            if root not in target.parents and target != root:
                raise RuntimeError(f"Project bundle escapes its folder: {name!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output)


def valid_image(path: Path, output_format: str) -> bool:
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


def frame_name(frame: int, output_format: str, frame_end: int) -> str:
    width = max(4, len(str(abs(frame_end))))
    return f"frame_{frame:0{width}d}{FORMAT_EXT[output_format]}"


class Drive:
    def __init__(self) -> None:
        creds, _ = google_auth_default(scopes=["https://www.googleapis.com/auth/drive"])
        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)

    def download(self, file_id: str, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".download")
        request = self.service.files().get_media(fileId=file_id)
        with tmp.open("wb") as handle:
            downloader = MediaIoBaseDownload(handle, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        os.replace(tmp, path)
        return path

    def read_json(self, file_id: str) -> dict[str, Any]:
        path = WORK_ROOT / "_status_download.json"
        self.download(file_id, path)
        return json.loads(path.read_text(encoding="utf-8"))

    def list_files(self, folder_id: str) -> list[dict[str, Any]]:
        query = f"'{folder_id}' in parents and trashed = false"
        files: list[dict[str, Any]] = []
        token = None
        while True:
            response = (
                self.service.files()
                .list(
                    q=query,
                    spaces="drive",
                    fields="nextPageToken, files(id,name,mimeType,size,modifiedTime)",
                    pageSize=1000,
                    pageToken=token,
                    supportsAllDrives=True,
                )
                .execute()
            )
            files.extend(response.get("files", []))
            token = response.get("nextPageToken")
            if not token:
                break
        return files

    def update_json(self, file_id: str, payload: dict[str, Any]) -> None:
        self.update_text(file_id, json.dumps(payload, indent=2), "application/json")

    def update_text(self, file_id: str, text: str, mime: str) -> None:
        media = MediaFileUpload(
            _write_temp(text.encode("utf-8"), "txt"),
            mimetype=mime,
            resumable=False,
        )
        self.service.files().update(fileId=file_id, media_body=media).execute()

    def upload_file(
        self,
        path: Path,
        name: str,
        parent_id: str,
        mime: str,
        existing_id: str | None = None,
    ) -> dict[str, Any]:
        media = MediaFileUpload(str(path), mimetype=mime, resumable=True, chunksize=16 * 1024 * 1024)
        if existing_id:
            return (
                self.service.files()
                .update(fileId=existing_id, media_body=media, fields="id,name,size")
                .execute()
            )
        return (
            self.service.files()
            .create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id,name,size,webViewLink",
            )
            .execute()
        )

    def delete(self, file_id: str) -> None:
        try:
            self.service.files().delete(fileId=file_id).execute()
        except Exception:
            pass


def _write_temp(data: bytes, suffix: str) -> str:
    path = WORK_ROOT / f"_upload_{uuid.uuid4().hex}.{suffix}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return str(path)


class Status:
    def __init__(self, drive: Drive, file_id: str, job_id: str, total_frames: int, config: dict[str, Any]):
        self.drive = drive
        self.file_id = file_id
        self.last_flush = 0.0
        self.state: dict[str, Any] = {
            "job_id": job_id,
            "status": "preparing",
            "message": "Preparing Colab runtime",
            "session_id": uuid.uuid4().hex,
            "updated_at": now_iso(),
            "started_at": now_iso(),
            "completed_at": None,
            "total_frames": total_frames,
            "completed_frames": 0,
            "failed_frames": 0,
            "current_frame": None,
            "progress": 0.0,
            "missing_frames": [],
            "completed_frame_numbers": [],
            "gpu": None,
            "render": None,
            "blender_version": config.get("blender_version"),
            "output_format": config["output_format"],
            "frame_start": config["frame_start"],
            "frame_end": config["frame_end"],
            "final_video_file_id": None,
            "final_video_url": None,
            "warnings": [],
        }

    def update(self, **fields: Any) -> None:
        self.state.update(fields)
        self.state["updated_at"] = now_iso()
        if self.state.get("total_frames"):
            self.state["progress"] = round(
                100.0
                * int(self.state.get("completed_frames") or 0)
                / int(self.state["total_frames"]),
                2,
            )
        self.flush(force=True)

    def flush(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self.last_flush < 3.0:
            return
        self.last_flush = now
        self.state["updated_at"] = now_iso()
        try:
            self.drive.update_json(self.file_id, self.state)
        except Exception as exc:
            log(f"Could not update Drive status yet: {type(exc).__name__}: {exc}")

    def complete(self, **fields: Any) -> None:
        self.state.update(fields)
        self.state.update(
            {
                "status": "completed",
                "progress": 100.0,
                "current_frame": None,
                "completed_frames": self.state["total_frames"],
                "missing_frames": [],
                "completed_at": now_iso(),
                "updated_at": now_iso(),
            }
        )
        self.flush(force=True)

    def fail(self, error: str) -> None:
        self.state.update(
            {
                "status": "failed",
                "error": error,
                "message": "Render failed in Colab",
                "current_frame": None,
                "updated_at": now_iso(),
                "completed_at": now_iso(),
            }
        )
        self.flush(force=True)


def ensure_blender(version: str, download_url: str) -> Path:
    BLENDER_ROOT.mkdir(parents=True, exist_ok=True)
    target = BLENDER_ROOT / f"blender-{version}"
    executable = target / "blender"
    if executable.is_file():
        return executable
    archive = BLENDER_ROOT / f"blender-{version}.tar.xz"
    if not archive.is_file() or archive.stat().st_size < 50 * 1024 * 1024:
        log(f"Downloading Blender {version} (this takes a few minutes)…")
        tmp = archive.with_suffix(".part")
        with urllib.request.urlopen(download_url, timeout=120) as response, tmp.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        os.replace(tmp, archive)
    log("Extracting Blender…")
    with tarfile.open(archive, "r:xz") as bundle:
        root = target.resolve()
        for member in bundle.getmembers():
            destination = (target / member.name).resolve()
            if root not in destination.parents and destination != root:
                raise RuntimeError("Blender archive contains an unsafe path")
        bundle.extractall(target)
    if not executable.is_file():
        candidates = sorted(target.glob("*/blender"))
        if not candidates:
            raise RuntimeError("Blender archive did not contain the blender executable")
        executable = candidates[0]
    executable.chmod(0o755)
    return executable


def blender_works(executable: Path) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [str(executable), "--version"],
            capture_output=True,
            text=True,
            timeout=90,
        )
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode == 0, output[-4000:]


def ensure_blender_dependencies(executable: Path) -> None:
    ok, output = blender_works(executable)
    if ok:
        return
    log("Blender could not start; installing common headless Linux libraries…")
    subprocess.run(["apt-get", "update", "-qq"], check=False, timeout=600)
    subprocess.run(
        ["apt-get", "install", "-y", "-qq", *APT_PACKAGES],
        check=False,
        timeout=900,
    )
    ok, output = blender_works(executable)
    if not ok:
        raise RuntimeError(f"Blender still cannot start after installing libraries:\n{output}")


def install_ffmpeg() -> None:
    if shutil.which("ffmpeg"):
        return
    log("FFmpeg not found; installing…")
    subprocess.run(["apt-get", "update", "-qq"], check=False, timeout=600)
    subprocess.run(["apt-get", "install", "-y", "-qq", "ffmpeg"], check=False, timeout=900)


def main(config_path: str = "/content/renderfarm_job.json") -> dict[str, Any]:
    config = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    job_id = config["job_id"]
    output_format = config["output_format"]
    frame_start = int(config["frame_start"])
    frame_end = int(config["frame_end"])
    total = frame_end - frame_start + 1
    expected = [frame_name(frame, output_format, frame_end) for frame in range(frame_start, frame_end + 1)]
    drive = Drive()
    status = Status(drive, config["status_file_id"], job_id, total, config)
    status.flush(force=True)
    log(f"Starting job {job_id} · frames {frame_start}-{frame_end} · {output_format}")
    status.update(
        status="preparing",
        message="Downloading project and checking Google Drive",
        blender_version=config.get("blender_version"),
    )

    try:
        job_root = WORK_ROOT / job_id
        project_dir = job_root / "project"
        frames_dir = job_root / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        log_path = job_root / "render.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.touch(exist_ok=True)

        # Download and safely extract the project bundle.
        if not (project_dir / config["blend_relative_path"]).is_file():
            bundle_path = job_root / "input.zip"
            log("Downloading project bundle from Drive…")
            drive.download(config["bundle_file_id"], bundle_path)
            log("Extracting project bundle…")
            safe_extract_zip(bundle_path, project_dir)
            bundle_path.unlink(missing_ok=True)
        blend_path = (project_dir / config["blend_relative_path"]).resolve()
        if not blend_path.is_file():
            raise RuntimeError(f"Blend file missing from bundle: {config['blend_relative_path']}")

        worker_path = job_root / "render_worker.py"
        if not worker_path.is_file():
            drive.download(config["worker_file_id"], worker_path)

        # Restore already completed frames so an interrupted job can resume.
        remote = {item["name"]: item for item in drive.list_files(config["frames_folder_id"])}
        restored = 0
        for name in expected:
            local = frames_dir / name
            if valid_image(local, output_format):
                restored += 1
                continue
            item = remote.get(name)
            if not item:
                continue
            log(f"Restoring completed frame {name} from Drive")
            tmp = local.with_suffix(local.suffix + ".restore")
            try:
                drive.download(item["id"], tmp)
                if valid_image(tmp, output_format):
                    os.replace(tmp, local)
                    restored += 1
                else:
                    tmp.unlink(missing_ok=True)
                    drive.delete(item["id"])
                    remote.pop(name, None)
            except Exception as exc:
                tmp.unlink(missing_ok=True)
                log(f"Could not restore {name}: {type(exc).__name__}: {exc}")
        if restored:
            log(f"Resumed with {restored} existing frame(s)")
            status.update(
                message=f"Resumed with {restored} existing frame(s)",
                completed_frames=restored,
                completed_frame_numbers=sorted(
                    frame for frame, name in zip(range(frame_start, frame_end + 1), expected) if (frames_dir / name).is_file()
                ),
            )

        # Install the selected Blender build.
        executable = ensure_blender(config["blender_version"], config["blender_download_url"])
        ensure_blender_dependencies(executable)
        install_ffmpeg()
        version_proc = subprocess.run([str(executable), "--version"], capture_output=True, text=True, timeout=90)
        blender_version = (version_proc.stdout or "").splitlines()[0] if version_proc.stdout else config["blender_version"]
        log(f"Using {blender_version}")

        worker_config = {
            "job_id": job_id,
            "blend_path": str(blend_path),
            "output_dir": str(frames_dir),
            "manifest_path": str(job_root / "manifest.json"),
            "frame_start": frame_start,
            "frame_end": frame_end,
            "fps": int(config.get("fps", 24)),
            "resolution_x": int(config.get("resolution_x", 1920)),
            "resolution_y": int(config.get("resolution_y", 1080)),
            "resolution_percentage": int(config.get("resolution_percentage", 100)),
            "output_format": output_format,
            "engine": config["engine"],
            "device": config["device"],
            "allow_cpu_fallback": bool(config.get("allow_cpu_fallback", True)),
            "samples": int(config["samples"]),
            "denoise": bool(config.get("denoise", True)),
            "acknowledge_missing_assets": bool(config.get("acknowledge_missing_assets", False)),
            "max_frame_retries": int(config.get("max_frame_retries", 2)),
        }
        worker_config_path = job_root / "worker_config.json"
        worker_config_path.write_text(json.dumps(worker_config, indent=2), encoding="utf-8")

        env = os.environ.copy()
        env["BLENDER_USER_CONFIG"] = str(job_root / "blender-config")
        env["BLENDER_USER_SCRIPTS"] = str(job_root / "blender-scripts")
        Path(env["BLENDER_USER_CONFIG"]).mkdir(parents=True, exist_ok=True)
        Path(env["BLENDER_USER_SCRIPTS"]).mkdir(parents=True, exist_ok=True)
        command = [
            str(executable),
            "--background",
            "--factory-startup",
            "-Y",
            "--python-exit-code",
            "1",
            "--python",
            str(worker_path),
            "--",
            "--config",
            str(worker_config_path),
        ]
        status.update(status="rendering", message="Rendering in Colab", blender_version=blender_version)
        log("Starting Blender render")
        with log_path.open("a", encoding="utf-8") as log_file:
            log_file.write(" ".join(command) + "\n")
            log_file.flush()
            process = subprocess.Popen(
                command,
                cwd=str(job_root),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )

            # Only names that are both valid locally and present on Drive can be skipped.
            remote_names = {
                name
                for name in expected
                if name in remote and valid_image(frames_dir / name, output_format)
            }
            last_status = 0.0
            last_log = 0.0
            last_manifest = 0.0
            interrupted = False
            try:
                while process.poll() is None:
                    now = time.monotonic()
                    if now - last_manifest >= 2:
                        last_manifest = now
                        manifest_path = job_root / "manifest.json"
                        manifest = {}
                        if manifest_path.is_file():
                            try:
                                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                            except Exception:
                                manifest = {}
                        if manifest:
                            status.state["gpu"] = manifest.get("gpu")
                            status.state["render"] = manifest.get("render")
                            status.state["blender_version"] = manifest.get("blender_version") or status.state.get("blender_version")
                            status.state["failed_frames"] = int(manifest.get("failed_frames") or 0)
                            status.state["current_frame"] = manifest.get("current_frame")
                            status.state["completed_frames"] = int(manifest.get("completed_frames") or 0)
                            status.state["completed_frame_numbers"] = sorted(
                                int(frame)
                                for frame, entry in (manifest.get("frames") or {}).items()
                                if entry.get("status") == "completed"
                            )
                            status.state["missing_frames"] = manifest.get("missing_frames") or []
                            status.state["message"] = (
                                f"Rendering frame {manifest.get('current_frame')}"
                                if manifest.get("current_frame")
                                else "Rendering frames in Colab"
                            )
                            status.flush()
                        # Upload newly completed frames as soon as possible.
                        for name in expected:
                            if name in remote_names:
                                continue
                            local = frames_dir / name
                            if not valid_image(local, output_format):
                                continue
                            try:
                                item = drive.upload_file(
                                    local,
                                    name,
                                    config["frames_folder_id"],
                                    FORMAT_MIME[output_format],
                                    remote.get(name, {}).get("id"),
                                )
                                remote[name] = item
                                remote_names.add(name)
                                log(f"Uploaded {name}")
                            except Exception as exc:
                                log(f"Frame upload failed for {name}: {type(exc).__name__}: {exc}")
                    if now - last_log >= LOG_INTERVAL:
                        last_log = now
                        _upload_log(drive, config["log_file_id"], log_path)
                    if now - last_status >= STATUS_INTERVAL:
                        last_status = now
                        status.flush()
                    time.sleep(2)
            except KeyboardInterrupt:
                interrupted = True
                log("Interrupted; stopping Blender. Completed frames remain on Drive.")
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            returncode = process.wait()

        # Upload everything the worker produced, including frames completed just before exit.
        for name in expected:
            local = frames_dir / name
            if not valid_image(local, output_format):
                continue
            try:
                item = drive.upload_file(
                    local,
                    name,
                    config["frames_folder_id"],
                    FORMAT_MIME[output_format],
                    remote.get(name, {}).get("id"),
                )
                remote[name] = item
            except Exception as exc:
                log(f"Final upload failed for {name}: {type(exc).__name__}: {exc}")
        _upload_log(drive, config["log_file_id"], log_path)

        manifest_path = job_root / "manifest.json"
        manifest = {}
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                manifest = {}
        if manifest.get("gpu"):
            status.state["gpu"] = manifest["gpu"]
        if manifest.get("render"):
            status.state["render"] = manifest["render"]

        remote_after = {item["name"] for item in drive.list_files(config["frames_folder_id"])}
        missing = [name for name in expected if name not in remote_after]
        completed_numbers = sorted(
            frame
            for frame, name in zip(range(frame_start, frame_end + 1), expected)
            if name in remote_after
        )
        status.state["completed_frames"] = len(completed_numbers)
        status.state["completed_frame_numbers"] = completed_numbers
        status.state["missing_frames"] = missing
        status.flush()

        if interrupted:
            status.update(
                status="paused",
                message="Colab execution was interrupted; reopen the notebook and run all cells to resume",
                current_frame=None,
            )
            return status.state

        if returncode != 0 or missing:
            detail = (manifest.get("error") if manifest else None) or f"Blender exited with code {returncode}"
            if missing:
                detail += f"; {len(missing)} frame(s) missing on Drive: {', '.join(missing[:12])}"
            raise RuntimeError(detail)

        status.update(status="uploading", message="Uploading final video and render information", current_frame=None)
        final_video_id = None
        final_video_url = None
        if (
            bool(config.get("assemble_video", True))
            and total > 1
            and output_format in {"PNG", "JPEG"}
            and shutil.which("ffmpeg")
        ):
            try:
                video_path = job_root / f"render_{job_id[-8:]}.mp4"
                width = max(4, len(str(frame_end)))
                pattern = f"frame_%0{width}d{FORMAT_EXT[output_format]}"
                ffmpeg_cmd = [
                    "ffmpeg",
                    "-hide_banner",
                    "-y",
                    "-framerate",
                    str(int(config.get("fps", 24))),
                    "-start_number",
                    str(frame_start),
                    "-i",
                    str(frames_dir / pattern),
                    "-frames:v",
                    str(total),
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
                    str(video_path),
                ]
                log("Assembling MP4 with FFmpeg…")
                result = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=3600)
                with log_path.open("a", encoding="utf-8") as log_file:
                    log_file.write("\n--- FFmpeg ---\n" + (result.stderr or "")[-12000:] + "\n")
                if result.returncode == 0 and video_path.is_file():
                    existing = _find_by_name(drive, config["final_folder_id"], video_path.name)
                    uploaded = drive.upload_file(
                        video_path,
                        video_path.name,
                        config["final_folder_id"],
                        "video/mp4",
                        existing.get("id") if existing else None,
                    )
                    final_video_id = uploaded["id"]
                    final_video_url = f"https://drive.google.com/file/d/{final_video_id}/view"
                    status.state["warnings"] = list(status.state.get("warnings") or [])
                else:
                    status.state["warnings"] = list(status.state.get("warnings") or []) + [
                        "FFmpeg could not assemble the MP4; rendered frames are available on Drive"
                    ]
            except Exception as exc:
                status.state["warnings"] = list(status.state.get("warnings") or []) + [
                    f"FFmpeg assembly failed: {type(exc).__name__}: {exc}"
                ]
                log(f"FFmpeg assembly failed: {exc}")

        render_info = {
            "job_id": job_id,
            "job_name": config.get("job_name"),
            "project": config.get("project_name"),
            "provider": "colab",
            "session_id": status.state.get("session_id"),
            "render": status.state.get("render"),
            "gpu": status.state.get("gpu"),
            "blender_version": status.state.get("blender_version"),
            "frames": {
                "start": frame_start,
                "end": frame_end,
                "total": total,
                "format": output_format,
                "completed": completed_numbers,
            },
            "warnings": status.state.get("warnings") or [],
            "generated_at": now_iso(),
        }
        info_path = job_root / "render_info.json"
        info_path.write_text(json.dumps(render_info, indent=2), encoding="utf-8")
        existing_info = _find_by_name(drive, config["info_folder_id"], "render_info.json")
        drive.upload_file(
            info_path,
            "render_info.json",
            config["info_folder_id"],
            "application/json",
            existing_info.get("id") if existing_info else None,
        )
        existing_log = _find_by_name(drive, config["info_folder_id"], "render.log")
        drive.upload_file(
            log_path,
            "render.log",
            config["info_folder_id"],
            "text/plain",
            existing_log.get("id") if existing_log else None,
        )
        _upload_log(drive, config["log_file_id"], log_path)
        status.complete(
            message="Render completed in Colab and uploaded to Google Drive",
            final_video_file_id=final_video_id,
            final_video_url=final_video_url,
        )
        log("Job completed successfully")
        return status.state
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        log(error)
        traceback.print_exc()
        try:
            status.fail(error)
        except Exception:
            pass
        raise


def _find_by_name(drive: Drive, folder_id: str, name: str) -> dict[str, Any] | None:
    for item in drive.list_files(folder_id):
        if item.get("name") == name:
            return item
    return None


def _upload_log(drive: Drive, file_id: str, log_path: Path) -> None:
    try:
        if not log_path.is_file():
            return
        data = log_path.read_bytes()
        tail = data[-1_500_000:]
        path = WORK_ROOT / "_renderfarm_log_tail.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(tail)
        drive.upload_file(path, "render.log", "", "text/plain", file_id)
    except Exception as exc:
        log(f"Log upload failed: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/content/renderfarm_job.json")
