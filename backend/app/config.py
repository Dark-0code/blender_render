"""Application configuration and filesystem layout."""

from __future__ import annotations

import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = BASE_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Renderfarm"
    app_version: str = "1.0.0"
    environment: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    frontend_url: str = "http://127.0.0.1:8000"
    data_dir: Path = DEFAULT_DATA_DIR
    app_secret_key: str | None = None

    max_upload_mb: int = 4096
    max_extracted_mb: int = 16384
    max_zip_entries: int = 20000
    max_frames: int = 2000

    blender_path: str | None = None
    enable_local_rendering: bool = False
    local_render_timeout_minutes: int = 1440
    ffmpeg_path: str = "ffmpeg"

    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://127.0.0.1:8000/api/drive/oauth/callback"
    drive_root_folder_name: str = "Blender Renders"

    colab_notebook_url: str = "https://colab.research.google.com/"
    kaggle_policy_url: str = "https://www.kaggle.com/aup"
    colab_faq_url: str = "https://research.google.com/colaboratory/faq.html"

    # Colab session/task limits used by the UI as guidance, not enforcement.
    colab_max_session_hours: int = 12
    colab_max_frames_per_job: int = 2000

    @field_validator("data_dir", mode="before")
    @classmethod
    def _resolve_data_dir(cls, value: str | Path) -> Path:
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = BASE_DIR / path
        return path.resolve()

    @field_validator("environment")
    @classmethod
    def _environment(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in {"development", "production", "test"}:
            raise ValueError("environment must be development, production, or test")
        return value

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def max_extracted_bytes(self) -> int:
        return self.max_extracted_mb * 1024 * 1024

    @property
    def projects_dir(self) -> Path:
        return self.data_dir / "projects"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def secret_file(self) -> Path:
        return self.data_dir / ".app_secret"

    @property
    def database_path(self) -> Path:
        return self.data_dir / "renderfarm.db"

    @property
    def frontend_dist(self) -> Path:
        return BASE_DIR / "frontend" / "dist"

    @property
    def cloud_dir(self) -> Path:
        return BASE_DIR / "cloud"

    @property
    def workers_dir(self) -> Path:
        return Path(__file__).resolve().parent / "worker_scripts"

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def ensure_directories(self) -> None:
        for path in (self.data_dir, self.projects_dir, self.jobs_dir, self.tmp_dir):
            path.mkdir(parents=True, exist_ok=True)

    def load_or_create_secret(self) -> str:
        if self.app_secret_key:
            return self.app_secret_key
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self.secret_file.exists():
            return self.secret_file.read_text(encoding="utf-8").strip()
        secret = secrets.token_urlsafe(48)
        self.secret_file.write_text(secret, encoding="utf-8")
        try:
            self.secret_file.chmod(0o600)
        except OSError:
            pass
        return secret


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings


settings = get_settings()
