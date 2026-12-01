"""Shared constants."""

from __future__ import annotations

PROVIDERS = ("colab", "kaggle", "local")
ACTIVE_PROVIDERS = ("colab", "local")

JOB_STATUSES = (
    "uploaded",
    "queued",
    "preparing",
    "awaiting_launch",
    "rendering",
    "uploading",
    "completed",
    "failed",
    "paused",
    "cancelled",
)
ACTIVE_JOB_STATUSES = (
    "queued",
    "preparing",
    "awaiting_launch",
    "rendering",
    "uploading",
)
TERMINAL_JOB_STATUSES = ("completed", "failed", "cancelled")

PROJECT_STATUSES = ("uploaded", "extracting", "needs_blend_selection", "inspecting", "ready", "invalid")

BLENDER_RELEASES: dict[str, dict[str, str]] = {
    "4.2.0": {
        "label": "Blender 4.2 LTS",
        "linux_url": "https://download.blender.org/release/Blender4.2/blender-4.2.0-linux-x64.tar.xz",
        "size_mb": "336",
    },
    "4.5.0": {
        "label": "Blender 4.5 LTS",
        "linux_url": "https://download.blender.org/release/Blender4.5/blender-4.5.0-linux-x64.tar.xz",
        "size_mb": "359",
    },
    "3.6.5": {
        "label": "Blender 3.6 LTS (legacy)",
        "linux_url": "https://download.blender.org/release/Blender3.6/blender-3.6.5-linux-x64.tar.xz",
        "size_mb": "257",
    },
}

DEFAULT_CLOUD_BLENDER_VERSION = "4.2.0"

OUTPUT_FORMATS = {
    "PNG": {"extension": ".png", "mime": "image/png", "video": True},
    "JPEG": {"extension": ".jpg", "mime": "image/jpeg", "video": True},
    "OPEN_EXR": {"extension": ".exr", "mime": "image/x-exr", "video": False},
}

ENGINES = ("cycles", "eevee")
DEVICES = ("auto", "gpu", "cpu")

KAGGLE_BLOCK_REASON = (
    "Kaggle's Acceptable Use Policy (effective June 22, 2025) prohibits using its "
    "resources for \"activity unrelated to ML data science\" and \"server farming\". "
    "Blender rendering is not ML/data-science work, so Renderfarm does not dispatch "
    "render jobs to Kaggle. This is a policy decision, not a technical limitation."
)

KAGGLE_DETAILS = {
    "policy_url": "https://www.kaggle.com/aup",
    "quota_note": "Free GPU quota is about 30 hours/week; sessions are capped at 12 hours. "
    "Quotas change and are not guaranteed.",
    "alternative": "Use Google Colab interactively or the optional local fallback.",
}


def frame_filename(frame: int, output_format: str, frame_end: int | None = None) -> str:
    width = max(4, len(str(abs(frame_end if frame_end is not None else frame))))
    return f"frame_{frame:0{width}d}{OUTPUT_FORMATS[output_format]['extension']}"
