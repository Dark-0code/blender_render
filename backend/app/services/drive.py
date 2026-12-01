"""Google Drive OAuth and file operations.

The backend only stores encrypted OAuth credentials. Access tokens are never
sent to the frontend. Files are created without public permissions.
"""

from __future__ import annotations

import io
import json
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from google.api_core.exceptions import GoogleAPIError
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google.oauth2.credentials import Credentials as GoogleCredentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload, MediaIoBaseUpload
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import AppSetting, Job, OAuthState, OAuthToken, utcnow
from .paths import sanitize_folder_name
from .security import decrypt_secret, encrypt_secret, new_oauth_state, oauth_state_expiry

DRIVE_SCOPES = [
    "https://www.googleapis.com/auth/drive.file",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
    "openid",
    "email",
]
FOLDER_MIME = "application/vnd.google-apps.folder"
NOTEBOOK_MIME = "application/x-ipynb+json"
ROOT_SETTING = "drive_root_folder"


class DriveError(RuntimeError):
    pass


class DriveNotConfigured(DriveError):
    pass


class DriveNotConnected(DriveError):
    pass


def _client_config() -> dict[str, Any]:
    if not settings.google_configured:
        raise DriveNotConfigured(
            "Google OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env."
        )
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_redirect_uri],
        }
    }


def _flow() -> Flow:
    return Flow.from_client_config(
        _client_config(),
        scopes=DRIVE_SCOPES,
        redirect_uri=settings.google_redirect_uri,
    )


def _get_token_row(db: Session) -> OAuthToken | None:
    return db.get(OAuthToken, "google")


def has_google_token(db: Session) -> bool:
    return _get_token_row(db) is not None


def _save_credentials(db: Session, creds: Credentials, account_email: str | None = None) -> None:
    row = _get_token_row(db) or OAuthToken(provider="google")
    row.encrypted_token = encrypt_secret(creds.to_json())
    row.scopes = list(creds.scopes or DRIVE_SCOPES)
    if account_email:
        row.account_email = account_email
    row.updated_at = utcnow()
    db.merge(row)
    db.commit()


def get_credentials(db: Session, refresh: bool = True) -> Credentials:
    if not settings.google_configured:
        raise DriveNotConfigured(
            "Google OAuth is not configured. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to .env."
        )
    row = _get_token_row(db)
    if not row:
        raise DriveNotConnected("Google Drive is not connected")
    try:
        creds = Credentials.from_authorized_user_info(
            json.loads(decrypt_secret(row.encrypted_token)), scopes=DRIVE_SCOPES
        )
    except Exception as exc:
        raise DriveNotConnected(f"Stored Google credentials are unreadable: {exc}") from exc
    if refresh and (not creds.valid or creds.expired):
        if not creds.refresh_token:
            raise DriveNotConnected("Google credentials expired and no refresh token is available")
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise DriveNotConnected(
                "Google authorization expired or was revoked. Reconnect Google Drive."
            ) from exc
        _save_credentials(db, creds)
    return creds


def create_auth_url(db: Session) -> tuple[str, str]:
    flow = _flow()
    auth_url, state = flow.authorization_url(
        access_type="offline",
        prompt="consent",
        include_granted_scopes="true",
    )
    db.execute(delete(OAuthState).where(OAuthState.created_at < utcnow() - timedelta(hours=1)))
    db.merge(OAuthState(state=state, created_at=utcnow()))
    db.commit()
    return auth_url, state


def finish_oauth(db: Session, state: str, code: str) -> str | None:
    row = db.get(OAuthState, state)
    if not row:
        raise DriveError("OAuth state is invalid or has expired. Start the connection again.")
    if row.created_at.tzinfo is None:
        created = row.created_at.replace(tzinfo=timezone.utc)
    else:
        created = row.created_at
    if created < utcnow() - timedelta(minutes=30):
        db.delete(row)
        db.commit()
        raise DriveError("OAuth state has expired. Start the connection again.")
    flow = _flow()
    try:
        flow.fetch_token(code=code)
    except Exception as exc:
        db.delete(row)
        db.commit()
        raise DriveError(f"Google rejected the authorization code: {exc}") from exc
    creds = flow.credentials
    email = None
    try:
        service = build("drive", "v3", credentials=creds, cache_discovery=False)
        about = _execute(service.about().get(fields="user(displayName,emailAddress)"))
        email = about.get("user", {}).get("emailAddress")
    except Exception:
        pass
    _save_credentials(db, creds, email)
    db.delete(row)
    db.commit()
    return email


def disconnect(db: Session) -> None:
    row = _get_token_row(db)
    if row:
        db.delete(row)
        db.commit()


def _execute(request, attempts: int = 4):
    delay = 1.0
    for attempt in range(attempts):
        try:
            return request.execute()
        except HttpError as exc:
            status = getattr(exc.resp, "status", 0)
            if status in {429, 500, 502, 503, 504} and attempt + 1 < attempts:
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except (BrokenPipeError, ConnectionError, TimeoutError):
            if attempt + 1 < attempts:
                time.sleep(delay)
                delay *= 2
                continue
            raise


def _setting(db: Session, key: str) -> dict[str, Any] | None:
    row = db.get(AppSetting, key)
    return row.value if row else None


def _set_setting(db: Session, key: str, value: dict[str, Any]) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
        row.updated_at = utcnow()
    else:
        row = AppSetting(key=key, value=value)
        db.add(row)
    db.commit()


def _q(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def folder_url(folder_id: str) -> str:
    return f"https://drive.google.com/drive/folders/{folder_id}"


def file_url(file_id: str) -> str:
    return f"https://drive.google.com/file/d/{file_id}/view"


@dataclass
class JobDriveFolders:
    root_id: str
    root_name: str
    project_folder_id: str
    run_folder_id: str
    run_folder_url: str
    frames_folder_id: str
    final_folder_id: str
    info_folder_id: str
    internal_folder_id: str
    status_file_id: str
    log_file_id: str


class DriveClient:
    def __init__(self, db: Session):
        self.db = db
        self.creds = get_credentials(db)
        self.service = build("drive", "v3", credentials=self.creds, cache_discovery=False)

    def _root_setting(self) -> dict[str, Any] | None:
        return _setting(self.db, ROOT_SETTING)

    def ensure_root(self) -> dict[str, Any]:
        current = self._root_setting()
        if current and current.get("id"):
            try:
                folder = _execute(
                    self.service.files().get(
                        fileId=current["id"],
                        fields="id,name,mimeType,trashed",
                        supportsAllDrives=True,
                    )
                )
                if folder.get("mimeType") == FOLDER_MIME and not folder.get("trashed"):
                    return folder
            except HttpError as exc:
                if getattr(exc.resp, "status", 0) not in {404, 403}:
                    raise
            _set_setting(self.db, ROOT_SETTING, {})
        name = sanitize_folder_name(settings.drive_root_folder_name, "Blender Renders")
        existing = self.find_child("root", name, FOLDER_MIME)
        folder = existing or self.create_folder(name, "root")
        _set_setting(
            self.db,
            ROOT_SETTING,
            {"id": folder["id"], "name": folder["name"], "url": folder_url(folder["id"])},
        )
        return folder

    def select_root(self, folder_id: str) -> dict[str, Any]:
        folder = _execute(
            self.service.files().get(
                fileId=folder_id,
                fields="id,name,mimeType,trashed",
                supportsAllDrives=True,
            )
        )
        if folder.get("mimeType") != FOLDER_MIME or folder.get("trashed"):
            raise DriveError("The selected Google Drive item is not a folder")
        _set_setting(
            self.db,
            ROOT_SETTING,
            {"id": folder["id"], "name": folder["name"], "url": folder_url(folder["id"])},
        )
        return folder

    def create_root(self, name: str) -> dict[str, Any]:
        folder = self.create_folder(sanitize_folder_name(name, settings.drive_root_folder_name), "root")
        _set_setting(
            self.db,
            ROOT_SETTING,
            {"id": folder["id"], "name": folder["name"], "url": folder_url(folder["id"])},
        )
        return folder

    def list_folders(self, parent_id: str = "root") -> list[dict[str, Any]]:
        if parent_id != "root":
            _execute(
                self.service.files().get(
                    fileId=parent_id,
                    fields="id,mimeType,trashed",
                    supportsAllDrives=True,
                )
            )
        query = (
            f"'{_q(parent_id)}' in parents and mimeType = '{FOLDER_MIME}' "
            "and trashed = false"
        )
        files: list[dict[str, Any]] = []
        page_token = None
        while True:
            response = _execute(
                self.service.files().list(
                    q=query,
                    spaces="drive",
                    fields="nextPageToken, files(id,name,parents,mimeType)",
                    pageSize=200,
                    pageToken=page_token,
                    orderBy="name_natural",
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=False,
                )
            )
            files.extend(response.get("files", []))
            page_token = response.get("nextPageToken")
            if not page_token:
                break
        return files

    def create_folder(self, name: str, parent_id: str) -> dict[str, Any]:
        metadata = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent_id]}
        return _execute(
            self.service.files().create(
                body=metadata,
                fields="id,name,mimeType,webViewLink",
                supportsAllDrives=True,
            )
        )

    def find_child(self, parent_id: str, name: str, mime_type: str | None = None) -> dict[str, Any] | None:
        query = f"'{_q(parent_id)}' in parents and name = '{_q(name)}' and trashed = false"
        if mime_type:
            query += f" and mimeType = '{_q(mime_type)}'"
        response = _execute(
            self.service.files().list(
                q=query,
                spaces="drive",
                fields="files(id,name,mimeType,webViewLink,size,modifiedTime)",
                pageSize=10,
                supportsAllDrives=True,
                includeItemsFromAllDrives=False,
            )
        )
        files = response.get("files", [])
        return files[0] if files else None

    def ensure_child_folder(self, parent_id: str, name: str) -> dict[str, Any]:
        existing = self.find_child(parent_id, name, FOLDER_MIME)
        if existing:
            return existing
        return self.create_folder(name, parent_id)

    def list_files(self, parent_id: str) -> list[dict[str, Any]]:
        query = f"'{_q(parent_id)}' in parents and trashed = false"
        files: list[dict[str, Any]] = []
        page_token = None
        while True:
            response = _execute(
                self.service.files().list(
                    q=query,
                    spaces="drive",
                    fields="nextPageToken, files(id,name,mimeType,size,modifiedTime,webViewLink)",
                    pageSize=1000,
                    pageToken=page_token,
                    orderBy="name_natural",
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=False,
                )
            )
            files.extend(response.get("files", []))
            page_token = response.get("nextPageToken")
            if not page_token:
                break
        return files

    def create_job_folders(self, project_name: str, job_id: str, when: datetime | None = None) -> JobDriveFolders:
        root = self.ensure_root()
        project_name = sanitize_folder_name(project_name, "Untitled")
        project = self.ensure_child_folder(root["id"], project_name)
        when = when or utcnow()
        short = job_id.split("_")[-1][:8]
        run_name = f"{when.strftime('%Y-%m-%d')}_{short}"
        run = self.ensure_child_folder(project["id"], run_name)
        frames = self.ensure_child_folder(run["id"], "Frames")
        final = self.ensure_child_folder(run["id"], "Final Video")
        info = self.ensure_child_folder(run["id"], "Render Information")
        internal_root = self.ensure_child_folder(root["id"], "_renderfarm")
        jobs_root = self.ensure_child_folder(internal_root["id"], "jobs")
        internal = self.ensure_child_folder(jobs_root["id"], job_id)
        status = self.find_child(internal["id"], "status.json", "application/json")
        if not status:
            status = self.upload_bytes(
                json.dumps({"status": "queued", "job_id": job_id}).encode("utf-8"),
                "status.json",
                internal["id"],
                "application/json",
            )
        log = self.find_child(internal["id"], "render.log", "text/plain")
        if not log:
            log = self.upload_bytes(
                b"Renderfarm job log\n",
                "render.log",
                internal["id"],
                "text/plain",
            )
        return JobDriveFolders(
            root_id=root["id"],
            root_name=root["name"],
            project_folder_id=project["id"],
            run_folder_id=run["id"],
            run_folder_url=folder_url(run["id"]),
            frames_folder_id=frames["id"],
            final_folder_id=final["id"],
            info_folder_id=info["id"],
            internal_folder_id=internal["id"],
            status_file_id=status["id"],
            log_file_id=log["id"],
        )

    def upload_bytes(
        self,
        data: bytes,
        name: str,
        parent_id: str,
        mime_type: str,
        resumable: bool = False,
    ) -> dict[str, Any]:
        media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime_type, resumable=resumable)
        return _execute(
            self.service.files().create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id,name,mimeType,size,webViewLink,modifiedTime",
                supportsAllDrives=True,
            )
        )

    def upload_text(self, text: str, name: str, parent_id: str, mime_type: str) -> dict[str, Any]:
        return self.upload_bytes(text.encode("utf-8"), name, parent_id, mime_type)

    def update_text_file(self, file_id: str, text: str, mime_type: str = "application/json") -> dict[str, Any]:
        media = MediaIoBaseUpload(io.BytesIO(text.encode("utf-8")), mimetype=mime_type, resumable=False)
        return _execute(
            self.service.files().update(
                fileId=file_id,
                media_body=media,
                fields="id,name,modifiedTime",
                supportsAllDrives=True,
            )
        )

    def upsert_text(self, parent_id: str, name: str, text: str, mime_type: str) -> dict[str, Any]:
        existing = self.find_child(parent_id, name)
        if existing:
            return self.update_text_file(existing["id"], text, mime_type)
        return self.upload_text(text, name, parent_id, mime_type)

    def update_path(self, file_id: str, path: Path, mime_type: str) -> dict[str, Any]:
        if not path.is_file():
            raise DriveError(f"Cannot upload missing file: {path}")
        media = MediaFileUpload(str(path), mimetype=mime_type, resumable=True, chunksize=8 * 1024 * 1024)
        return _execute(
            self.service.files().update(
                fileId=file_id,
                media_body=media,
                fields="id,name,mimeType,size,webViewLink,modifiedTime",
                supportsAllDrives=True,
            )
        )

    def upsert_path(self, parent_id: str, name: str, path: Path, mime_type: str) -> dict[str, Any]:
        existing = self.find_child(parent_id, name)
        if existing:
            return self.update_path(existing["id"], path, mime_type)
        return self.upload_path(path, name, parent_id, mime_type)

    def upload_path(
        self,
        path: Path,
        name: str,
        parent_id: str,
        mime_type: str,
        progress: Callable[[int], None] | None = None,
    ) -> dict[str, Any]:
        if not path.is_file():
            raise DriveError(f"Cannot upload missing file: {path}")
        media = MediaFileUpload(str(path), mimetype=mime_type, resumable=True, chunksize=8 * 1024 * 1024)
        request = self.service.files().create(
            body={"name": name, "parents": [parent_id]},
            media_body=media,
            fields="id,name,mimeType,size,webViewLink,modifiedTime",
            supportsAllDrives=True,
        )
        response = None
        attempts = 0
        while response is None:
            try:
                status, response = request.next_chunk()
                if status and progress:
                    progress(int(status.progress() * 100))
            except HttpError as exc:
                code = getattr(exc.resp, "status", 0)
                attempts += 1
                if code in {429, 500, 502, 503, 504} and attempts <= 4:
                    time.sleep(2**attempts)
                    continue
                raise
        if progress:
            progress(100)
        return response

    def read_bytes(self, file_id: str) -> bytes:
        request = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buffer.getvalue()

    def read_json(self, file_id: str) -> dict[str, Any]:
        try:
            return json.loads(self.read_bytes(file_id).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise DriveError(f"Drive file {file_id} is not valid JSON") from exc

    def read_text(self, file_id: str, limit: int = 512_000) -> str:
        data = self.read_bytes(file_id)
        return data[-limit:].decode("utf-8", errors="replace")

    def file_metadata(self, file_id: str) -> dict[str, Any]:
        return _execute(
            self.service.files().get(
                fileId=file_id,
                fields="id,name,mimeType,size,modifiedTime,webViewLink,trashed",
                supportsAllDrives=True,
            )
        )

    def delete_file(self, file_id: str) -> None:
        try:
            _execute(self.service.files().delete(fileId=file_id, supportsAllDrives=True))
        except HttpError as exc:
            if getattr(exc.resp, "status", 0) != 404:
                raise

    def upload_artifacts(
        self,
        job: Job,
        frames_dir: Path,
        final_video: Path | None,
        render_info: dict[str, Any],
        log_path: Path | None,
        folders: JobDriveFolders,
        progress: Callable[[str, int, int], None] | None = None,
    ) -> dict[str, Any]:
        existing = {item["name"] for item in self.list_files(folders.frames_folder_id)}
        frame_files = sorted(frames_dir.glob("frame_*"))
        total = len(frame_files)
        uploaded = 0
        skipped = 0
        for index, path in enumerate(frame_files, start=1):
            if path.name in existing:
                skipped += 1
            else:
                mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
                if path.suffix.lower() == ".exr":
                    mime = "image/x-exr"
                self.upload_path(path, path.name, folders.frames_folder_id, mime)
                uploaded += 1
            if progress:
                progress(path.name, index, total)
        info_file = self.upload_text(
            json.dumps(render_info, indent=2),
            "render_info.json",
            folders.info_folder_id,
            "application/json",
        )
        log_file = None
        if log_path and log_path.is_file():
            log_file = self.upload_path(log_path, "render.log", folders.info_folder_id, "text/plain")
        video_file = None
        if final_video and final_video.is_file():
            video_file = self.upload_path(final_video, final_video.name, folders.final_folder_id, "video/mp4")
        return {
            "frames_uploaded": uploaded,
            "frames_skipped": skipped,
            "frames_total": total,
            "info_file_id": info_file["id"],
            "log_file_id": log_file["id"] if log_file else None,
            "video_file_id": video_file["id"] if video_file else None,
            "video_url": file_url(video_file["id"]) if video_file else None,
        }


def drive_status(db: Session) -> dict[str, Any]:
    row = _get_token_row(db)
    root = _setting(db, ROOT_SETTING) or {}
    status: dict[str, Any] = {
        "configured": settings.google_configured,
        "connected": False,
        "account_email": row.account_email if row else None,
        "scopes": list(row.scopes or []) if row else [],
        "root_folder_id": root.get("id"),
        "root_folder_url": root.get("url") or (folder_url(root["id"]) if root.get("id") else None),
        "root_folder_name": root.get("name"),
        "error": None,
        "redirect_uri": settings.google_redirect_uri if settings.google_configured else None,
    }
    if not settings.google_configured:
        status["error"] = "GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set"
        return status
    if not row:
        return status
    try:
        creds = get_credentials(db, refresh=False)
        status["connected"] = bool(creds.refresh_token or creds.valid)
        if creds.expired and creds.refresh_token:
            # Refresh only when needed so status calls stay fast.
            get_credentials(db, refresh=True)
        if not status["account_email"]:
            try:
                service = build("drive", "v3", credentials=creds, cache_discovery=False)
                about = _execute(service.about().get(fields="user(displayName,emailAddress)"))
                email = about.get("user", {}).get("emailAddress")
                if email:
                    row.account_email = email
                    db.commit()
                    status["account_email"] = email
            except Exception:
                pass
    except DriveError as exc:
        status["connected"] = False
        status["error"] = str(exc)
    except Exception as exc:
        status["connected"] = False
        status["error"] = f"{type(exc).__name__}: {exc}"
    return status
