"""Inspect a .blend file without rendering it.

Run with:
  blender -b --factory-startup -Y --python inspect_project.py -- --blend X --out Y
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

import bpy


def _args() -> tuple[str, str]:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    blend = None
    out = None
    i = 0
    while i < len(argv):
        if argv[i] == "--blend" and i + 1 < len(argv):
            blend = argv[i + 1]
            i += 2
        elif argv[i] == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
            i += 2
        else:
            i += 1
    if not blend or not out:
        raise SystemExit("Usage: --blend <file.blend> --out <result.json>")
    return blend, out


def _resolve(filepath: str, library=None) -> str:
    try:
        return os.path.normpath(bpy.path.abspath(filepath, library=library))
    except Exception:
        try:
            return os.path.normpath(bpy.path.abspath(filepath))
        except Exception:
            return filepath


def _add_missing(missing: list[dict], kind: str, name: str, filepath: str, library=None) -> None:
    if not filepath or filepath.startswith("<"):
        return
    resolved = _resolve(filepath, library=library)
    if not os.path.exists(resolved):
        missing.append(
            {
                "type": kind,
                "name": name,
                "path": filepath,
                "resolved_path": resolved,
                "relative": filepath.startswith("//"),
            }
        )


def collect_missing_assets() -> list[dict]:
    missing: list[dict] = []
    for image in bpy.data.images:
        if getattr(image, "packed_file", None):
            continue
        if getattr(image, "source", "") not in {"FILE", "SEQUENCE", "MOVIE", "TILED"}:
            continue
        _add_missing(missing, "image", image.name, getattr(image, "filepath", ""), image.library)
    for library in bpy.data.libraries:
        _add_missing(missing, "library", library.name, getattr(library, "filepath", ""))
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
                _add_missing(missing, kind, item.name, filepath, getattr(item, "library", None))
    # Unique by type + resolved path.
    seen = set()
    unique = []
    for entry in missing:
        key = (entry["type"], entry["resolved_path"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(entry)
    return unique


def collect_inspection(blend_path: Path) -> dict:
    scene = bpy.context.scene
    if scene is None:
        raise RuntimeError("No active scene in project")
    render = scene.render
    missing = collect_missing_assets()
    external_images = 0
    packed_images = 0
    for image in bpy.data.images:
        if getattr(image, "packed_file", None):
            packed_images += 1
        elif getattr(image, "source", "") == "FILE" and getattr(image, "filepath", ""):
            external_images += 1
    libraries = []
    for lib in bpy.data.libraries:
        libraries.append({"name": lib.name, "filepath": getattr(lib, "filepath", "")})
    camera = scene.camera.name if scene.camera else None
    engine = getattr(render, "engine", "UNKNOWN")
    # Blender 4.2+ renamed Eevee to BLENDER_EEVEE_NEXT. Keep the raw ID and a friendly label.
    engine_label = {
        "CYCLES": "Cycles",
        "BLENDER_EEVEE": "Eevee",
        "BLENDER_EEVEE_NEXT": "Eevee",
        "BLENDER_WORKBENCH": "Workbench",
    }.get(engine, engine)
    version = tuple(bpy.data.version)
    file_version = ".".join(str(part) for part in version)
    file_size = blend_path.stat().st_size if blend_path.exists() else 0
    return {
        "blender_version": bpy.app.version_string,
        "blender_version_tuple": list(bpy.app.version),
        "file_blender_version": file_version,
        "file_size_bytes": file_size,
        "scene_name": scene.name,
        "scene_count": len(bpy.data.scenes),
        "engine": engine,
        "engine_label": engine_label,
        "camera": camera,
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "frame_current": scene.frame_current,
        "fps": render.fps,
        "fps_base": getattr(render, "fps_base", 1.0),
        "resolution_x": render.resolution_x,
        "resolution_y": render.resolution_y,
        "resolution_percentage": render.resolution_percentage,
        "objects": len(bpy.data.objects),
        "materials": len(bpy.data.materials),
        "images": len(bpy.data.images),
        "external_images": external_images,
        "packed_images": packed_images,
        "libraries": libraries,
        "actions": len(bpy.data.actions),
        "missing_assets": missing,
        "missing_asset_count": len(missing),
        "warnings": [
            f"{len(missing)} external asset(s) are missing."
        ]
        if missing
        else [],
    }


def main() -> None:
    blend_path, out_path = _args()
    result = {"ok": False, "error": None}
    try:
        path = Path(blend_path).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Blend file not found: {path}")
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
        result["ok"] = True
        result["inspection"] = collect_inspection(path)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()
    finally:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(result, indent=2), encoding="utf-8")
        os.replace(tmp, target)
        print("INSPECT_RESULT " + json.dumps({"ok": result.get("ok"), "error": result.get("error")}))
    if not result.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
