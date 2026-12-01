"""Google Drive OAuth and folder selection routes."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..schemas import (
    DriveAuthUrlOut,
    DriveCreateFolderRequest,
    DriveFolder,
    DriveFolderList,
    DriveSelectFolderRequest,
    DriveStatusOut,
    MessageOut,
)
from ..services.drive import (
    DriveClient,
    DriveError,
    DriveNotConfigured,
    create_auth_url,
    disconnect,
    drive_status,
    finish_oauth,
)

router = APIRouter(prefix="/api/drive", tags=["drive"])


def _status(db: Session) -> DriveStatusOut:
    return DriveStatusOut(**drive_status(db))


def _drive_error(exc: Exception) -> HTTPException:
    if isinstance(exc, DriveNotConfigured):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=502, detail=f"Google Drive error: {exc}")


@router.get("/status", response_model=DriveStatusOut)
def get_status(db: Session = Depends(get_db)) -> DriveStatusOut:
    return _status(db)


@router.post("/auth-url", response_model=DriveAuthUrlOut)
def auth_url(db: Session = Depends(get_db)) -> DriveAuthUrlOut:
    try:
        url, state = create_auth_url(db)
    except DriveError as exc:
        raise _drive_error(exc) from exc
    return DriveAuthUrlOut(auth_url=url, state=state)


@router.get("/oauth/callback")
def oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    frontend = settings.frontend_url.rstrip("/")
    if error:
        query = urlencode({"drive": "error", "message": f"Google authorization was cancelled: {error}"})
        return RedirectResponse(f"{frontend}/settings?{query}", status_code=303)
    if not code or not state:
        query = urlencode({"drive": "error", "message": "Google returned an incomplete authorization response"})
        return RedirectResponse(f"{frontend}/settings?{query}", status_code=303)
    try:
        email = finish_oauth(db, state, code)
    except Exception as exc:
        query = urlencode({"drive": "error", "message": str(exc)})
        return RedirectResponse(f"{frontend}/settings?{query}", status_code=303)
    query = urlencode({"drive": "connected", "email": email or ""})
    return RedirectResponse(f"{frontend}/settings?{query}", status_code=303)


@router.post("/disconnect", response_model=MessageOut)
def disconnect_drive(db: Session = Depends(get_db)) -> MessageOut:
    disconnect(db)
    return MessageOut(message="Google Drive disconnected")


@router.get("/folders", response_model=DriveFolderList)
def list_folders(
    parent_id: str = Query(default="root", max_length=255),
    db: Session = Depends(get_db),
) -> DriveFolderList:
    try:
        client = DriveClient(db)
        folders = client.list_folders(parent_id)
    except DriveError as exc:
        raise _drive_error(exc) from exc
    return DriveFolderList(
        folders=[
            DriveFolder(
                id=folder["id"],
                name=folder.get("name", "Untitled"),
                parents=folder.get("parents") or [],
            )
            for folder in folders
        ],
        parent_id=parent_id,
    )


@router.post("/select-root", response_model=DriveStatusOut)
def select_root(payload: DriveSelectFolderRequest, db: Session = Depends(get_db)) -> DriveStatusOut:
    try:
        client = DriveClient(db)
        client.select_root(payload.folder_id)
    except DriveError as exc:
        raise _drive_error(exc) from exc
    return _status(db)


@router.post("/create-root", response_model=DriveStatusOut)
def create_root(payload: DriveCreateFolderRequest, db: Session = Depends(get_db)) -> DriveStatusOut:
    try:
        client = DriveClient(db)
        if payload.parent_id == "root":
            client.create_root(payload.name)
        else:
            folder = client.create_folder(payload.name, payload.parent_id)
            client.select_root(folder["id"])
    except DriveError as exc:
        raise _drive_error(exc) from exc
    return _status(db)
