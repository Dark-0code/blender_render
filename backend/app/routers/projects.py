"""Project upload and inspection routes."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..constants import ACTIVE_JOB_STATUSES
from ..database import get_db
from ..models import Job, Project, new_id
from ..schemas import MessageOut, ProjectOut, ProjectSelectBlendRequest
from ..services import ingest
from ..services.jobs import project_source_dir
from ..services.paths import sanitize_project_name
from ..services.serializers import project_out
from ..services.storage import UploadValidationError, save_upload

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _count(db: Session, project_id: str) -> int:
    return db.scalar(select(func.count(Job.id)).where(Job.project_id == project_id)) or 0


def _get(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.get("", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)) -> list[ProjectOut]:
    rows = db.execute(
        select(Project, func.count(Job.id))
        .outerjoin(Job, Job.project_id == Project.id)
        .group_by(Project.id)
        .order_by(Project.created_at.desc())
    ).all()
    return [project_out(project, int(count)) for project, count in rows]


@router.post("/upload", response_model=ProjectOut, status_code=202)
async def upload_project(
    file: UploadFile = File(...),
    name: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> ProjectOut:
    project_id = new_id("prj")
    project_dir = settings.projects_dir / project_id
    try:
        saved = await save_upload(file, project_id)
    except UploadValidationError as exc:
        shutil.rmtree(project_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        shutil.rmtree(project_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=f"Upload failed: {type(exc).__name__}: {exc}") from exc

    project = Project(
        id=project_id,
        name=sanitize_project_name(name or saved.filename),
        original_filename=saved.filename,
        kind=saved.kind,
        storage_path=str(saved.path),
        size_bytes=saved.size_bytes,
        status="uploaded",
        blend_candidates=None,
    )
    try:
        db.add(project)
        db.commit()
        db.refresh(project)
    except Exception as exc:
        db.rollback()
        shutil.rmtree(project_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail="Could not save project record") from exc
    ingest.schedule_ingest(project_id)
    return project_out(project, 0)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db)) -> ProjectOut:
    project = _get(db, project_id)
    return project_out(project, _count(db, project_id))


@router.post("/{project_id}/select-blend", response_model=ProjectOut)
async def select_blend(
    project_id: str,
    payload: ProjectSelectBlendRequest,
    db: Session = Depends(get_db),
) -> ProjectOut:
    project = _get(db, project_id)
    if project.status not in {"needs_blend_selection", "ready", "invalid"}:
        raise HTTPException(status_code=409, detail=f"Project cannot be changed while it is {project.status}")
    try:
        await ingest.select_blend(project_id, payload.path)
    except ingest.ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    project = _get(db, project_id)
    return project_out(project, _count(db, project_id))


@router.post("/{project_id}/inspect", response_model=ProjectOut)
async def inspect_project(project_id: str, db: Session = Depends(get_db)) -> ProjectOut:
    project = _get(db, project_id)
    if project.status in {"extracting", "inspecting", "uploaded"}:
        raise HTTPException(status_code=409, detail="Project is already being processed")
    if not project.blend_relative_path:
        raise HTTPException(status_code=400, detail="Select a .blend file first")
    try:
        await ingest.reinspect(project_id)
    except ingest.ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.expire_all()
    project = _get(db, project_id)
    return project_out(project, _count(db, project_id))


@router.delete("/{project_id}", response_model=MessageOut)
def delete_project(project_id: str, db: Session = Depends(get_db)) -> MessageOut:
    project = _get(db, project_id)
    if project.status in {"extracting", "inspecting"}:
        raise HTTPException(status_code=409, detail="Wait for project processing to finish")
    active = db.scalar(
        select(func.count(Job.id)).where(
            Job.project_id == project_id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    )
    if active:
        raise HTTPException(status_code=409, detail="Cancel or finish the project's active jobs before deleting it")
    for job in list(project.jobs):
        if job.render_dir:
            shutil.rmtree(Path(job.render_dir).parent, ignore_errors=True)
        elif job.logs_path:
            shutil.rmtree(Path(job.logs_path).parent, ignore_errors=True)
    db.delete(project)
    db.commit()
    shutil.rmtree(settings.projects_dir / project_id, ignore_errors=True)
    shutil.rmtree(project_source_dir(project), ignore_errors=True)
    return MessageOut(message="Project deleted")
