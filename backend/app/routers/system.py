"""Dashboard, system status, and health routes."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..constants import BLENDER_RELEASES, KAGGLE_BLOCK_REASON, KAGGLE_DETAILS
from ..database import get_db
from ..models import Job
from ..schemas import (
    DashboardOut,
    DashboardStats,
    DriveStatusOut,
    HealthOut,
    SystemStatusOut,
)
from ..services import blender, jobs
from ..services.drive import drive_status
from ..services.providers import provider_list
from ..services.serializers import job_out, project_out

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    return HealthOut(
        status="ok",
        version=settings.app_version,
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(db: Session = Depends(get_db)) -> DashboardOut:
    stats = jobs.job_stats(db)
    recent = jobs.recent_jobs(db, 6)
    active = jobs.active_jobs(db, 12)
    projects = jobs.recent_projects(db, 5)
    counts = dict(
        db.execute(
            select(Job.project_id, func.count(Job.id))
            .where(Job.project_id.in_([project.id for project in projects]))
            .group_by(Job.project_id)
        ).all()
    ) if projects else {}
    drive = drive_status(db)
    providers = provider_list(db)
    return DashboardOut(
        stats=stats,
        recent_jobs=[job_out(job) for job in recent],
        active_jobs=[job_out(job) for job in active],
        recent_projects=[project_out(project, int(counts.get(project.id, 0))) for project in projects],
        drive_connected=bool(drive.get("connected")),
        drive_email=drive.get("account_email"),
        providers=providers,
    )


@router.get("/system", response_model=SystemStatusOut)
def system_status(db: Session = Depends(get_db)) -> SystemStatusOut:
    drive = drive_status(db)
    return SystemStatusOut(
        app_name=settings.app_name,
        app_version=settings.app_version,
        environment=settings.environment,
        blender=blender.find_blender().to_dict(),
        ffmpeg=blender.ffmpeg_info(),
        drive=DriveStatusOut(**drive),
        providers=provider_list(db),
        limits={
            "max_upload_mb": settings.max_upload_mb,
            "max_extracted_mb": settings.max_extracted_mb,
            "max_frames": settings.max_frames,
            "colab_max_frames_per_job": settings.colab_max_frames_per_job,
        },
        supported_cloud_versions=[
            {
                "version": version,
                "label": release["label"],
                "size_mb": release["size_mb"],
                "url": release["linux_url"],
            }
            for version, release in BLENDER_RELEASES.items()
        ],
        kaggle_policy={
            "blocked": True,
            "reason": KAGGLE_BLOCK_REASON,
            **KAGGLE_DETAILS,
        },
        docs={
            "api": "/docs",
            "openapi": "/openapi.json",
            "colab_faq": settings.colab_faq_url,
            "kaggle_policy": settings.kaggle_policy_url,
        },
    )
