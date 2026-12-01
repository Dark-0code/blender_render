"""Provider capability and local GPU probe routes."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import settings
from ..constants import KAGGLE_BLOCK_REASON, KAGGLE_DETAILS
from ..database import SessionLocal, get_db
from ..schemas import ProviderOut
from ..services.providers import detect_local_gpu, provider_list

router = APIRouter(prefix="/api/providers", tags=["providers"])


@router.get("", response_model=list[ProviderOut])
def get_providers(db: Session = Depends(get_db)) -> list[ProviderOut]:
    return provider_list(db)


@router.post("/local/probe")
async def probe_local_gpu() -> dict[str, Any]:
    def _run() -> dict[str, Any]:
        db = SessionLocal()
        try:
            result = detect_local_gpu(db)
            return {
                "probe": result,
                "providers": [provider.model_dump(mode="json") for provider in provider_list(db)],
            }
        finally:
            db.close()

    return await asyncio.to_thread(_run)


@router.get("/kaggle")
def kaggle_policy() -> dict[str, Any]:
    return {
        "provider": "kaggle",
        "status": "blocked",
        "reason": KAGGLE_BLOCK_REASON,
        **KAGGLE_DETAILS,
        "colab_alternative": settings.colab_notebook_url,
    }
