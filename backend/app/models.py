"""SQLAlchemy models."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text, TypeDecorator
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


class UTCDateTime(TypeDecorator):
    """Store UTC timestamps and always return timezone-aware datetimes.

    SQLite drops tzinfo even when ``DateTime(timezone=True)`` is used. Without
    this decorator the API serializes naive timestamps, and browsers interpret
    them as local time. Keeping the value UTC-aware avoids that offset.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("prj"))
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # blend | zip
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    blend_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    blend_relative_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="uploaded", nullable=False)
    inspection: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    missing_assets: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    blend_candidates: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    jobs: Mapped[list["Job"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("job"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    total_frames: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_frames: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_frames: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_frame: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    gpu: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    provider_job_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provider_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    drive_output_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_output_folder_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    drive_frames_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_final_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_info_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_internal_folder_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_status_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_log_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_bundle_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_notebook_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_final_video_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    drive_final_video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    remote_status: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    remote_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    render_dir: Mapped[str | None] = mapped_column(Text, nullable=True)
    logs_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    manifest_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    manual_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    drive_upload_progress: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    project: Mapped[Project] = relationship(back_populates="jobs")


class ProviderHealth(Base):
    __tablename__ = "provider_health"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)  # available|unavailable|unverified|blocked
    gpu: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"

    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    encrypted_token: Mapped[str] = mapped_column(Text, nullable=False)
    account_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    scopes: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class OAuthState(Base):
    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(255), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
