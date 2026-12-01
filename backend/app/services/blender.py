"""Blender discovery and controlled background execution."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import settings


@dataclass
class BlenderInfo:
    available: bool
    path: str | None
    version: str | None
    version_tuple: tuple[int, ...]
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "available": self.available,
            "path": self.path,
            "version": self.version,
            "version_tuple": list(self.version_tuple),
            "error": self.error,
        }


_cache: tuple[float, BlenderInfo] | None = None


def _candidate_paths() -> list[Path]:
    candidates: list[Path] = []
    if settings.blender_path:
        candidates.append(Path(settings.blender_path).expanduser())
    which = shutil.which("blender")
    if which:
        candidates.append(Path(which))
    if os.name == "nt":
        for base in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Blender Foundation",
        ):
            if base.is_dir():
                candidates.extend(sorted(base.glob("Blender */blender.exe"), reverse=True))
        steam = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"
        candidates.append(steam / "steamapps" / "common" / "Blender" / "blender.exe")
    elif os.name == "posix":
        candidates.extend(
            [
                Path("/usr/bin/blender"),
                Path("/usr/local/bin/blender"),
                Path("/snap/bin/blender"),
                Path("/opt/blender/blender"),
            ]
        )
    if shutil.which("blender"):
        candidates.append(Path(shutil.which("blender")))  # type: ignore[arg-type]
    return candidates


def _version_tuple(version: str | None) -> tuple[int, ...]:
    if not version:
        return ()
    parts = re.findall(r"\d+", version)
    return tuple(int(part) for part in parts[:3])


def find_blender(force: bool = False) -> BlenderInfo:
    global _cache
    if not force and _cache and time.monotonic() - _cache[0] < 60:
        return _cache[1]
    seen: set[str] = set()
    errors: list[str] = []
    for candidate in _candidate_paths():
        try:
            resolved = str(candidate.resolve())
        except OSError:
            continue
        if resolved in seen or not candidate.is_file():
            continue
        seen.add(resolved)
        try:
            proc = subprocess.run(
                [resolved, "--version"],
                capture_output=True,
                text=True,
                timeout=25,
                env=_isolated_env(),
            )
        except Exception as exc:
            errors.append(f"{candidate}: {type(exc).__name__}: {exc}")
            continue
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        match = re.search(r"Blender\s+([0-9]+\.[0-9]+\.[0-9]+[^\s]*)", output)
        version = match.group(1) if match else None
        if proc.returncode == 0 and version:
            info = BlenderInfo(
                available=True,
                path=resolved,
                version=version,
                version_tuple=_version_tuple(version),
            )
            _cache = (time.monotonic(), info)
            return info
        errors.append(f"{candidate}: exit {proc.returncode}")
    info = BlenderInfo(
        available=False,
        path=None,
        version=None,
        version_tuple=(),
        error="; ".join(errors[-3:]) or "Blender was not found. Set BLENDER_PATH.",
    )
    _cache = (time.monotonic(), info)
    return info


def _isolated_env() -> dict[str, str]:
    env = os.environ.copy()
    config = settings.tmp_dir / "blender-isolated" / "config"
    scripts = settings.tmp_dir / "blender-isolated" / "scripts"
    config.mkdir(parents=True, exist_ok=True)
    scripts.mkdir(parents=True, exist_ok=True)
    env["BLENDER_USER_CONFIG"] = str(config)
    env["BLENDER_USER_SCRIPTS"] = str(scripts)
    env["PYTHONNOUSERSITE"] = "1"
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    return env


def _run_script(
    script: Path,
    script_args: list[str],
    timeout_seconds: int,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    info = find_blender()
    if not info.available or not info.path:
        raise RuntimeError(info.error or "Blender is not available")
    command = [
        info.path,
        "--background",
        "--factory-startup",
        "-Y",
        "--python-exit-code",
        "1",
        "--python",
        str(script),
        "--",
        *script_args,
    ]
    env = _isolated_env()
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        env=env,
    )


def inspect_blend(blend_path: Path, timeout_seconds: int = 240) -> dict[str, Any]:
    out = settings.tmp_dir / f"inspect_{time.time_ns()}.json"
    script = settings.workers_dir / "inspect_project.py"
    try:
        proc = _run_script(
            script,
            ["--blend", str(blend_path), "--out", str(out)],
            timeout_seconds=timeout_seconds,
        )
        if out.is_file():
            payload = json.loads(out.read_text(encoding="utf-8"))
            payload["stdout"] = (proc.stdout or "")[-8000:]
            payload["stderr"] = (proc.stderr or "")[-8000:]
            payload["returncode"] = proc.returncode
            return payload
        return {
            "ok": False,
            "error": f"Blender inspector produced no result (exit {proc.returncode})",
            "stdout": (proc.stdout or "")[-8000:],
            "stderr": (proc.stderr or "")[-8000:],
            "returncode": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Blender project inspection timed out"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        out.unlink(missing_ok=True)


def probe_gpu(timeout_seconds: int = 120) -> dict[str, Any]:
    out = settings.tmp_dir / f"gpu_{time.time_ns()}.json"
    script = settings.workers_dir / "gpu_probe.py"
    try:
        proc = _run_script(script, ["--out", str(out)], timeout_seconds=timeout_seconds)
        if out.is_file():
            payload = json.loads(out.read_text(encoding="utf-8"))
            payload["returncode"] = proc.returncode
            return payload
        return {
            "gpu_usable": False,
            "error": f"GPU probe produced no result (exit {proc.returncode})",
            "stderr": (proc.stderr or "")[-4000:],
        }
    except subprocess.TimeoutExpired:
        return {"gpu_usable": False, "error": "GPU probe timed out"}
    except Exception as exc:
        return {"gpu_usable": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        out.unlink(missing_ok=True)


def ffmpeg_info() -> dict[str, Any]:
    executable = settings.ffmpeg_path
    if Path(executable).is_file():
        path = str(Path(executable).resolve())
    else:
        path = shutil.which(executable) or ""
    if not path:
        return {"available": False, "path": None, "version": None, "error": "FFmpeg not found"}
    try:
        proc = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=15)
    except Exception as exc:
        return {"available": False, "path": path, "version": None, "error": f"{type(exc).__name__}: {exc}"}
    first = (proc.stdout or "").splitlines()[0] if proc.stdout else ""
    return {
        "available": proc.returncode == 0,
        "path": path,
        "version": first.replace("ffmpeg version ", "").split(" ")[0] if first else None,
        "error": None if proc.returncode == 0 else (proc.stderr or "")[-1000:],
    }
