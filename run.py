"""Run the Renderfarm backend from the repository root.

Usage:
    python run.py
    python run.py --reload
"""

from __future__ import annotations

import argparse

import uvicorn

from backend.app.config import settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Renderfarm backend")
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--reload", action="store_true", help="Enable development auto-reload")
    args = parser.parse_args()
    uvicorn.run(
        "backend.app.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="info",
    )


if __name__ == "__main__":
    main()
