"""Project upload ingestion and Blender inspection."""

from __future__ import annotations

import asyncio
import shutil
import traceback
from pathlib import Path

from ..config import settings
from ..database import session_scope
from ..events import notify_projects
from ..models import Project
from ..schemas import ProjectOut
from . import blender, jobs
from .paths import ensure_within, sanitize_project_name
from .storage import UploadValidationError, find_blend_candidates, safe_extract_zip


class ProjectError(RuntimeError):
    pass


_tasks: dict[str, asyncio.Task[None]] = {}


def schedule_ingest(project_id: str) -> None:
    existing = _tasks.get(project_id)
    if existing and not existing.done():
        return
    task = asyncio.create_task(_ingest_async(project_id), name=f"project-ingest-{project_id}")
    _tasks[project_id] = task

    def _done(finished: asyncio.Task[None]) -> None:
        if _tasks.get(project_id) is finished:
            _tasks.pop(project_id, None)

    task.add_done_callback(_done)


async def _ingest_async(project_id: str) -> None:
    await notify_projects(project_id, status="extracting")
    try:
        await asyncio.to_thread(_ingest_sync, project_id)
    except Exception as exc:
        _mark_invalid(project_id, f"{type(exc).__name__}: {exc}")
    await notify_projects(project_id)


async def select_blend(project_id: str, relative_path: str) -> None:
    await asyncio.to_thread(_select_blend_sync, project_id, relative_path)
    await notify_projects(project_id)


async def reinspect(project_id: str) -> None:
    await asyncio.to_thread(_reinspect_sync, project_id)
    await notify_projects(project_id)


def _ingest_sync(project_id: str) -> None:
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project:
            return
        if project.status in {"invalid"}:
            return
        project.status = "extracting"
        project.error = None
        db.commit()
        kind = project.kind
        storage = Path(project.storage_path)
        source = jobs.project_source_dir(project)
        source.mkdir(parents=True, exist_ok=True)
        if kind == "zip":
            if not any(source.iterdir()):
                if not storage.is_file():
                    raise ProjectError("Uploaded ZIP archive is missing")
                safe_extract_zip(storage, source)
                storage.unlink(missing_ok=True)
            project.storage_path = str(source)
            candidates = find_blend_candidates(source)
            project.blend_candidates = candidates
            if not candidates:
                raise ProjectError("ZIP does not contain a .blend project")
            if len(candidates) > 1 and not project.blend_relative_path:
                project.status = "needs_blend_selection"
                project.error = None
                db.commit()
                return
            if len(candidates) == 1:
                project.blend_relative_path = candidates[0]
        elif kind == "blend":
            destination = source / project.original_filename
            if storage.resolve() != destination.resolve():
                if storage.is_file():
                    shutil.move(str(storage), str(destination))
            if not destination.is_file():
                raise ProjectError("Uploaded .blend file is missing")
            project.storage_path = str(destination)
            project.blend_relative_path = destination.name
            project.blend_candidates = [destination.name]
        else:
            raise ProjectError("Unknown project kind")
        if not project.blend_relative_path:
            raise ProjectError("No .blend file was selected")
        blend = ensure_within(source, source / project.blend_relative_path)
        if not blend.is_file():
            raise ProjectError("Selected .blend file is missing")
        project.status = "inspecting"
        project.name = project.name or sanitize_project_name(blend.stem)
        db.commit()

    _inspect_sync(project_id)


def _select_blend_sync(project_id: str, relative_path: str) -> None:
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project:
            raise ProjectError("Project not found")
        source = jobs.project_source_dir(project)
        candidates = project.blend_candidates or find_blend_candidates(source)
        normalized = relative_path.replace("\\", "/")
        if normalized not in candidates:
            raise ProjectError("Selected file is not one of the .blend files found in this project")
        target = ensure_within(source, source / normalized)
        if not target.is_file():
            raise ProjectError("Selected .blend file no longer exists")
        project.blend_relative_path = normalized
        project.status = "inspecting"
        project.error = None
        db.commit()
    _inspect_sync(project_id)


def _reinspect_sync(project_id: str) -> None:
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project:
            raise ProjectError("Project not found")
        if not project.blend_relative_path:
            raise ProjectError("Select a .blend file before inspecting")
        source = jobs.project_source_dir(project)
        target = ensure_within(source, source / project.blend_relative_path)
        if not target.is_file():
            raise ProjectError("Selected .blend file no longer exists")
        project.status = "inspecting"
        project.error = None
        db.commit()
    _inspect_sync(project_id)


def _inspect_sync(project_id: str) -> None:
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project or not project.blend_relative_path:
            return
        source = jobs.project_source_dir(project)
        blend = ensure_within(source, source / project.blend_relative_path)
        blend_name = project.original_filename
    info = blender.find_blender()
    if not info.available:
        with session_scope() as db:
            project = db.get(Project, project_id)
            if not project:
                return
            project.status = "ready"
            project.inspection = {
                "ok": False,
                "blender_available": False,
                "error": info.error or "Blender was not found",
                "warning": (
                    "Local Blender was not found, so missing external assets could not be checked here. "
                    "The Colab render worker will inspect the project and will refuse to render if "
                    "dependencies are missing unless the warning is explicitly acknowledged."
                ),
            }
            project.missing_assets = []
            project.error = None
            db.commit()
        return

    result = blender.inspect_blend(blend)
    if not result.get("ok"):
        with session_scope() as db:
            project = db.get(Project, project_id)
            if not project:
                return
            project.status = "invalid"
            project.error = result.get("error") or "Blender could not inspect this project"
            project.inspection = {
                "ok": False,
                "blender_available": True,
                "error": project.error,
                "stdout": result.get("stdout", "")[-4000:],
                "stderr": result.get("stderr", "")[-4000:],
            }
            db.commit()
        return

    inspection = result.get("inspection") or {}
    missing = inspection.get("missing_assets") or []
    warnings = list(inspection.get("warnings") or [])
    if missing:
        warnings.append(
            "Rendering is blocked by default until these missing dependencies are fixed or acknowledged."
        )
    inspection["warnings"] = warnings
    inspection["inspected_by_blender"] = info.version
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project:
            return
        project.inspection = inspection
        project.missing_assets = missing
        project.status = "ready"
        project.error = None
        project.blend_relative_path = project.blend_relative_path
        db.commit()


def _mark_invalid(project_id: str, error: str) -> None:
    with session_scope() as db:
        project = db.get(Project, project_id)
        if not project:
            return
        project.status = "invalid"
        project.error = error
        project.inspection = {"ok": False, "error": error, "traceback": traceback.format_exc()[-4000:]}
        db.commit()


async def recover() -> None:
    with session_scope() as db:
        rows = list(
            db.query(Project)
            .filter(Project.status.in_(["uploaded", "extracting", "inspecting"]))
            .all()
        )
        states = [(project.id, project.status) for project in rows]
    for project_id, status in states:
        schedule_ingest(project_id)


async def shutdown() -> None:
    for task in list(_tasks.values()):
        task.cancel()
    if _tasks:
        await asyncio.gather(*_tasks.values(), return_exceptions=True)
    _tasks.clear()
