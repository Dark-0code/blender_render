"""Render a Blender project frame-by-frame with resume support.

This script runs inside Blender. It is controlled by Renderfarm and does not
execute scripts embedded in the .blend file (Blender is launched with
--disable-autoexec --factory-startup).

Usage:
  blender -b --factory-startup -Y --python render_worker.py -- --config job.json
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import bpy

FORMAT_EXT = {"PNG": ".png", "JPEG": ".jpg", "OPEN_EXR": ".exr"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def log(message: str) -> None:
    print(f"[renderfarm] {message}", flush=True)


def parse_args() -> Path:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    if "--config" not in argv:
        raise SystemExit("Usage: --config <job.json>")
    index = argv.index("--config")
    if index + 1 >= len(argv):
        raise SystemExit("Usage: --config <job.json>")
    return Path(argv[index + 1])


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    # Windows can briefly deny the replace while another process is reading the
    # previous manifest (the dashboard and the Colab runtime poll it). Retry
    # instead of failing a render over a transient sharing violation.
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def is_valid_frame(path: Path, output_format: str) -> bool:
    if not path.is_file() or path.stat().st_size < 16:
        return False
    with path.open("rb") as handle:
        head = handle.read(16)
    if output_format == "PNG":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if output_format == "JPEG":
        return head.startswith(b"\xff\xd8\xff")
    if output_format == "OPEN_EXR":
        return head.startswith(b"\x76\x2f\x31\x01")
    return False


def frame_path(output_dir: Path, frame: int, output_format: str, width: int) -> Path:
    return output_dir / f"frame_{frame:0{width}d}{FORMAT_EXT[output_format]}"


def resolve_path(filepath: str, library=None) -> str:
    try:
        return os.path.normpath(bpy.path.abspath(filepath, library=library))
    except Exception:
        try:
            return os.path.normpath(bpy.path.abspath(filepath))
        except Exception:
            return filepath


def collect_missing_assets() -> list[dict]:
    missing: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, name: str, filepath: str, library=None) -> None:
        if not filepath or filepath.startswith("<"):
            return
        resolved = resolve_path(filepath, library=library)
        key = (kind, resolved)
        if key in seen or os.path.exists(resolved):
            return
        seen.add(key)
        missing.append(
            {
                "type": kind,
                "name": name,
                "path": filepath,
                "resolved_path": resolved,
            }
        )

    for image in bpy.data.images:
        if getattr(image, "packed_file", None):
            continue
        if getattr(image, "source", "") not in {"FILE", "SEQUENCE", "MOVIE", "TILED"}:
            continue
        add("image", image.name, getattr(image, "filepath", ""), image.library)
    for library in bpy.data.libraries:
        add("library", library.name, getattr(library, "filepath", ""))
    for collection_name, kind in (
        ("fonts", "font"),
        ("sounds", "sound"),
        ("movieclips", "movieclip"),
        ("volumes", "volume"),
        ("cache_files", "cache"),
    ):
        collection = getattr(bpy.data, collection_name, None)
        if collection is None:
            continue
        for item in collection:
            if getattr(item, "packed_file", None):
                continue
            filepath = getattr(item, "filepath", "")
            if filepath:
                add(kind, item.name, filepath, getattr(item, "library", None))
    return missing


def nvidia_smi() -> dict:
    executable = shutil.which("nvidia-smi")
    if not executable:
        return {"available": False, "error": "nvidia-smi not found", "gpus": []}
    try:
        proc = subprocess.run(
            [
                executable,
                "--query-gpu=index,name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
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


def configure_cycles_gpu(scene) -> dict:
    smi = nvidia_smi()
    result = {
        "requested": "gpu",
        "device": "CPU",
        "backend": None,
        "gpu_name": None,
        "gpu_memory_mb": None,
        "cuda_available": False,
        "optix_available": False,
        "nvidia_smi": smi,
        "reason": None,
        "cycles_devices": [],
    }
    addon = bpy.context.preferences.addons.get("cycles")
    if addon is None:
        result["reason"] = "Cycles addon is not available"
        return result
    prefs = addon.preferences
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            devices = [
                {"name": device.name, "type": device.type, "use": bool(device.use)}
                for device in prefs.devices
            ]
            gpu_devices = [device for device in devices if device["type"] != "CPU"]
            result["cycles_devices"] = devices
            if not gpu_devices:
                continue
            for device in prefs.devices:
                device.use = device.type != "CPU"
            scene.cycles.device = "GPU"
            result.update(
                {
                    "device": "GPU",
                    "backend": backend,
                    "gpu_name": ", ".join(device["name"] for device in gpu_devices),
                    "cuda_available": backend == "CUDA" or any(d["type"] == "CUDA" for d in gpu_devices),
                    "optix_available": backend == "OPTIX" or any(d["type"] == "OPTIX" for d in gpu_devices),
                    "reason": None,
                }
            )
            if smi.get("gpus"):
                result["gpu_memory_mb"] = smi["gpus"][0].get("memory_total_mb")
            return result
        except Exception as exc:
            log(f"Cycles backend {backend} unavailable: {type(exc).__name__}: {exc}")
    scene.cycles.device = "CPU"
    result["reason"] = "No non-CPU Cycles device was detected"
    return result


def configure_device(scene, config: dict) -> dict:
    requested = config.get("device", "auto")
    engine = config.get("engine", "cycles")
    allow_fallback = bool(config.get("allow_cpu_fallback", True))
    if engine == "cycles":
        if requested == "cpu":
            scene.cycles.device = "CPU"
            return {
                "requested": requested,
                "device": "CPU",
                "backend": None,
                "gpu_name": None,
                "cuda_available": False,
                "optix_available": False,
                "nvidia_smi": nvidia_smi(),
                "reason": "CPU explicitly selected",
                "cycles_devices": [],
            }
        info = configure_cycles_gpu(scene)
        if info["device"] != "GPU":
            if requested == "gpu" and not allow_fallback:
                raise RuntimeError(
                    "GPU rendering was required, but no usable GPU was detected. "
                    "The job was not silently switched to CPU."
                )
            scene.cycles.device = "CPU"
            info["device"] = "CPU"
            info["reason"] = (info.get("reason") or "No GPU available") + "; using CPU"
        return info
    # Eevee requires a graphics context. Do not pretend software GL is a GPU.
    if requested == "cpu":
        raise RuntimeError("Eevee cannot render on a CPU-only device in headless mode")
    smi = nvidia_smi()
    if not smi.get("gpus"):
        raise RuntimeError(
            "Eevee requires a usable GPU context, but no NVIDIA GPU was detected. "
            "Use Cycles with CPU fallback or run on a machine with a working GPU."
        )
    return {
        "requested": requested,
        "device": "GPU",
        "backend": "EEVEE",
        "gpu_name": ", ".join(gpu["name"] for gpu in smi["gpus"]),
        "gpu_memory_mb": smi["gpus"][0].get("memory_total_mb"),
        "cuda_available": True,
        "optix_available": False,
        "nvidia_smi": smi,
        "reason": None,
        "cycles_devices": [],
    }


def set_engine(scene, engine: str) -> str:
    candidates = ["CYCLES"] if engine == "cycles" else ["BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"]
    for candidate in candidates:
        try:
            scene.render.engine = candidate
            if scene.render.engine == candidate:
                return candidate
        except Exception:
            continue
    raise RuntimeError(f"Could not set Blender render engine for {engine}")


def configure_scene(scene, config: dict) -> dict:
    engine_id = set_engine(scene, config["engine"])
    render = scene.render
    render.resolution_x = int(config["resolution_x"])
    render.resolution_y = int(config["resolution_y"])
    render.resolution_percentage = int(config["resolution_percentage"])
    render.image_settings.file_format = config["output_format"]
    if config["output_format"] == "PNG":
        render.image_settings.color_mode = "RGB"
        render.image_settings.color_depth = "8"
        render.image_settings.compression = 15
    elif config["output_format"] == "JPEG":
        render.image_settings.color_mode = "RGB"
        render.image_settings.quality = 92
    else:
        render.image_settings.color_mode = "RGBA"
        render.image_settings.color_depth = "16"
        try:
            render.image_settings.exr_codec = "ZIP"
        except Exception:
            pass
    if config["engine"] == "cycles":
        scene.cycles.samples = int(config["samples"])
        scene.cycles.use_denoising = bool(config["denoise"])
        try:
            scene.cycles.use_adaptive_sampling = True
        except Exception:
            pass
    else:
        if hasattr(scene.eevee, "taa_render_samples"):
            scene.eevee.taa_render_samples = int(config["samples"])
        elif hasattr(scene.eevee, "taa_samples"):
            scene.eevee.taa_samples = int(config["samples"])
    return {
        "engine_id": engine_id,
        "engine": config["engine"],
        "samples": int(config["samples"]),
        "denoise": bool(config["denoise"]),
        "resolution": [
            int(config["resolution_x"]),
            int(config["resolution_y"]),
            int(config["resolution_percentage"]),
        ],
        "output_format": config["output_format"],
        "fps": int(config["fps"]),
    }


def render_frame(scene, frame: int, final_path: Path, output_format: str) -> None:
    scene.frame_set(frame)
    temp_base = final_path.with_name(".part_" + final_path.stem)
    for stale in final_path.parent.glob(".part_" + final_path.stem + ".*"):
        stale.unlink(missing_ok=True)
    scene.render.filepath = str(temp_base)
    scene.render.use_file_extension = True
    bpy.ops.render.render(write_still=True)
    candidates = sorted(final_path.parent.glob(".part_" + final_path.stem + ".*"))
    if not candidates:
        raise RuntimeError(f"Blender did not write an output file for frame {frame}")
    produced = candidates[0]
    if produced.suffix.lower() != final_path.suffix.lower():
        # Blender chooses the canonical extension; normalize it.
        if not is_valid_frame(produced, output_format):
            raise RuntimeError(f"Rendered file for frame {frame} is invalid: {produced.name}")
    if final_path.exists():
        final_path.unlink()
    os.replace(produced, final_path)
    if not is_valid_frame(final_path, output_format):
        raise RuntimeError(f"Rendered frame {frame} failed image validation")


def main() -> int:
    config_path = parse_args()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    output_dir = Path(config["output_dir"]).resolve()
    manifest_path = Path(config["manifest_path"]).resolve()
    blend_path = Path(config["blend_path"]).resolve()
    output_format = config["output_format"]
    frame_start = int(config["frame_start"])
    frame_end = int(config["frame_end"])
    width = max(4, len(str(frame_end)))
    total = frame_end - frame_start + 1
    retries = int(config.get("max_frame_retries", 2))
    pause_flag = Path(config["pause_flag_path"]) if config.get("pause_flag_path") else None

    manifest: dict = {
        "job_id": config.get("job_id"),
        "status": "preparing",
        "error": None,
        "started_at": now_iso(),
        "updated_at": now_iso(),
        "completed_at": None,
        "total_frames": total,
        "completed_frames": 0,
        "failed_frames": 0,
        "current_frame": None,
        "progress": 0.0,
        "frames": {
            str(frame): {"status": "pending", "attempts": 0, "file": frame_path(output_dir, frame, output_format, width).name}
            for frame in range(frame_start, frame_end + 1)
        },
        "missing_frames": [],
        "gpu": None,
        "render": None,
        "blender_version": bpy.app.version_string,
        "output_format": output_format,
        "frame_start": frame_start,
        "frame_end": frame_end,
        "warnings": [],
    }

    def persist(status: str | None = None) -> None:
        if status:
            manifest["status"] = status
        manifest["updated_at"] = now_iso()
        frames = manifest["frames"].values()
        manifest["completed_frames"] = sum(1 for item in frames if item["status"] == "completed")
        manifest["failed_frames"] = sum(1 for item in frames if item["status"] == "failed")
        manifest["progress"] = round(100.0 * manifest["completed_frames"] / total, 2) if total else 0.0
        manifest["missing_frames"] = [
            int(frame)
            for frame, item in manifest["frames"].items()
            if item["status"] != "completed"
        ]
        atomic_write_json(manifest_path, manifest)
        print(
            "RENDERFARM_PROGRESS "
            + json.dumps(
                {
                    "status": manifest["status"],
                    "completed_frames": manifest["completed_frames"],
                    "failed_frames": manifest["failed_frames"],
                    "current_frame": manifest["current_frame"],
                    "progress": manifest["progress"],
                    "missing_frames": manifest["missing_frames"][:50],
                    "gpu": manifest.get("gpu"),
                }
            ),
            flush=True,
        )

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        persist("preparing")
        if not blend_path.is_file():
            raise FileNotFoundError(f"Blend file not found: {blend_path}")
        log(f"Opening {blend_path.name}")
        bpy.ops.wm.open_mainfile(filepath=str(blend_path), load_ui=False)
        scene = bpy.context.scene
        if scene is None:
            raise RuntimeError("The project has no active scene")
        missing_assets = collect_missing_assets()
        manifest["missing_assets"] = missing_assets
        if missing_assets:
            if not config.get("acknowledge_missing_assets"):
                preview = ", ".join(
                    f"{entry['type']}:{entry['name']}" for entry in missing_assets[:8]
                )
                raise RuntimeError(
                    f"Project has {len(missing_assets)} missing external asset(s): {preview}. "
                    "Rendering was blocked. Fix the paths, package the assets, or explicitly acknowledge the warnings."
                )
            manifest["warnings"].append(
                f"Rendering with {len(missing_assets)} acknowledged missing asset(s)"
            )
            log(f"WARNING: {len(missing_assets)} missing assets acknowledged")
        manifest["render"] = configure_scene(scene, config)
        manifest["gpu"] = configure_device(scene, config)
        log(
            f"Engine={manifest['render']['engine_id']} device={manifest['gpu']['device']} "
            f"backend={manifest['gpu'].get('backend')} gpu={manifest['gpu'].get('gpu_name')}"
        )
        persist("rendering")
        for frame in range(frame_start, frame_end + 1):
            if pause_flag and pause_flag.exists():
                manifest["current_frame"] = None
                persist("paused")
                log("Pause requested; stopping before the next frame")
                return 3
            final = frame_path(output_dir, frame, output_format, width)
            entry = manifest["frames"][str(frame)]
            manifest["current_frame"] = frame
            if is_valid_frame(final, output_format):
                entry.update({"status": "completed", "attempts": 0, "skipped": True})
                log(f"Frame {frame} already exists; skipping")
                persist("rendering")
                continue
            last_error = None
            for attempt in range(1, retries + 2):
                entry["attempts"] = attempt
                entry["status"] = "rendering"
                persist("rendering")
                started = time.monotonic()
                try:
                    log(f"Rendering frame {frame} (attempt {attempt})")
                    render_frame(scene, frame, final, output_format)
                    elapsed = round(time.monotonic() - started, 2)
                    entry.update(
                        {
                            "status": "completed",
                            "error": None,
                            "seconds": elapsed,
                            "file": final.name,
                            "attempts": attempt,
                        }
                    )
                    log(f"Frame {frame} completed in {elapsed}s")
                    last_error = None
                    break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    log(f"Frame {frame} attempt {attempt} failed: {last_error}")
                    traceback.print_exc()
                    time.sleep(min(2 * attempt, 5))
            if last_error:
                entry.update({"status": "failed", "error": last_error})
                log(f"Frame {frame} failed after retries")
            manifest["current_frame"] = frame
            persist("rendering")
        manifest["current_frame"] = None
        persist()
        missing = [
            int(frame)
            for frame, item in manifest["frames"].items()
            if item["status"] != "completed"
        ]
        if missing:
            manifest["error"] = (
                f"{len(missing)} frame(s) are missing after rendering: "
                + ", ".join(str(frame) for frame in missing[:20])
            )
            persist("failed")
            return 2
        manifest["completed_at"] = now_iso()
        persist("completed")
        log("All frames completed")
        return 0
    except Exception as exc:
        manifest["error"] = f"{type(exc).__name__}: {exc}"
        manifest["traceback"] = traceback.format_exc()
        persist("failed")
        log(f"FATAL: {manifest['error']}")
        return 1
    finally:
        try:
            persist()
        except Exception:
            pass


if __name__ == "__main__":
    code = main()
    # Ensure Blender exits with the worker result.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
