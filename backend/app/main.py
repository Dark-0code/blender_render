"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .database import init_db
from .routers import drive, jobs, projects, providers, system, ws
from .services import blender, colab, ingest
from .services.local_runner import runner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("renderfarm")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.ensure_directories()
    init_db()
    logger.info("Renderfarm %s starting in %s mode", settings.app_version, settings.environment)
    info = blender.find_blender()
    logger.info(
        "Blender: %s",
        f"{info.version} at {info.path}" if info.available else (info.error or "not found"),
    )
    await ingest.recover()
    await runner.recover()
    await colab.recover()
    try:
        yield
    finally:
        logger.info("Renderfarm shutting down")
        await colab.shutdown()
        await ingest.shutdown()
        await runner.shutdown()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Personal Blender render orchestrator. Colab jobs are launched manually in an official "
        "notebook; local fallback is opt-in. No Kaggle dispatch is implemented because of Kaggle's AUP."
    ),
    lifespan=lifespan,
)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(
        {
            settings.frontend_url.rstrip("/"),
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:8000",
            "http://localhost:8000",
        }
    ),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


app.include_router(projects.router)
app.include_router(jobs.router)
app.include_router(providers.router)
app.include_router(drive.router)
app.include_router(system.router)
app.include_router(ws.router)

frontend_dist = settings.frontend_dist
if (frontend_dist / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=frontend_dist / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def spa(full_path: str):
    if full_path.startswith(("api/", "ws/")):
        raise HTTPException(status_code=404, detail="Not found")
    index = frontend_dist / "index.html"
    if not index.is_file():
        return JSONResponse(
            {
                "app": settings.app_name,
                "version": settings.app_version,
                "message": "Frontend has not been built yet. Run the frontend build or use the Vite dev server.",
                "docs": "/docs",
            }
        )
    if full_path:
        candidate = (frontend_dist / full_path).resolve()
        try:
            candidate.relative_to(frontend_dist.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="Not found")
        if candidate.is_file():
            return FileResponse(candidate)
    return FileResponse(index)
