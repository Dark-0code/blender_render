"""Detect usable GPU rendering devices from inside Blender.

Writes JSON to --out. This script never claims a GPU is usable unless Blender's
Cycles backend reports a non-CPU device. nvidia-smi data is reported separately.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import bpy


def _args() -> str:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    if "--out" in argv:
        index = argv.index("--out")
        if index + 1 < len(argv):
            return argv[index + 1]
    raise SystemExit("Usage: --out <gpu.json>")


def nvidia_smi() -> dict:
    executable = shutil.which("nvidia-smi")
    if not executable:
        return {"available": False, "error": "nvidia-smi not found", "gpus": []}
    command = [
        executable,
        "--query-gpu=index,name,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except Exception as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}", "gpus": []}
    if proc.returncode != 0:
        return {"available": False, "error": (proc.stderr or proc.stdout).strip()[:1000], "gpus": []}
    gpus = []
    for line in proc.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) >= 4:
            gpus.append(
                {
                    "index": parts[0],
                    "name": parts[1],
                    "memory_total_mb": parts[2],
                    "driver_version": parts[3],
                }
            )
    return {"available": bool(gpus), "error": None, "gpus": gpus}


def cycles_devices() -> dict:
    result = {
        "backend": None,
        "devices": [],
        "gpu_devices": [],
        "cuda_available": False,
        "optix_available": False,
        "error": None,
    }
    try:
        addon = bpy.context.preferences.addons.get("cycles")
        if addon is None:
            result["error"] = "Cycles addon is not enabled"
            return result
        prefs = addon.preferences
        backends = []
        for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                prefs.compute_device_type = backend
                prefs.get_devices()
                devices = [
                    {
                        "name": device.name,
                        "type": device.type,
                        "use": bool(device.use),
                    }
                    for device in prefs.devices
                ]
                gpu_devices = [device for device in devices if device["type"] != "CPU"]
                backends.append({"backend": backend, "devices": devices, "gpu_count": len(gpu_devices)})
                if gpu_devices:
                    result["backend"] = backend
                    result["devices"] = devices
                    result["gpu_devices"] = gpu_devices
                    result["cuda_available"] = backend == "CUDA" or any(
                        device["type"] == "CUDA" for device in gpu_devices
                    )
                    result["optix_available"] = backend == "OPTIX" or any(
                        device["type"] == "OPTIX" for device in gpu_devices
                    )
                    break
            except Exception as exc:  # Unsupported backend raises TypeError on some builds.
                backends.append({"backend": backend, "error": f"{type(exc).__name__}: {exc}"})
        result["backends_checked"] = backends
        if not result["gpu_devices"]:
            # Still report CPU devices for diagnostics.
            try:
                prefs.compute_device_type = "NONE"
            except Exception:
                pass
            prefs.get_devices()
            result["devices"] = [
                {"name": device.name, "type": device.type, "use": bool(device.use)}
                for device in prefs.devices
            ]
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def main() -> None:
    smi = nvidia_smi()
    cycles = cycles_devices()
    gpu_usable = bool(cycles.get("gpu_devices"))
    payload = {
        "checked_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "blender_version": bpy.app.version_string,
        "platform": sys.platform,
        "hostname": os.environ.get("HOSTNAME") or os.environ.get("COMPUTERNAME"),
        "nvidia_smi": smi,
        "cycles": cycles,
        "gpu_usable": gpu_usable,
        "gpu_count": len(cycles.get("gpu_devices", [])),
        "summary": (
            f"{len(cycles.get('gpu_devices', []))} usable Cycles GPU device(s) via {cycles.get('backend')}"
            if gpu_usable
            else "No usable Cycles GPU device detected; CPU rendering only"
        ),
    }
    out = Path(_args())
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, out)
    print("GPU_PROBE_RESULT " + json.dumps(payload))


if __name__ == "__main__":
    main()
