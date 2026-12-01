"""Provider capabilities and actual GPU health."""

from __future__ import annotations

from datetime import timezone
from typing import Any

from sqlalchemy.orm import Session

from ..config import settings
from ..constants import (
    BLENDER_RELEASES,
    KAGGLE_BLOCK_REASON,
    KAGGLE_DETAILS,
)
from ..models import ProviderHealth, utcnow
from ..schemas import ProviderOut
from . import blender
from .drive import has_google_token


def _gpu_label(gpu: dict[str, Any] | None, checked: bool) -> str:
    if not checked:
        return "Not verified yet"
    if not gpu:
        return "No GPU data"
    if gpu.get("usable") or gpu.get("gpu_usable"):
        name = gpu.get("name") or gpu.get("gpu_name") or "GPU"
        backend = gpu.get("backend") or "GPU"
        memory = gpu.get("memory_mb")
        suffix = f" · {memory} MB" if memory else ""
        return f"{name} ({backend}){suffix}"
    return "No usable GPU detected — CPU only"


def _health(db: Session, provider: str) -> ProviderHealth | None:
    return db.get(ProviderHealth, provider)


def record_gpu_health(
    db: Session,
    provider: str,
    gpu_info: dict[str, Any] | None,
    source: str,
    error: str | None = None,
) -> None:
    if provider not in {"local", "colab"}:
        return
    row = _health(db, provider) or ProviderHealth(provider=provider, state="unverified")
    usable = bool(gpu_info and gpu_info.get("device") == "GPU")
    gpu = None
    if gpu_info:
        gpu = {
            "usable": usable,
            "name": gpu_info.get("gpu_name"),
            "backend": gpu_info.get("backend"),
            "memory_mb": gpu_info.get("gpu_memory_mb"),
            "cuda_available": bool(gpu_info.get("cuda_available")),
            "optix_available": bool(gpu_info.get("optix_available")),
            "nvidia_smi": gpu_info.get("nvidia_smi"),
            "reason": gpu_info.get("reason"),
            "source": source,
        }
    row.gpu = gpu
    row.details = {"source": source, **(row.details or {})}
    if error:
        row.details["error"] = error
    row.error = error
    row.checked_at = utcnow()
    db.merge(row)
    db.commit()


def record_probe_health(db: Session, provider: str, probe: dict[str, Any]) -> None:
    row = _health(db, provider) or ProviderHealth(provider=provider, state="unverified")
    usable = bool(probe.get("gpu_usable"))
    gpu_devices = (probe.get("cycles") or {}).get("gpu_devices") or []
    gpu = {
        "usable": usable,
        "name": ", ".join(device.get("name", "GPU") for device in gpu_devices) or None,
        "backend": (probe.get("cycles") or {}).get("backend"),
        "cuda_available": bool((probe.get("cycles") or {}).get("cuda_available")),
        "optix_available": bool((probe.get("cycles") or {}).get("optix_available")),
        "nvidia_smi": probe.get("nvidia_smi"),
        "summary": probe.get("summary"),
        "source": "provider_probe",
    }
    row.gpu = gpu
    row.details = {
        "blender_version": probe.get("blender_version"),
        "platform": probe.get("platform"),
        "summary": probe.get("summary"),
        "source": "provider_probe",
    }
    row.error = probe.get("error")
    row.state = "available" if usable else "available"
    row.checked_at = utcnow()
    db.merge(row)
    db.commit()


def detect_local_gpu(db: Session) -> dict[str, Any]:
    info = blender.find_blender()
    if not info.available:
        return {"ok": False, "error": info.error or "Blender not available"}
    probe = blender.probe_gpu()
    record_probe_health(db, "local", probe)
    return {"ok": True, "probe": probe}


def _colab_health(db: Session) -> ProviderHealth | None:
    return _health(db, "colab")


def provider_list(db: Session) -> list[ProviderOut]:
    providers: list[ProviderOut] = []
    drive_connected = settings.google_configured and has_google_token(db)
    colab_health = _colab_health(db)
    colab_gpu = colab_health.gpu if colab_health else None
    colab_gpu_verified = bool(colab_gpu and colab_gpu.get("usable"))
    colab_status = "unavailable"
    if settings.google_configured and drive_connected:
        colab_status = "available"
    providers.append(
        ProviderOut(
            id="colab",
            name="Google Colab",
            kind="cloud",
            status=colab_status,
            configured=settings.google_configured,
            dispatchable=bool(settings.google_configured and drive_connected),
            gpu_verified=colab_gpu_verified,
            gpu=colab_gpu,
            gpu_label=_gpu_label(colab_gpu, checked=colab_health is not None),
            requires_drive=True,
            supports_animation=True,
            engines=["cycles", "eevee"],
            blender_versions=list(BLENDER_RELEASES.keys()),
            limits=[
                "Interactive notebook only — there is no supported API to launch a Colab GPU session",
                "Free GPU availability is not guaranteed and limits change without notice",
                "Notebook sessions can run at most 12 hours, availability permitting",
                "Idle runtimes are stopped; keep the notebook tab active",
                "Frames are written to Google Drive incrementally so completed work survives disconnects",
            ],
            limitations=[
                "You must choose Runtime → Change runtime type → GPU yourself",
                "Blender is installed at the start of each Colab session (a few minutes)",
                "Eevee may not work in a headless Colab VM; Cycles is recommended",
                "Free Colab is intended for interactive compute; this app never bypasses the notebook UI",
            ],
            note=(
                "GPU availability is checked inside the notebook at runtime. A GPU seen in a previous "
                "session does not guarantee one for the next session."
            ),
            docs_url=settings.colab_faq_url,
            action="connect_drive" if not drive_connected else "open_colab",
            checked_at=colab_health.checked_at if colab_health else None,
        )
    )

    local_health = _health(db, "local")
    local_info = blender.find_blender()
    local_gpu = local_health.gpu if local_health else None
    local_gpu_verified = bool(local_gpu and local_gpu.get("usable"))
    local_available = bool(settings.enable_local_rendering and local_info.available)
    providers.append(
        ProviderOut(
            id="local",
            name="Local fallback",
            kind="local",
            status="available" if local_available else "unavailable",
            configured=bool(local_info.available),
            dispatchable=local_available,
            gpu_verified=local_gpu_verified,
            gpu=local_gpu,
            gpu_label=_gpu_label(local_gpu, checked=local_health is not None),
            requires_drive=False,
            supports_animation=True,
            engines=["cycles", "eevee"],
            blender_versions=[local_info.version] if local_info.version else [],
            limits=[
                "Renders on this computer, not in the cloud",
                "Disabled unless ENABLE_LOCAL_RENDERING=true",
                "Blender runs in a subprocess with .blend auto-execution disabled",
                "Not an OS-level sandbox — only render projects you trust",
                "Local rendering uses the installed Blender version",
            ],
            limitations=[
                "Your computer must stay on for the whole render",
                (
                    "GPU acceleration is used only if the local probe detects a usable Cycles GPU"
                    if not local_gpu_verified
                    else "Uses the GPU detected by the local probe"
                ),
                "Google Drive upload is optional for this fallback",
            ],
            note=(
                f"Detected Blender {local_info.version}" if local_info.available else (local_info.error or "Blender not found")
            ),
            docs_url=None,
            action="detect_local_gpu" if local_info.available else None,
            checked_at=local_health.checked_at if local_health else None,
        )
    )

    providers.append(
        ProviderOut(
            id="kaggle",
            name="Kaggle Notebooks",
            kind="cloud",
            status="blocked",
            configured=False,
            dispatchable=False,
            gpu_verified=False,
            gpu=None,
            gpu_label="Not available",
            requires_drive=True,
            supports_animation=False,
            engines=[],
            blender_versions=[],
            limits=[
                "Free GPU quota is about 30 hours/week (varies)",
                "Sessions are capped at 12 hours",
                "Kaggle's Acceptable Use Policy restricts resource use to ML/data science",
            ],
            limitations=[KAGGLE_BLOCK_REASON],
            note="Deliberately not implemented. Using Kaggle GPUs for Blender rendering risks account enforcement.",
            docs_url=settings.kaggle_policy_url,
            action="read_policy",
            checked_at=None,
        )
    )
    return providers


def provider_map(db: Session) -> dict[str, ProviderOut]:
    return {provider.id: provider for provider in provider_list(db)}


def record_colab_status(db: Session, status: dict[str, Any]) -> None:
    gpu = status.get("gpu")
    if gpu:
        record_gpu_health(db, "colab", gpu, source="colab_notebook")
