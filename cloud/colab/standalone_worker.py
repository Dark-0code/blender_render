"""Standalone Blender render worker for Google Colab.

This script runs *inside* Blender and is intentionally self-contained. It does
not import the Renderfarm backend and does not need OAuth credentials. The
notebook copies it to /content/renderfarm_worker.py and invokes it with:

    blender -b --factory-startup -Y --python-exit-code 1 \
        --python /content/renderfarm_worker.py -- --config job.json

Rendering is frame-by-frame so a Colab disconnect can be resumed. Completed
frames are copied to Google Drive immediately and marked with a small ``.done``
file in ``<output>/_renderfarm/completed``. On rerun, frames with a valid file
and marker are skipped.

Exit codes:
    0  all frames rendered and present on Drive
    2  missing external assets and ACKNOWLEDGE_MISSING_ASSETS is false
    3  one or more frames are missing or failed after retries
    4  a rendered frame could not be uploaded to Google Drive
    5  configuration or project error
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


class MissingAssetsError(RuntimeError):
    """Raised when the project references external files that are not present."""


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
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def is_valid_frame(path: Path, output_format: str) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 16:
            return False
        with path.open("rb") as handle:
            head = handle.read(16)
    except OSError:
        return False
    if output_format == "PNG":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if output_format == "JPEG":
        return head.startswith(b"\xff\xd8\xff")
    if output_format == "OPEN_EXR":
        return head.startswith(b"\x76\x2f\x31\x01")
    return False


def frame_path(directory: Path, frame: int, output_format: str, width: int) -> Path:
    return directory / f"frame_{frame:0{width}d}{FORMAT_EXT[output_format]}"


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
    requested = str(config.get("device", "gpu")).lower()
    engine = str(config.get("engine", "cycles")).lower()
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
    engine = str(config.get("engine", "cycles")).lower()
    output_format = str(config.get("output_format", "PNG")).upper()
    engine_id = set_engine(scene, engine)
    render = scene.render
    resolution_x = int(config.get("resolution_x") or 0)
    resolution_y = int(config.get("resolution_y") or 0)
    resolution_percentage = int(config.get("resolution_percentage") or 0)
    if resolution_x > 0:
        render.resolution_x = resolution_x
    if resolution_y > 0:
        render.resolution_y = resolution_y
    if resolution_percentage > 0:
        render.resolution_percentage = resolution_percentage
    fps = int(config.get("fps") or 0)
    if fps > 0:
        render.fps = fps
        render.fps_base = 1.0
    render.image_settings.file_format = output_format
    if output_format == "PNG":
        render.image_settings.color_mode = "RGB"
        render.image_settings.color_depth = "8"
        render.image_settings.compression = 15
    elif output_format == "JPEG":
        render.image_settings.color_mode = "RGB"
        render.image_settings.quality = 92
    elif output_format == "OPEN_EXR":
        render.image_settings.color_mode = "RGBA"
        render.image_settings.color_depth = "16"
        try:
            render.image_settings.exr_codec = "ZIP"
        except Exception:
            pass
    else:
        raise RuntimeError(f"Unsupported output format: {output_format}")
    samples = int(config.get("samples") or 0)
    denoise = bool(config.get("denoise", True))
    if engine == "cycles":
        if samples > 0:
            scene.cycles.samples = samples
        scene.cycles.use_denoising = denoise
        try:
            scene.cycles.use_adaptive_sampling = True
        except Exception:
            pass
        effective_samples = int(scene.cycles.samples)
    else:
        if samples > 0:
            if hasattr(scene.eevee, "taa_render_samples"):
                scene.eevee.taa_render_samples = samples
            elif hasattr(scene.eevee, "taa_samples"):
                scene.eevee.taa_samples = samples
        effective_samples = samples
        if hasattr(scene.eevee, "taa_render_samples"):
            effective_samples = int(scene.eevee.taa_render_samples)
        elif hasattr(scene.eevee, "taa_samples"):
            effective_samples = int(scene.eevee.taa_samples)
    return {
        "engine_id": engine_id,
        "engine": engine,
        "samples": effective_samples,
        "denoise": denoise,
        "resolution": [
            int(render.resolution_x),
            int(render.resolution_y),
            int(render.resolution_percentage),
        ],
        "output_format": output_format,
        "fps": int(render.fps),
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
    if not is_valid_frame(produced, output_format):
        raise RuntimeError(f"Rendered file for frame {frame} is invalid: {produced.name}")
    if final_path.exists():
        final_path.unlink()
    os.replace(produced, final_path)
    if not is_valid_frame(final_path, output_format):
        raise RuntimeError(f"Rendered frame {frame} failed image validation")


def copy_to_drive(source: Path, destination: Path, attempts: int = 4) -> None:
    """Copy a frame to the mounted Drive, using a temporary file when possible."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(destination.name + ".part")
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            tmp.unlink(missing_ok=True)
            shutil.copy2(source, tmp)
            if tmp.stat().st_size != source.stat().st_size:
                raise OSError("size mismatch after copy")
            try:
                os.replace(tmp, destination)
            except OSError:
                # Some FUSE configurations do not support rename; fall back to
                # a direct copy and remove the temporary file.
                shutil.copy2(source, destination)
                tmp.unlink(missing_ok=True)
            return
        except Exception as exc:
            last_error = exc
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            if attempt < attempts:
                time.sleep(min(2 * attempt, 8))
    raise RuntimeError(f"Could not copy {source.name} to Google Drive: {last_error}")


def write_marker(marker: Path, attempts: int = 3) -> None:
    marker.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            marker.write_text(now_iso(), encoding="utf-8")
            return
        except Exception as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(attempt)
    raise RuntimeError(f"Could not write completion marker {marker.name}: {last_error}")


def frame_is_complete(
    frame: int,
    output_format: str,
    width: int,
    local_dir: Path,
    drive_dir: Path | None,
    marker_dir: Path | None,
) -> bool:
    if drive_dir is not None and marker_dir is not None:
        remote = frame_path(drive_dir, frame, output_format, width)
        marker = marker_dir / (remote.name + ".done")
        return marker.is_file() and is_valid_frame(remote, output_format)
    return is_valid_frame(frame_path(local_dir, frame, output_format, width), output_format)


def reconcile_local_frames(
    frames: list[int],
    output_format: str,
    width: int,
    local_dir: Path,
    drive_dir: Path | None,
    marker_dir: Path | None,
    overwrite: bool,
) -> set[int]:
    """Copy locally rendered frames to Drive before rendering new ones."""
    completed: set[int] = set()
    if drive_dir is None or marker_dir is None:
        for frame in frames:
            if is_valid_frame(frame_path(local_dir, frame, output_format, width), output_format):
                completed.add(frame)
        return completed
    for frame in frames:
        local = frame_path(local_dir, frame, output_format, width)
        remote = frame_path(drive_dir, frame, output_format, width)
        marker = marker_dir / (remote.name + ".done")
        if not overwrite and marker.is_file() and is_valid_frame(remote, output_format):
            completed.add(frame)
            continue
        if not overwrite and is_valid_frame(local, output_format):
            log(f"Found local frame {frame}; copying it to Drive")
            copy_to_drive(local, remote)
            write_marker(marker)
            completed.add(frame)
    return completed


def main() -> int:
    config_path = parse_args()
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    blend_path = Path(config["blend_path"]).expanduser().resolve()
    local_dir = Path(config["local_output_dir"]).expanduser().resolve()
    drive_dir = Path(config["drive_frames_dir"]).expanduser() if config.get("drive_frames_dir") else None
    state_dir = Path(config["drive_state_dir"]).expanduser() if config.get("drive_state_dir") else None
    marker_dir = state_dir / "completed" if state_dir else None
    output_format = str(config.get("output_format", "PNG")).upper()
    if output_format not in FORMAT_EXT:
        raise SystemExit(f"Unsupported output format: {output_format}")
    retries = max(0, int(config.get("max_frame_retries", 2)))
    overwrite = bool(config.get("overwrite_existing", False))
    acknowledge_missing = bool(config.get("acknowledge_missing_assets", False))

    manifest: dict = {
        "status": "preparing",
        "error": None,
        "started_at": now_iso(),
        "updated_at": now_iso(),
        "completed_at": None,
        "blend_path": str(blend_path),
        "output_format": output_format,
        "frame_start": None,
        "frame_end": None,
        "total_frames": 0,
        "completed_frames": 0,
        "failed_frames": 0,
        "current_frame": None,
        "progress": 0.0,
        "frames": {},
        "missing_frames": [],
        "missing_assets": [],
        "gpu": None,
        "render": None,
        "blender_version": bpy.app.version_string,
        "warnings": [],
    }

    last_drive_status = 0.0

    def persist(status: str | None = None, drive: bool = True) -> None:
        nonlocal last_drive_status
        if status:
            manifest["status"] = status
        manifest["updated_at"] = now_iso()
        frames = manifest["frames"].values()
        manifest["completed_frames"] = sum(1 for item in frames if item["status"] == "completed")
        manifest["failed_frames"] = sum(1 for item in frames if item["status"] == "failed")
        total = manifest["total_frames"]
        manifest["progress"] = round(100.0 * manifest["completed_frames"] / total, 2) if total else 0.0
        manifest["missing_frames"] = [
            int(frame)
            for frame, item in manifest["frames"].items()
            if item["status"] != "completed"
        ]
        atomic_write_json(local_dir.parent / "status.json", manifest)
        should_write_drive = (
            drive
            and state_dir is not None
            and (
                manifest["status"] in {"completed", "failed"}
                or time.monotonic() - last_drive_status >= 5.0
            )
        )
        if should_write_drive:
            try:
                atomic_write_json(state_dir / "status.json", manifest)
                last_drive_status = time.monotonic()
            except Exception as exc:
                log(f"Could not update Drive status (render continues): {type(exc).__name__}: {exc}")
        print(
            "RENDERFARM_PROGRESS "
            + json.dumps(
                {
                    "status": manifest["status"],
                    "completed_frames": manifest["completed_frames"],
                    "failed_frames": manifest["failed_frames"],
                    "total_frames": total,
                    "current_frame": manifest["current_frame"],
                    "progress": manifest["progress"],
                    "missing_frames": manifest["missing_frames"][:50],
                    "gpu": manifest.get("gpu"),
                }
            ),
            flush=True,
        )

    try:
        local_dir.mkdir(parents=True, exist_ok=True)
        if drive_dir is not None:
            drive_dir.mkdir(parents=True, exist_ok=True)
        if marker_dir is not None:
            marker_dir.mkdir(parents=True, exist_ok=True)
        if not blend_path.is_file():
            raise FileNotFoundError(f"Blend file not found: {blend_path}")
        log(f"Opening {blend_path.name}")
        bpy.ops.wm.open_mainfile(filepath=str(blend_path), load_ui=False)
        scene = bpy.context.scene
        if scene is None:
            raise RuntimeError("The project has no active scene")

        frame_start = int(config.get("frame_start") or 0)
        frame_end = int(config.get("frame_end") or 0)
        if frame_start <= 0:
            frame_start = int(scene.frame_start)
        if frame_end <= 0:
            frame_end = int(scene.frame_end)
        if frame_end < frame_start:
            raise RuntimeError(
                f"Invalid frame range: {frame_start}-{frame_end}. The end frame must be >= the start frame."
            )
        if frame_start < 0:
            raise RuntimeError(
                f"Negative frame numbers are not supported: {frame_start}. "
                "Set a frame range that starts at 0 or higher."
            )
        width = max(4, len(str(frame_end)))
        frames = list(range(frame_start, frame_end + 1))
        manifest["frame_start"] = frame_start
        manifest["frame_end"] = frame_end
        manifest["total_frames"] = len(frames)
        manifest["frames"] = {
            str(frame): {
                "status": "pending",
                "attempts": 0,
                "file": frame_path(local_dir, frame, output_format, width).name,
            }
            for frame in frames
        }

        missing_assets = collect_missing_assets()
        manifest["missing_assets"] = missing_assets
        if missing_assets:
            preview = ", ".join(f"{entry['type']}:{entry['name']}" for entry in missing_assets[:8])
            log(f"MISSING_ASSETS {json.dumps(missing_assets[:20])}")
            if not acknowledge_missing:
                raise MissingAssetsError(
                    f"Project has {len(missing_assets)} missing external asset(s): {preview}. "
                    "Rendering was blocked. Put the assets next to the .blend (or use a ZIP with the "
                    "same folder layout), or set ACKNOWLEDGE_MISSING_ASSETS=True and rerun."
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
        log(
            f"Frames {frame_start}-{frame_end} ({len(frames)} total), "
            f"resolution {manifest['render']['resolution'][0]}x{manifest['render']['resolution'][1]} "
            f"@ {manifest['render']['resolution'][2]}%, format {output_format}"
        )
        persist("rendering")

        if overwrite and drive_dir is not None and marker_dir is not None:
            for frame in frames:
                marker = marker_dir / (
                    frame_path(drive_dir, frame, output_format, width).name + ".done"
                )
                try:
                    marker.unlink(missing_ok=True)
                except Exception as exc:
                    log(
                        f"Could not remove old marker for frame {frame} "
                        f"(the frame will still be re-rendered): {type(exc).__name__}: {exc}"
                    )

        completed = reconcile_local_frames(
            frames,
            output_format,
            width,
            local_dir,
            drive_dir,
            marker_dir,
            overwrite,
        )
        if completed:
            log(f"Resume: {len(completed)} frame(s) already complete")
        for frame in frames:
            entry = manifest["frames"][str(frame)]
            if frame in completed:
                entry.update({"status": "completed", "attempts": 0, "skipped": True})
                continue
            manifest["current_frame"] = frame
            last_error = None
            local = frame_path(local_dir, frame, output_format, width)
            rendered = False
            for attempt in range(1, retries + 2):
                entry["attempts"] = attempt
                entry["status"] = "rendering"
                persist("rendering", drive=False)
                started = time.monotonic()
                try:
                    log(f"Rendering frame {frame} (attempt {attempt})")
                    render_frame(scene, frame, local, output_format)
                    elapsed = round(time.monotonic() - started, 2)
                    entry.update(
                        {
                            "error": None,
                            "seconds": elapsed,
                            "file": local.name,
                            "attempts": attempt,
                        }
                    )
                    rendered = True
                    break
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"
                    log(f"Frame {frame} attempt {attempt} failed: {last_error}")
                    traceback.print_exc()
                    time.sleep(min(2 * attempt, 5))
            if not rendered:
                entry.update({"status": "failed", "error": last_error})
                log(f"Frame {frame} failed after retries")
                manifest["current_frame"] = frame
                persist("rendering")
                continue

            if drive_dir is not None and marker_dir is not None:
                try:
                    remote = frame_path(drive_dir, frame, output_format, width)
                    copy_to_drive(local, remote)
                    write_marker(marker_dir / (remote.name + ".done"))
                except Exception as exc:
                    entry.update(
                        {
                            "status": "failed",
                            "error": f"Drive upload failed: {type(exc).__name__}: {exc}",
                        }
                    )
                    manifest["error"] = (
                        f"Frame {frame} rendered locally but could not be copied to Google Drive: "
                        f"{type(exc).__name__}: {exc}. The local frame is kept; rerun this cell "
                        "after Drive reconnects to upload it and continue."
                    )
                    manifest["current_frame"] = None
                    persist("failed")
                    log(manifest["error"])
                    return 4
            entry["status"] = "completed"
            log(f"Frame {frame} completed in {entry.get('seconds', 0)}s")
            manifest["current_frame"] = frame
            persist("rendering")
        manifest["current_frame"] = None
        persist("rendering")

        missing = [
            int(frame)
            for frame, item in manifest["frames"].items()
            if item["status"] != "completed"
        ]
        if missing:
            manifest["error"] = (
                f"{len(missing)} frame(s) are missing or failed: "
                + ", ".join(str(frame) for frame in missing[:20])
            )
            persist("failed")
            return 3

        # Final verification: a marker alone is not enough; the image must be
        # readable. This catches interrupted Drive copies.
        if drive_dir is not None and marker_dir is not None:
            unverified = [
                frame
                for frame in frames
                if not frame_is_complete(frame, output_format, width, local_dir, drive_dir, marker_dir)
            ]
            if unverified:
                manifest["error"] = (
                    f"{len(unverified)} frame(s) are not verified on Google Drive: "
                    + ", ".join(str(frame) for frame in unverified[:20])
                )
                persist("failed")
                return 3

        manifest["completed_at"] = now_iso()
        persist("completed")
        render_info = {
            "blender_version": bpy.app.version_string,
            "gpu": manifest["gpu"],
            "render": manifest["render"],
            "frame_start": frame_start,
            "frame_end": frame_end,
            "total_frames": len(frames),
            "output_format": output_format,
            "missing_assets": missing_assets,
            "warnings": manifest["warnings"],
            "completed_at": manifest["completed_at"],
        }
        atomic_write_json(local_dir.parent / "render_info.json", render_info)
        if state_dir is not None:
            try:
                atomic_write_json(state_dir / "render_info.json", render_info)
            except Exception as exc:
                log(f"Could not write render_info.json to Drive: {type(exc).__name__}: {exc}")
        print("RENDERFARM_DONE " + json.dumps(render_info), flush=True)
        log("All frames completed and verified")
        return 0
    except MissingAssetsError as exc:
        manifest["error"] = str(exc)
        manifest["traceback"] = traceback.format_exc()
        persist("failed")
        log(f"FATAL: {manifest['error']}")
        return 2
    except Exception as exc:
        manifest["error"] = f"{type(exc).__name__}: {exc}"
        manifest["traceback"] = traceback.format_exc()
        persist("failed")
        log(f"FATAL: {manifest['error']}")
        return 5
    finally:
        try:
            persist(drive=True)
        except Exception:
            pass


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
