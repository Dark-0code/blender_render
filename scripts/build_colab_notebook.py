#!/usr/bin/env python3
"""Build and validate the standalone Google Colab render notebook.

The notebook is intentionally self-contained: it installs Blender, mounts
Drive, renders frame-by-frame with the standalone worker, and assembles an MP4.
Run this script after editing ``cloud/colab/standalone_worker.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import nbformat as nbf

ROOT = Path(__file__).resolve().parents[1]
WORKER_PATH = ROOT / "cloud" / "colab" / "standalone_worker.py"
OUTPUT_PATH = ROOT / "cloud" / "colab" / "Blender_Render_Colab.ipynb"


INTRO = r"""
# Render a Blender project on a Colab GPU

This notebook renders a `.blend` file on the GPU that Google Colab assigns to
your session. Rendering happens **on Colab**, not on your PC. Frames are copied
to Google Drive as they finish, so a disconnect does not lose completed work.

## Before you start

1. Upload your project to Google Drive. The easiest option is a ZIP that keeps
   textures and other assets in the same relative folders as the `.blend`.
   The default location is:
   `MyDrive/BlenderRender/project.zip`
2. Open this notebook in Colab.
3. Select **Runtime -> Change runtime type -> Hardware accelerator -> GPU**.
4. Edit the paths and render settings in **cell 4**. The defaults expect
   `MyDrive/BlenderRender/project.zip`.
5. Select **Runtime -> Run all**. Authorize Google Drive when prompted.

The first run downloads the official Blender 5.2.5 Linux build (about 384 MB)
and installs a few runtime libraries. Later sessions download it again because
Colab runtimes are temporary.

## What it does

- Prints the **real GPU** reported by `nvidia-smi`; it does not claim a GPU
  exists when it does not.
- Renders one frame at a time with Cycles or Eevee.
- Copies every completed frame to Drive immediately and writes a `.done`
  marker in `<output>/_renderfarm/completed/`.
- Skips frames that already have a valid file and marker when you rerun after
  a disconnect.
- Detects missing external assets before rendering and refuses to silently
  render with missing textures, fonts, libraries, or caches.
- Assembles PNG or JPEG frames into an H.264 MP4 with FFmpeg.

## Output layout

```
<OUTPUT_DIR>/
  frames/                 rendered frames
  _renderfarm/
    status.json           live progress and errors
    render_info.json      GPU, engine, and render details
    render.log            Blender output from the last run
    completed/            one .done marker per completed frame
  <project>_<start>-<end>.mp4
```

## Important

- Free Colab sessions are temporary and GPU availability is not guaranteed.
  If the session disconnects, reopen the notebook, use the same paths, and
  **Run all** again. Completed frames are reused.
- Cycles is the recommended engine on Colab. Eevee needs a working headless
  GPU/EGL context and may fail even when Cycles GPU rendering works.
- `OPEN_EXR` output is supported for rendering, but this notebook does not
  assemble EXR frames into an MP4.
- Blender runs with `--factory-startup -Y`, which disables auto-execution of
  scripts embedded in the `.blend`. Only render projects you trust.
"""


GPU_CELL = r"""
#@title 1. Check the assigned GPU { display-mode: "form" }
import shutil
import subprocess

print("Checking the GPU that Colab assigned to this session...\n")

GPU_NAMES = []
if shutil.which("nvidia-smi") is None:
    print("WARNING: nvidia-smi was not found. This runtime does not appear to have an NVIDIA GPU.")
    print("In Colab, use Runtime -> Change runtime type -> Hardware accelerator -> GPU, then rerun this notebook.")
else:
    proc = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print("WARNING: nvidia-smi failed:")
        print((proc.stderr or proc.stdout).strip())
    else:
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        for line in lines:
            print("GPU:", line)
            GPU_NAMES.append(line.split(",")[0].strip())
        if not lines:
            print("WARNING: nvidia-smi returned no GPUs.")
        else:
            print("\nThis is the real GPU reported by the runtime. Rendering will use it if DEVICE is set to 'gpu'.")
            print("If this is not a GPU, stop now and change the runtime type before rendering.")

if not GPU_NAMES:
    print("\nNo NVIDIA GPU detected. The render cell will refuse to silently fall back to CPU unless ALLOW_CPU_FALLBACK is enabled.")
"""


INSTALL_CELL = r"""
#@title 2. Install Blender 5.2.5 { display-mode: "form" }
import hashlib
import os
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path

BLENDER_VERSION = "5.2.5"
BLENDER_ARCHIVE_NAME = "blender-5.2.5-linux-x64.tar.xz"
BLENDER_URL = f"https://download.blender.org/release/Blender5.2/{BLENDER_ARCHIVE_NAME}"
BLENDER_SHA256_URL = "https://download.blender.org/release/Blender5.2/blender-5.2.5.sha256"
BLENDER_ARCHIVE_MIN_SIZE = 300_000_000
BLENDER_ARCHIVE = Path("/content") / BLENDER_ARCHIVE_NAME
BLENDER_ROOT = Path(f"/content/blender-{BLENDER_VERSION}-linux-x64")
BLENDER_BIN = BLENDER_ROOT / "blender"

def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def official_sha256():
    try:
        with urllib.request.urlopen(BLENDER_SHA256_URL, timeout=30) as response:
            text = response.read().decode("utf-8", "replace")
        for line in text.splitlines():
            fields = line.split()
            if len(fields) == 2 and fields[1] == BLENDER_ARCHIVE_NAME:
                return fields[0].lower()
        print("The official checksum file did not list the Linux archive.")
    except Exception as exc:
        print(f"Could not read the official checksum file: {exc}")
    return None

free_gb = shutil.disk_usage("/content").free / (1024 ** 3)
print(f"Free space in /content: {free_gb:.1f} GB")
if free_gb < 3:
    raise RuntimeError("At least 3 GB of free space is needed to download and extract Blender.")

# Blender needs a few X11/GL libraries even when rendering in the background.
apt = shutil.which("apt-get")
if apt:
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    print("Installing Blender runtime libraries (this is quick)...")
    subprocess.run([apt, "-qq", "update"], check=False, env=env)
    subprocess.run(
        [
            apt, "-qq", "install", "-y",
            "libxi6", "libxxf86vm1", "libxfixes3", "libxrender1",
            "libgl1", "libegl1", "libxkbcommon0", "libsm6", "libice6",
        ],
        check=False,
        env=env,
    )

if BLENDER_BIN.is_file():
    print(f"Blender already extracted at {BLENDER_ROOT}")
else:
    expected_hash = official_sha256()
    needs_download = not BLENDER_ARCHIVE.is_file()
    if not needs_download:
        size = BLENDER_ARCHIVE.stat().st_size
        if size < BLENDER_ARCHIVE_MIN_SIZE:
            print(f"Cached archive is too small ({size:,} bytes); downloading it again.")
            needs_download = True
        elif expected_hash and file_sha256(BLENDER_ARCHIVE) != expected_hash:
            print("Cached archive does not match the official SHA-256; downloading it again.")
            needs_download = True

    if needs_download:
        BLENDER_ARCHIVE.unlink(missing_ok=True)
        print(f"Downloading {BLENDER_URL}")
        curl = shutil.which("curl")
        if curl is None:
            raise RuntimeError("curl is not available in this runtime.")
        subprocess.run(
            [
                curl, "-L", "--fail", "--retry", "3", "--retry-delay", "2",
                "--connect-timeout", "30", "-o", str(BLENDER_ARCHIVE), BLENDER_URL,
            ],
            check=True,
        )

    size = BLENDER_ARCHIVE.stat().st_size
    print(f"Archive size: {size:,} bytes")
    if expected_hash:
        actual_hash = file_sha256(BLENDER_ARCHIVE)
        if actual_hash != expected_hash:
            BLENDER_ARCHIVE.unlink(missing_ok=True)
            raise RuntimeError(
                f"The Blender archive failed SHA-256 verification (got {actual_hash}, "
                f"expected {expected_hash}). Rerun the install cell to download it again."
            )
        print(f"SHA-256 verified: {actual_hash}")
    elif size < BLENDER_ARCHIVE_MIN_SIZE:
        raise RuntimeError(
            f"The Blender archive is too small ({size:,} bytes). "
            "Delete /content/blender-5.2.5-linux-x64.tar.xz and rerun the install cell."
        )
    else:
        print("WARNING: the official checksum was unavailable; corruption will be detected during extraction.")

    print("Extracting Blender...")
    with tarfile.open(BLENDER_ARCHIVE, "r:xz") as archive:
        try:
            archive.extractall("/content", filter="data")
        except TypeError:
            archive.extractall("/content")
    BLENDER_ARCHIVE.unlink(missing_ok=True)

if not BLENDER_BIN.is_file():
    raise RuntimeError(f"Blender was not found at {BLENDER_BIN}")
os.chmod(BLENDER_BIN, 0o755)

proc = subprocess.run([str(BLENDER_BIN), "--version"], capture_output=True, text=True)
print(proc.stdout.strip())
if proc.returncode != 0:
    print(proc.stderr.strip())
    raise RuntimeError("Blender could not start. Check the install log above.")
"""


MOUNT_CELL = r"""
#@title 3. Mount Google Drive { display-mode: "form" }
from google.colab import drive

print("Mounting Google Drive...")
drive.mount("/content/drive", force_remount=False)
print("Drive mounted. Keep the project and output under /content/drive so they survive disconnects.")
"""


SETTINGS_CELL = r"""
#@title 4. Render settings { display-mode: "form" }
#@markdown `PROJECT_PATH` can be a `.zip`, a `.blend`, or a folder on Drive. `OUTPUT_DIR` must be on Drive.
#@markdown Set frame start/end to `0` to use the project's range, resolution/FPS to `0` to keep the project's values, and samples to `0` to keep the project's sample count.
#@markdown Existing `.done` markers are reused even if you change settings. Set `OVERWRITE_EXISTING=True` or use a new `OUTPUT_DIR` to force a fresh render.
PROJECT_PATH = "/content/drive/MyDrive/BlenderRender/project.zip" #@param {type:"string"}
OUTPUT_DIR = "/content/drive/MyDrive/BlenderRender/output" #@param {type:"string"}
FRAME_START = 0 #@param {type:"integer"}
FRAME_END = 0 #@param {type:"integer"}
ENGINE = "cycles" #@param ["cycles", "eevee"]
DEVICE = "gpu" #@param ["gpu", "cpu"]
ALLOW_CPU_FALLBACK = False #@param {type:"boolean"}
SAMPLES = 64 #@param {type:"integer"}
DENOISE = True #@param {type:"boolean"}
OUTPUT_FORMAT = "PNG" #@param ["PNG", "JPEG", "OPEN_EXR"]
RESOLUTION_X = 0 #@param {type:"integer"}
RESOLUTION_Y = 0 #@param {type:"integer"}
RESOLUTION_PERCENTAGE = 0 #@param {type:"integer"}
FPS = 0 #@param {type:"integer"}
MAX_FRAME_RETRIES = 2 #@param {type:"integer"}
OVERWRITE_EXISTING = False #@param {type:"boolean"}
ACKNOWLEDGE_MISSING_ASSETS = False #@param {type:"boolean"}
MAKE_MP4 = True #@param {type:"boolean"}

from pathlib import Path

if not PROJECT_PATH.strip():
    raise ValueError("PROJECT_PATH is empty.")
if not OUTPUT_DIR.strip():
    raise ValueError("OUTPUT_DIR is empty.")
if FRAME_START < 0 or FRAME_END < 0:
    raise ValueError("FRAME_START and FRAME_END must be 0 or positive.")
if FRAME_START > 0 and FRAME_END > 0 and FRAME_END < FRAME_START:
    raise ValueError("FRAME_END must be greater than or equal to FRAME_START.")
if ENGINE not in {"cycles", "eevee"}:
    raise ValueError(f"Unsupported ENGINE: {ENGINE}")
if DEVICE not in {"gpu", "cpu"}:
    raise ValueError(f"Unsupported DEVICE: {DEVICE}")
if SAMPLES < 0:
    raise ValueError("SAMPLES must be 0 or positive.")
if RESOLUTION_X < 0 or RESOLUTION_Y < 0 or RESOLUTION_PERCENTAGE < 0:
    raise ValueError("Resolution values must be 0 or positive.")
if (RESOLUTION_X == 0) != (RESOLUTION_Y == 0):
    raise ValueError("Set both RESOLUTION_X and RESOLUTION_Y, or leave both at 0 to use the project size.")
if FPS < 0:
    raise ValueError("FPS must be 0 or positive.")
if MAX_FRAME_RETRIES < 0:
    raise ValueError("MAX_FRAME_RETRIES must be 0 or positive.")
if OUTPUT_FORMAT not in {"PNG", "JPEG", "OPEN_EXR"}:
    raise ValueError(f"Unsupported OUTPUT_FORMAT: {OUTPUT_FORMAT}")

OUTPUT_DIR_PATH = Path(OUTPUT_DIR).expanduser().resolve()
LOCAL_ROOT = Path("/content/renderfarm")
LOCAL_FRAMES_DIR = LOCAL_ROOT / "frames"
WORKER_PATH = Path("/content/renderfarm_worker.py")
JOB_PATH = LOCAL_ROOT / "job.json"
RENDER_LOG_PATH = LOCAL_ROOT / "render.log"

print("Settings:")
print(f"  Project:      {PROJECT_PATH}")
print(f"  Output:       {OUTPUT_DIR_PATH}")
print(f"  Frames:       {FRAME_START or 'project'} to {FRAME_END or 'project'}")
print(f"  Engine:       {ENGINE}, device: {DEVICE}, CPU fallback: {ALLOW_CPU_FALLBACK}")
print(f"  Samples:      {SAMPLES if SAMPLES > 0 else 'project default'}, denoise: {DENOISE}")
print(f"  Format:       {OUTPUT_FORMAT}")
print(f"  Resolution:   {RESOLUTION_X or 'project'} x {RESOLUTION_Y or 'project'} at {RESOLUTION_PERCENTAGE or 'project'}%")
print(f"  FPS:          {FPS or 'project'}")
print(f"  Retries:      {MAX_FRAME_RETRIES}")
print(f"  Overwrite:    {OVERWRITE_EXISTING}")
print(f"  Missing assets acknowledged: {ACKNOWLEDGE_MISSING_ASSETS}")
print(f"  Make MP4:     {MAKE_MP4}")

if not str(OUTPUT_DIR_PATH).startswith("/content/drive/"):
    print("\nWARNING: OUTPUT_DIR is not under /content/drive. Rendered files will be lost when the Colab runtime ends.")
if not str(Path(PROJECT_PATH).expanduser()).startswith("/content/drive/"):
    print("WARNING: PROJECT_PATH is not under /content/drive. It will disappear when the Colab runtime ends.")
"""


PREPARE_CELL = r"""
#@title 5. Prepare the project { display-mode: "form" }
import shutil
import zipfile
from pathlib import Path, PurePosixPath

PROJECT_SOURCE = Path(PROJECT_PATH).expanduser().resolve()
EXTRACT_ROOT = Path("/content/renderfarm_project")

if not PROJECT_SOURCE.exists():
    raise FileNotFoundError(
        f"Project not found: {PROJECT_SOURCE}\n"
        "Upload your .blend or .zip to Google Drive and set PROJECT_PATH to that file. "
        "The default location is /content/drive/MyDrive/BlenderRender/project.zip."
    )


def safe_extract_zip(source: Path, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as archive:
        members = archive.infolist()
        if len(members) > 200_000:
            raise RuntimeError("The ZIP contains too many entries; refusing to extract it.")
        total_size = 0
        entries = []
        for member in members:
            name = member.filename
            if not name:
                continue
            normalized = name.replace("\\", "/")
            path = PurePosixPath(normalized)
            if not path.parts:
                continue
            if path.is_absolute() or ".." in path.parts:
                raise RuntimeError(f"Unsafe ZIP entry rejected: {name}")
            if path.parts and (path.parts[0].endswith(":") or path.parts[0].startswith("~")):
                raise RuntimeError(f"Unsafe ZIP entry rejected: {name}")
            mode = (member.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise RuntimeError(f"Symlink ZIP entry rejected: {name}")
            if member.flag_bits & 0x1:
                raise RuntimeError(f"Encrypted ZIP entry rejected: {name}")
            total_size += member.file_size
            if total_size > 8 * 1024 ** 3:
                raise RuntimeError("The ZIP expands to more than 8 GB; refusing to extract it.")
            if not member.is_dir() and not normalized.endswith("/"):
                entries.append((member, destination.joinpath(*path.parts)))
        bad = archive.testzip()
        if bad is not None:
            raise RuntimeError(f"Corrupt ZIP entry: {bad}")
        for member, target in entries:
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source_handle, target.open("wb") as target_handle:
                shutil.copyfileobj(source_handle, target_handle)


if PROJECT_SOURCE.is_dir():
    PROJECT_ROOT = PROJECT_SOURCE
    BLEND_PATH = None
elif PROJECT_SOURCE.suffix.lower() == ".zip":
    print(f"Extracting {PROJECT_SOURCE.name}...")
    safe_extract_zip(PROJECT_SOURCE, EXTRACT_ROOT)
    PROJECT_ROOT = EXTRACT_ROOT
    BLEND_PATH = None
elif PROJECT_SOURCE.suffix.lower() == ".blend":
    PROJECT_ROOT = PROJECT_SOURCE.parent
    BLEND_PATH = PROJECT_SOURCE
else:
    raise ValueError("PROJECT_PATH must be a .zip, a .blend, or a folder.")

if BLEND_PATH is None:
    candidates = sorted(
        path
        for path in PROJECT_ROOT.rglob("*")
        if path.is_file()
        and path.suffix.lower() == ".blend"
        and "__MACOSX" not in path.parts
    )
    if not candidates:
        raise FileNotFoundError(
            f"No .blend file was found under {PROJECT_ROOT}. "
            "Put the .blend inside the ZIP/folder, or set PROJECT_PATH directly to the .blend."
        )
    if len(candidates) > 1:
        listing = "\n".join(f"  - {path.relative_to(PROJECT_ROOT)}" for path in candidates[:20])
        raise RuntimeError(
            "More than one .blend file was found. Set PROJECT_PATH to a ZIP/folder "
            "with exactly one .blend, or point PROJECT_PATH directly at the one you want.\n"
            + listing
        )
    BLEND_PATH = candidates[0]

if not BLEND_PATH.is_file() or BLEND_PATH.stat().st_size == 0:
    raise RuntimeError(f"The .blend file is empty or unreadable: {BLEND_PATH}")

print(f"Project root: {PROJECT_ROOT}")
print(f"Blend file:   {BLEND_PATH}")
print(f"Blend size:   {BLEND_PATH.stat().st_size:,} bytes")
print("\nThe render worker will check for missing external assets before rendering.")
"""


RUN_CELL = r"""
#@title 6. Render frames { display-mode: "form" }
import json
import shutil
import subprocess
import time
from pathlib import Path

if not BLENDER_BIN.is_file():
    raise RuntimeError("Blender is not installed. Run the install cell first.")
if not WORKER_PATH.is_file():
    raise RuntimeError("The render worker is missing. Run the previous cell first.")
if not BLEND_PATH.is_file():
    raise RuntimeError("The .blend file is missing. Run the project preparation cell first.")

OUTPUT_DIR_PATH.mkdir(parents=True, exist_ok=True)
(OUTPUT_DIR_PATH / "frames").mkdir(parents=True, exist_ok=True)
(OUTPUT_DIR_PATH / "_renderfarm").mkdir(parents=True, exist_ok=True)
LOCAL_ROOT.mkdir(parents=True, exist_ok=True)

job = {
    "blend_path": str(BLEND_PATH),
    "local_output_dir": str(LOCAL_FRAMES_DIR),
    "drive_frames_dir": str(OUTPUT_DIR_PATH / "frames"),
    "drive_state_dir": str(OUTPUT_DIR_PATH / "_renderfarm"),
    "frame_start": int(FRAME_START),
    "frame_end": int(FRAME_END),
    "fps": int(FPS),
    "resolution_x": int(RESOLUTION_X),
    "resolution_y": int(RESOLUTION_Y),
    "resolution_percentage": int(RESOLUTION_PERCENTAGE),
    "engine": ENGINE,
    "device": DEVICE,
    "allow_cpu_fallback": bool(ALLOW_CPU_FALLBACK),
    "samples": int(SAMPLES),
    "denoise": bool(DENOISE),
    "output_format": OUTPUT_FORMAT,
    "acknowledge_missing_assets": bool(ACKNOWLEDGE_MISSING_ASSETS),
    "max_frame_retries": int(MAX_FRAME_RETRIES),
    "overwrite_existing": bool(OVERWRITE_EXISTING),
}

JOB_PATH.write_text(json.dumps(job, indent=2), encoding="utf-8")
print("Job configuration:")
print(json.dumps(job, indent=2))
print()

cmd = [
    str(BLENDER_BIN),
    "--background",
    "--factory-startup",
    "-Y",
    "-noaudio",
    "--python-exit-code", "1",
    "--python", str(WORKER_PATH),
    "--",
    "--config", str(JOB_PATH),
]
print("Command:")
print(" ".join(cmd))
print()

RENDER_EXIT_CODE = None
started = time.time()
RENDER_LOG_PATH.write_text("", encoding="utf-8")
with RENDER_LOG_PATH.open("a", encoding="utf-8") as log_file:
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert process.stdout is not None
    for line in process.stdout:
        print(line, end="", flush=True)
        log_file.write(line)
        log_file.flush()
    RENDER_EXIT_CODE = process.wait()

elapsed = time.time() - started
meanings = {
    0: "success",
    2: "missing external assets",
    3: "missing or failed frames",
    4: "Google Drive upload failure",
    5: "configuration or project error",
}
print(f"\nBlender exited with code {RENDER_EXIT_CODE} after {elapsed:.1f} seconds.")
print(f"Meaning: {meanings.get(RENDER_EXIT_CODE, 'unknown exit code')}")

try:
    drive_log = OUTPUT_DIR_PATH / "_renderfarm" / "render.log"
    shutil.copy2(RENDER_LOG_PATH, drive_log)
    print(f"Render log copied to {drive_log}")
except Exception as exc:
    print(f"WARNING: could not copy the render log to Drive: {exc}")

try:
    local_status = LOCAL_ROOT / "status.json"
    drive_status = OUTPUT_DIR_PATH / "_renderfarm" / "status.json"
    if local_status.is_file() and (
        not drive_status.is_file()
        or local_status.stat().st_mtime > drive_status.stat().st_mtime
    ):
        shutil.copy2(local_status, drive_status)
        print(f"Status copied to {drive_status}")
except Exception as exc:
    print(f"WARNING: could not sync status.json to Drive: {exc}")
"""


MP4_CELL = r"""
#@title 7. Assemble an MP4 { display-mode: "form" }
import json
import shutil
import subprocess
from pathlib import Path

RENDER_EXIT_CODE = globals().get("RENDER_EXIT_CODE", None)
MP4_PATH = None

if RENDER_EXIT_CODE != 0:
    print("Skipping MP4 assembly because the render did not finish successfully.")
    print("Fix the issue reported by the render cell, then rerun from the render cell.")
elif not MAKE_MP4:
    print("MAKE_MP4 is disabled.")
elif OUTPUT_FORMAT == "OPEN_EXR":
    print("OPEN_EXR frames are not assembled into an MP4 by this notebook.")
    print("Use the EXR sequence in your compositor or convert it separately.")
else:
    status = None
    for candidate in (
        OUTPUT_DIR_PATH / "_renderfarm" / "status.json",
        LOCAL_ROOT / "status.json",
    ):
        if candidate.is_file():
            try:
                status = json.loads(candidate.read_text(encoding="utf-8"))
                print(f"Loaded status from {candidate}")
                break
            except Exception as exc:
                print(f"Could not read {candidate}: {exc}")
    if status is None:
        status = {}

    extension = {"PNG": ".png", "JPEG": ".jpg"}[OUTPUT_FORMAT]
    start = status.get("frame_start")
    end = status.get("frame_end")
    if start is None:
        start = FRAME_START if FRAME_START > 0 else None
    if end is None:
        end = FRAME_END if FRAME_END > 0 else None

    if start is None or end is None:
        files = sorted(LOCAL_FRAMES_DIR.glob(f"frame_*{extension}"))
        numbers = []
        for path in files:
            try:
                numbers.append(int(path.stem.rsplit("_", 1)[-1]))
            except ValueError:
                pass
        if numbers:
            start = min(numbers) if start is None else start
            end = max(numbers) if end is None else end

    if start is None or end is None or int(end) < int(start):
        raise RuntimeError(
            "Could not determine the rendered frame range. "
            "Set FRAME_START and FRAME_END explicitly and rerun the render cell."
        )

    start = int(start)
    end = int(end)
    width = max(4, len(str(end)))
    fps = int(FPS) if FPS > 0 else int((status.get("render") or {}).get("fps") or 24)
    print(f"Assembling frames {start}-{end} at {fps} FPS (width {width}).")

    def frame_file(directory: Path, frame: int) -> Path:
        return directory / f"frame_{frame:0{width}d}{extension}"

    def is_valid_frame(path: Path) -> bool:
        try:
            if not path.is_file() or path.stat().st_size < 16:
                return False
            with path.open("rb") as handle:
                head = handle.read(16)
        except OSError:
            return False
        if OUTPUT_FORMAT == "PNG":
            return head.startswith(b"\x89PNG\r\n\x1a\n")
        return head.startswith(b"\xff\xd8\xff")

    drive_frames = OUTPUT_DIR_PATH / "frames"
    missing = []
    for frame in range(start, end + 1):
        local = frame_file(LOCAL_FRAMES_DIR, frame)
        if is_valid_frame(local):
            continue
        remote = frame_file(drive_frames, frame)
        if is_valid_frame(remote):
            local.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(remote, local)
            if not is_valid_frame(local):
                missing.append(frame)
        else:
            missing.append(frame)

    if missing:
        print(f"Cannot assemble the MP4: {len(missing)} frame(s) are missing or invalid.")
        print("Missing frames:", ", ".join(str(frame) for frame in missing[:100]))
        print("Rerun the render cell to fill the gaps, then rerun this cell.")
    else:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            print("FFmpeg was not found; trying to install it...")
            subprocess.run(["apt-get", "-qq", "install", "-y", "ffmpeg"], check=False)
            ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("FFmpeg is not available in this runtime.")

        pattern = str(LOCAL_FRAMES_DIR / f"frame_%0{width}d{extension}")
        mp4_name = f"{BLEND_PATH.stem}_{start:04d}-{end:04d}.mp4"
        local_mp4 = LOCAL_ROOT / mp4_name
        drive_mp4 = OUTPUT_DIR_PATH / mp4_name
        cmd = [
            ffmpeg, "-hide_banner", "-y",
            "-framerate", str(fps),
            "-start_number", str(start),
            "-i", pattern,
            "-frames:v", str(end - start + 1),
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(local_mp4),
        ]
        print("Running FFmpeg...")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            print(proc.stderr[-4000:])
            raise RuntimeError(f"FFmpeg failed with exit code {proc.returncode}.")

        print(f"MP4 created locally: {local_mp4} ({local_mp4.stat().st_size:,} bytes)")
        try:
            shutil.copy2(local_mp4, drive_mp4)
            if drive_mp4.stat().st_size != local_mp4.stat().st_size:
                raise OSError("size mismatch after copying the MP4 to Drive")
            MP4_PATH = drive_mp4
            print(f"MP4 copied to Drive: {drive_mp4} ({drive_mp4.stat().st_size:,} bytes)")
        except Exception as exc:
            MP4_PATH = local_mp4
            print(f"WARNING: the MP4 exists locally at {local_mp4}, but copying it to Drive failed: {exc}")
"""


SUMMARY_CELL = r"""
#@title 8. Summary { display-mode: "form" }
import json
from pathlib import Path

RENDER_EXIT_CODE = globals().get("RENDER_EXIT_CODE", None)
MP4_PATH = globals().get("MP4_PATH", None)

status = None
for candidate in (
    OUTPUT_DIR_PATH / "_renderfarm" / "status.json",
    LOCAL_ROOT / "status.json",
):
    if candidate.is_file():
        try:
            status = json.loads(candidate.read_text(encoding="utf-8"))
            break
        except Exception:
            pass

print("=" * 72)
print("RENDER SUMMARY")
print("=" * 72)

if status:
    print(f"Status:   {status.get('status')}")
    print(f"Frames:   {status.get('completed_frames')} / {status.get('total_frames')} completed, {status.get('failed_frames')} failed")
    print(f"Progress: {status.get('progress')}%")
    gpu = status.get("gpu") or {}
    print(
        "GPU:      requested={} actual={} backend={} name={}".format(
            gpu.get("requested"),
            gpu.get("device"),
            gpu.get("backend"),
            gpu.get("gpu_name"),
        )
    )
    render = status.get("render") or {}
    print(
        "Render:   engine={} samples={} resolution={} format={}".format(
            render.get("engine_id"),
            render.get("samples"),
            render.get("resolution"),
            render.get("output_format"),
        )
    )
    print(f"Blender:  {status.get('blender_version')}")
    if status.get("error"):
        print(f"Error:    {status.get('error')}")
    missing_assets = status.get("missing_assets") or []
    if missing_assets:
        print(f"\nMissing external assets ({len(missing_assets)}):")
        for entry in missing_assets[:20]:
            print(f"  - {entry.get('type')}:{entry.get('name')} -> {entry.get('resolved_path')}")
    missing_frames = status.get("missing_frames") or []
    if missing_frames:
        print(f"\nMissing/failed frames ({len(missing_frames)}):")
        print("  " + ", ".join(str(frame) for frame in missing_frames[:100]))
else:
    print("No status.json was found. The render cell may not have run.")

frames_dir = OUTPUT_DIR_PATH / "frames"
if frames_dir.is_dir():
    frame_files = [path for path in frames_dir.glob("frame_*") if path.is_file()]
    total_bytes = sum(path.stat().st_size for path in frame_files)
    print(f"\nDrive frames: {len(frame_files)} files, {total_bytes / (1024 ** 2):.1f} MB")

if MP4_PATH and Path(MP4_PATH).is_file():
    print(f"MP4:          {MP4_PATH} ({Path(MP4_PATH).stat().st_size:,} bytes)")
else:
    print("MP4:          not created")
    if MAKE_MP4 and OUTPUT_FORMAT != "OPEN_EXR" and RENDER_EXIT_CODE == 0:
        print("The render succeeded, but MP4 assembly did not produce a file. Check the MP4 cell output above.")

print(f"\nOutput folder: {OUTPUT_DIR_PATH}")
print(f"Status file:   {OUTPUT_DIR_PATH / '_renderfarm' / 'status.json'}")
print(f"Render log:    {OUTPUT_DIR_PATH / '_renderfarm' / 'render.log'}")

meanings = {
    0: "success",
    2: "missing external assets",
    3: "missing or failed frames",
    4: "Google Drive upload failure",
    5: "configuration or project error",
}
print(f"\nBlender exit code: {RENDER_EXIT_CODE} ({meanings.get(RENDER_EXIT_CODE, 'not run or unknown')})")

if RENDER_EXIT_CODE == 0:
    if status and status.get("status") == "completed":
        print("Rendering finished successfully.")
    else:
        print("Blender exited with code 0, but status.json is missing or not marked completed. Check render.log.")
elif RENDER_EXIT_CODE == 2:
    print("Rendering was blocked by missing external assets.")
    print("Put the assets next to the .blend (with the same relative folders), or set ACKNOWLEDGE_MISSING_ASSETS=True and rerun.")
elif RENDER_EXIT_CODE == 3:
    print("Some frames are missing or failed. Check render.log, then rerun the render cell to retry only the gaps.")
elif RENDER_EXIT_CODE == 4:
    print("A frame could not be copied to Drive. The local frame was kept; rerun the render cell after Drive reconnects.")
elif RENDER_EXIT_CODE == 5:
    print("The render stopped because of a configuration or project error. Check render.log above.")
else:
    print("The render cell did not report a successful run. Check render.log above.")

print("\nTo resume after a disconnect: reopen this notebook, keep the same PROJECT_PATH and OUTPUT_DIR, and Run all again.")
print("Frames with a valid file and a .done marker on Drive are skipped automatically.")
"""


TROUBLESHOOTING = r"""
## Troubleshooting

| Symptom | What to do |
| --- | --- |
| `Project not found` | Upload the `.blend` or `.zip` to Drive and update `PROJECT_PATH`. The default is `MyDrive/BlenderRender/project.zip`. |
| `Missing external assets` | Put textures/fonts/libraries in the same relative folders as the `.blend` inside the ZIP, or set `ACKNOWLEDGE_MISSING_ASSETS=True` if you really want to render without them. |
| `No usable GPU` | Use **Runtime -> Change runtime type -> GPU**. If you intentionally want CPU, set `DEVICE="cpu"` and `ALLOW_CPU_FALLBACK=True`. |
| Eevee fails but Cycles works | Eevee needs a headless GPU/EGL context. Use Cycles for reliability on Colab. |
| `Frame ... failed` | Read `_renderfarm/render.log`. Lower resolution/samples, raise `MAX_FRAME_RETRIES`, then rerun. Completed frames are kept. |
| Session disconnected | Reopen the notebook, keep the same paths, and **Run all**. The `.done` markers skip completed frames. |
| Drive is full | Free space in Google Drive or change `OUTPUT_DIR` to another Drive folder. |
| MP4 is missing | The render must finish successfully first. `OPEN_EXR` sequences are not converted to MP4. |
| Blender download fails | Rerun the install cell. The official URL is `https://download.blender.org/release/Blender5.2/blender-5.2.5-linux-x64.tar.xz`, and the cell verifies it against Blender's published SHA-256. |

### Notes on free Colab

- GPU type and availability are assigned by Colab and can change between sessions.
- Free sessions have time limits and may disconnect when idle. Rendering resumes from the last completed frame, not from the beginning.
- Do not close the browser tab while a long render is running unless you accept that the runtime may be reclaimed.
"""


def main() -> None:
    worker = WORKER_PATH.read_text(encoding="utf-8")
    if "%%" in worker:
        raise RuntimeError("The worker contains a line starting with '%%', which would break the %%writefile cell.")

    worker_cell = "%%writefile /content/renderfarm_worker.py\n" + worker

    notebook = nbf.v4.new_notebook()
    notebook["metadata"] = {
        "accelerator": "GPU",
        "colab": {
            "provenance": [],
            "toc_visible": True,
        },
        "kernelspec": {
            "display_name": "Python 3",
            "name": "python3",
        },
        "language_info": {
            "name": "python",
        },
    }
    notebook["cells"] = [
        nbf.v4.new_markdown_cell(INTRO.strip()),
        nbf.v4.new_code_cell(GPU_CELL.strip()),
        nbf.v4.new_code_cell(INSTALL_CELL.strip()),
        nbf.v4.new_code_cell(MOUNT_CELL.strip()),
        nbf.v4.new_code_cell(SETTINGS_CELL.strip()),
        nbf.v4.new_code_cell(PREPARE_CELL.strip()),
        nbf.v4.new_code_cell(worker_cell),
        nbf.v4.new_code_cell(RUN_CELL.strip()),
        nbf.v4.new_code_cell(MP4_CELL.strip()),
        nbf.v4.new_code_cell(SUMMARY_CELL.strip()),
        nbf.v4.new_markdown_cell(TROUBLESHOOTING.strip()),
    ]

    nbf.validate(notebook)

    for index, cell in enumerate(notebook["cells"]):
        if cell["cell_type"] != "code":
            continue
        source = cell["source"]
        if source.startswith("%%writefile"):
            body = source.split("\n", 1)[1]
            compile(body, f"<cell {index} worker>", "exec")
        else:
            compile(source, f"<cell {index}>", "exec")

    OUTPUT_PATH.write_text(nbf.writes(notebook), encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH}")
    print(f"Cells: {len(notebook['cells'])}")
    print(f"Worker bytes: {len(worker):,}")


if __name__ == "__main__":
    main()
