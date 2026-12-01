"""Pydantic request/response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import settings
from .constants import (
    ACTIVE_PROVIDERS,
    BLENDER_RELEASES,
    DEFAULT_CLOUD_BLENDER_VERSION,
    ENGINES,
    OUTPUT_FORMATS,
    PROVIDERS,
)


class RenderConfig(BaseModel):
    engine: Literal["cycles", "eevee"] = "cycles"
    device: Literal["auto", "gpu", "cpu"] = "auto"
    allow_cpu_fallback: bool = True
    blender_version: str = DEFAULT_CLOUD_BLENDER_VERSION
    resolution_x: int = Field(default=1920, ge=16, le=16384)
    resolution_y: int = Field(default=1080, ge=16, le=16384)
    resolution_percentage: int = Field(default=100, ge=1, le=100)
    frame_mode: Literal["animation", "single"] = "animation"
    frame_start: int = Field(default=1, ge=0, le=1_000_000)
    frame_end: int = Field(default=1, ge=0, le=1_000_000)
    fps: int = Field(default=24, ge=1, le=240)
    samples: int = Field(default=64, ge=1, le=10000)
    denoise: bool = True
    output_format: Literal["PNG", "JPEG", "OPEN_EXR"] = "PNG"
    assemble_video: bool = True
    upload_to_drive: bool = True
    acknowledge_missing_assets: bool = False
    max_frame_retries: int = Field(default=2, ge=0, le=5)

    @model_validator(mode="after")
    def _validate_ranges(self) -> "RenderConfig":
        if self.frame_mode == "single":
            self.frame_end = self.frame_start
        if self.frame_end < self.frame_start:
            raise ValueError("frame_end must be greater than or equal to frame_start")
        total = self.frame_end - self.frame_start + 1
        if total > settings.max_frames:
            raise ValueError(f"This configuration requests {total} frames; the limit is {settings.max_frames}")
        if self.output_format == "OPEN_EXR" and self.assemble_video:
            raise ValueError("MP4 assembly is not available for OpenEXR output; disable assembly or choose PNG/JPEG")
        if self.engine == "eevee" and self.device == "cpu":
            raise ValueError("Eevee requires a GPU rendering context; select auto or gpu")
        if self.resolution_x * self.resolution_y > 67_108_864:
            raise ValueError("Resolution is too large (maximum 64 megapixels)")
        return self

    @property
    def frame_count(self) -> int:
        return self.frame_end - self.frame_start + 1

    @property
    def is_animation(self) -> bool:
        return self.frame_count > 1

    def cloud_validation(self, provider: str) -> list[str]:
        warnings: list[str] = []
        if provider == "colab" and self.blender_version not in BLENDER_RELEASES:
            raise ValueError(
                f"Blender {self.blender_version} is not available for Colab jobs. "
                f"Choose one of: {', '.join(BLENDER_RELEASES)}"
            )
        if provider == "colab" and not self.upload_to_drive:
            raise ValueError("Colab jobs require Google Drive output so frames survive session disconnects")
        if self.engine == "eevee":
            warnings.append(
                "Eevee in a headless cloud session is unreliable and may fail without an EGL/GPU context. "
                "Cycles is recommended for Colab."
            )
        if self.device == "gpu" and not self.allow_cpu_fallback:
            warnings.append("This job will fail rather than use CPU if the notebook does not detect a usable GPU.")
        return warnings


class JobCreate(BaseModel):
    project_id: str
    provider: Literal["colab", "kaggle", "local"]
    name: str | None = Field(default=None, max_length=255)
    config: RenderConfig


class ProjectSelectBlendRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1024)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    original_filename: str
    kind: str
    size_bytes: int
    status: str
    blend_relative_path: str | None = None
    blend_candidates: list[str] | None = None
    inspection: dict[str, Any] | None = None
    missing_assets: list[dict[str, Any]] | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    job_count: int = 0


class JobOut(BaseModel):
    id: str
    project_id: str
    project_name: str
    name: str
    provider: str
    status: str
    config: dict[str, Any]
    total_frames: int
    completed_frames: int
    failed_frames: int
    current_frame: int | None = None
    progress: float
    gpu: dict[str, Any] | None = None
    provider_job_id: str | None = None
    provider_url: str | None = None
    drive_output_folder_id: str | None = None
    drive_output_folder_url: str | None = None
    drive_final_video_url: str | None = None
    remote_status: dict[str, Any] | None = None
    error: str | None = None
    message: str | None = None
    manual_action: str | None = None
    drive_upload_progress: dict[str, Any] | None = None
    final_video_path: str | None = None
    has_local_artifacts: bool = False
    has_preview: bool = False
    attempt: int
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    remote_updated_at: datetime | None = None


class ProviderOut(BaseModel):
    id: str
    name: str
    kind: str
    status: str  # available | unavailable | unverified | blocked
    configured: bool
    dispatchable: bool
    gpu_verified: bool
    gpu: dict[str, Any] | None = None
    gpu_label: str
    requires_drive: bool
    supports_animation: bool
    engines: list[str]
    blender_versions: list[str]
    limits: list[str]
    limitations: list[str]
    note: str | None = None
    docs_url: str | None = None
    action: str | None = None
    checked_at: datetime | None = None


class DashboardStats(BaseModel):
    total_jobs: int
    completed_jobs: int
    failed_jobs: int
    running_jobs: int
    queued_jobs: int
    paused_jobs: int
    total_frames_rendered: int


class DashboardOut(BaseModel):
    stats: DashboardStats
    recent_jobs: list[JobOut]
    recent_projects: list[ProjectOut]
    active_jobs: list[JobOut]
    drive_connected: bool
    drive_email: str | None = None
    providers: list[ProviderOut]


class DriveFolder(BaseModel):
    id: str
    name: str
    parents: list[str] = Field(default_factory=list)


class DriveFolderList(BaseModel):
    folders: list[DriveFolder]
    parent_id: str


class DriveStatusOut(BaseModel):
    configured: bool
    connected: bool
    account_email: str | None = None
    scopes: list[str] = Field(default_factory=list)
    root_folder_id: str | None = None
    root_folder_url: str | None = None
    root_folder_name: str | None = None
    error: str | None = None
    redirect_uri: str | None = None


class DriveSelectFolderRequest(BaseModel):
    folder_id: str = Field(min_length=1, max_length=255)


class DriveCreateFolderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: str = "root"


class DriveAuthUrlOut(BaseModel):
    auth_url: str
    state: str


class LogsOut(BaseModel):
    job_id: str
    logs: str
    path: str | None = None
    truncated: bool = False


class JobFramesOut(BaseModel):
    job_id: str
    frame_start: int
    frame_end: int
    output_format: str
    previewable: bool
    completed: list[int]
    missing: list[int]
    total: int


class SystemStatusOut(BaseModel):
    app_name: str
    app_version: str
    environment: str
    blender: dict[str, Any]
    ffmpeg: dict[str, Any]
    drive: DriveStatusOut
    providers: list[ProviderOut]
    limits: dict[str, int]
    supported_cloud_versions: list[dict[str, str]]
    kaggle_policy: dict[str, Any]
    docs: dict[str, str]


class HealthOut(BaseModel):
    status: str
    version: str
    timestamp: datetime


class MessageOut(BaseModel):
    message: str


# Re-export for route validation.
__all__ = [
    "ACTIVE_PROVIDERS",
    "BLENDER_RELEASES",
    "ENGINES",
    "OUTPUT_FORMATS",
    "PROVIDERS",
    "DashboardOut",
    "DashboardStats",
    "DriveAuthUrlOut",
    "DriveCreateFolderRequest",
    "DriveFolder",
    "DriveFolderList",
    "DriveSelectFolderRequest",
    "DriveStatusOut",
    "HealthOut",
    "JobCreate",
    "JobFramesOut",
    "JobOut",
    "LogsOut",
    "MessageOut",
    "ProjectOut",
    "ProjectSelectBlendRequest",
    "ProviderOut",
    "RenderConfig",
    "SystemStatusOut",
]
