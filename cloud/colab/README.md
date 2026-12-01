# Standalone Blender render on Google Colab

`Blender_Render_Colab.ipynb` is a self-contained notebook that renders a
Blender project on the GPU Colab assigns to your session. It saves every
completed frame to Google Drive, resumes after a disconnect, and optionally
assembles an MP4.

It does **not** need the Renderfarm dashboard, the backend, Google Cloud OAuth,
or a render running on your PC.

## Quick start

1. Put your project on Google Drive. The simplest layout is:

   ```
   MyDrive/BlenderRender/project.zip
   ```

   The ZIP should contain the `.blend` and its assets with the same relative
   folders, for example:

   ```
   project.zip
     scene.blend
     textures/...
     fonts/...
     libraries/...
   ```

   You can also point the notebook at a `.blend` or a folder instead of a ZIP.

   For a quick end-to-end test, upload `samples/sample_scene_colab.zip` from
   this repository and use it as `PROJECT_PATH`. It is a tiny three-frame scene
   with no external assets.

2. Upload `Blender_Render_Colab.ipynb` to Drive and open it with Colab, or use
   **File -> Upload notebook** in Colab.

3. In Colab, select **Runtime -> Change runtime type -> Hardware accelerator ->
   GPU**, then save.

4. Edit **cell 4** if your paths or render settings differ from the defaults:

   ```python
   PROJECT_PATH = "/content/drive/MyDrive/BlenderRender/project.zip"
   OUTPUT_DIR  = "/content/drive/MyDrive/BlenderRender/output"
   ```

5. Select **Runtime -> Run all**. Authorize Google Drive when Colab prompts.

The first run downloads the official Blender 5.2.5 Linux build (about 384 MB)
and installs a few runtime libraries. Later Colab sessions start fresh, so the
download happens again.

## What the notebook does

| Cell | Purpose |
| --- | --- |
| 1 | Prints the real GPU reported by `nvidia-smi`. Warns if no NVIDIA GPU is present. |
| 2 | Downloads and extracts Blender 5.2.5, then prints its version. |
| 3 | Mounts Google Drive. |
| 4 | Colab form for paths, frame range, engine, device, samples, format, FPS, retries, and missing-asset acknowledgement. |
| 5 | Validates a ZIP, rejects unsafe entries, extracts it, and finds exactly one `.blend`. |
| 6 | Writes the standalone worker script. |
| 7 | Runs Blender and streams the render log. |
| 8 | Verifies every frame is present and assembles PNG/JPEG frames into an H.264 MP4. |
| 9 | Prints a summary and explains the exit code. |

## Output layout

```
<OUTPUT_DIR>/
  frames/
    frame_0001.png
    frame_0002.png
  _renderfarm/
    status.json
    render_info.json
    render.log
    completed/
      frame_0001.png.done
      frame_0002.png.done
  scene_0001-0250.mp4
```

- `frames/` is written to Drive as each frame finishes.
- `_renderfarm/completed/` contains one marker per verified frame.
- `status.json` is updated during rendering and contains progress, GPU details,
  missing assets, and failed frames.
- `render_info.json` contains the final GPU, engine, and render settings.
- The MP4 is written only after all frames are verified.

## Settings

| Setting | Meaning |
| --- | --- |
| `PROJECT_PATH` | `.zip`, `.blend`, or folder. Default: `MyDrive/BlenderRender/project.zip`. |
| `OUTPUT_DIR` | Drive folder for frames, state, logs, and MP4. |
| `FRAME_START`, `FRAME_END` | Frame range. `0` means use the project's own range. |
| `ENGINE` | `cycles` or `eevee`. Cycles is recommended on Colab. |
| `DEVICE` | `gpu` or `cpu`. `gpu` is the default. |
| `ALLOW_CPU_FALLBACK` | If `False`, a GPU request fails instead of silently rendering on CPU. |
| `SAMPLES` | Render samples. `0` keeps the project's sample count. |
| `DENOISE` | Cycles denoising on/off. |
| `OUTPUT_FORMAT` | `PNG`, `JPEG`, or `OPEN_EXR`. |
| `RESOLUTION_X`, `RESOLUTION_Y`, `RESOLUTION_PERCENTAGE` | Overrides. `0` keeps the project value. |
| `FPS` | Override. `0` keeps the project FPS. |
| `MAX_FRAME_RETRIES` | Retries per frame after a render error. |
| `OVERWRITE_EXISTING` | Re-render frames even when a `.done` marker exists. |
| `ACKNOWLEDGE_MISSING_ASSETS` | Allow rendering when external assets are missing. Keep `False` unless you really want that. |
| `MAKE_MP4` | Assemble PNG/JPEG frames into an MP4 after a successful render. |

## Resume after a disconnect

Colab sessions are temporary. If the session disconnects:

1. Reopen the notebook.
2. Select the GPU runtime again.
3. Keep the same `PROJECT_PATH` and `OUTPUT_DIR`.
4. **Run all** again.

The worker checks Drive for a valid frame file plus a `.done` marker. Frames
that pass are skipped. Only missing or failed frames are rendered again.

Markers are keyed by frame filename, not by render settings. If you change
resolution, samples, engine, or another setting and want existing frames
re-rendered, set `OVERWRITE_EXISTING=True` or use a new `OUTPUT_DIR`.

If a frame was rendered locally but the Drive copy failed, the local frame is
kept and the worker exits with code `4`. Rerun the render cell after Drive
reconnects; the local frame is uploaded and the render continues.

## Missing external assets

The worker checks images, libraries, fonts, sounds, movie clips, volumes, and
caches before rendering. If a referenced file is missing, it refuses to render
and lists the missing paths. This prevents a scene from silently rendering with
pink textures or missing geometry.

Fix the project in one of these ways:

- Put the assets in the same relative folders as the `.blend` inside the ZIP.
- In Blender, use **File -> External Data -> Pack Resources** before saving.
- Make paths relative (`//textures/...`) instead of absolute Windows paths.

Absolute paths such as `C:\Users\...` will not exist in Colab. The missing-asset
check will catch them. Only set `ACKNOWLEDGE_MISSING_ASSETS=True` if you accept
the result.

## Project compatibility

- The notebook installs Blender 5.2.5. A project saved with a newer Blender
  version may not open correctly.
- Blender runs with `--factory-startup`, so third-party addons from your local
  Blender installation are not enabled. Bake or apply anything that depends on
  an addon before uploading, or use built-in Geometry Nodes/modifiers.
- Frame numbers must be `0` or positive.
- PNG output is written as 8-bit RGB; use `OPEN_EXR` when you need 16-bit RGBA.

## GPU and engine notes

- The notebook prints the actual GPU name and memory reported by `nvidia-smi`.
  It does not assume or fabricate a GPU model.
- Free Colab usually assigns a T4, but the GPU type is not guaranteed.
- Cycles works with OptiX or CUDA on Colab GPUs. The worker tries OptiX first,
  then CUDA, and reports which backend it used.
- Eevee requires a working headless GPU/EGL context. It may fail even when
  Cycles GPU rendering works. Use Cycles if you need reliability.
- `ALLOW_CPU_FALLBACK=False` is intentional: a GPU request should not silently
  become a CPU render. Set it to `True` only if a slow CPU fallback is acceptable.

## MP4 assembly

After a successful PNG or JPEG render, the notebook:

1. Copies any frames that exist only on Drive back to the Colab VM.
2. Verifies every frame in the range.
3. Runs FFmpeg with `libx264`, `yuv420p`, and `+faststart`.
4. Copies the MP4 to `OUTPUT_DIR`.

`OPEN_EXR` frames are rendered but not assembled into an MP4. Use a compositor
or a separate conversion step for EXR.

## Security

- Blender is launched with `--factory-startup -Y`, which disables automatic
  execution of scripts embedded in the `.blend`.
- ZIP extraction rejects absolute paths, `..` traversal, symlinks, encrypted
  entries, more than 200,000 entries, and archives that expand beyond 8 GB.
- Only render projects you trust. A `.blend` is still a complex file format.

## Free Colab limits

- GPU availability and GPU model can change between sessions.
- Free sessions have time limits and may disconnect when idle.
- Rendering resumes from the last verified frame, but Colab does not guarantee
  that a session will stay alive for a long render.
- Drive storage counts against your Google account quota.

## Rebuilding the notebook

The notebook embeds `standalone_worker.py`. After editing the worker, rebuild
and validate the notebook from the repository root:

```powershell
.\.venv\Scripts\python.exe scripts\build_colab_notebook.py
```

The builder checks the notebook with `nbformat` and compiles every Python cell
(including the embedded worker) before writing
`cloud/colab/Blender_Render_Colab.ipynb`.

## Relationship to the dashboard

The dashboard and backend in this repository are optional legacy tooling. They
are not used by this notebook. If you no longer want local rendering enabled,
set this in `.env`:

```env
ENABLE_LOCAL_RENDERING=false
```

The notebook path needs no backend, no OAuth client, and no local render.
