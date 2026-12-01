# Renderfarm

Render Blender projects on the free GPU that Google Colab assigns — without
running Blender on your own PC.

This repository ships a **self-contained Colab notebook** that renders a
`.blend` project, writes every finished frame to Google Drive, resumes after a
disconnect, and assembles an MP4. A small FastAPI + React dashboard is included
as optional legacy tooling.

```mermaid
flowchart LR
    A[Project ZIP on Drive] --> B[Colab notebook]
    B --> C[Blender 5.2.5 on the assigned GPU]
    C --> D[Frames + .done markers on Drive]
    D --> E[FFmpeg MP4 on Drive]
```

## Why

- **Zero cost.** Free Google Colab GPU, Google Drive storage, and open-source
  software. No paid render farm, backend server, or cloud VM.
- **Runs on a real GPU.** The notebook prints the GPU that `nvidia-smi`
  reports. It never pretends a GPU exists.
- **Survives disconnects.** Frames are copied to Drive as they finish, and are
  skipped on the next run when a valid frame plus a `.done` marker exists.
- **Fails loudly on missing assets.** Missing textures, fonts, libraries, and
  caches block the render instead of producing pink or incomplete frames.
- **No Kaggle dispatch.** Kaggle's Acceptable Use Policy prohibits this kind of
  workload, so it is intentionally unsupported.

## Quick start (recommended)

1. Download or clone this repository.
2. In Google Drive, create `MyDrive/BlenderRender/`.
3. Upload `samples/sample_scene_colab.zip` and rename it to `project.zip`.
   The final path should be `MyDrive/BlenderRender/project.zip`.
4. Upload `cloud/colab/Blender_Render_Colab.ipynb` to Colab
   (**File → Upload notebook**).
5. In Colab, select **Runtime → Change runtime type → Hardware accelerator →
   GPU**, then **Save**.
6. Select **Runtime → Run all** and authorize Google Drive when prompted.

The first run downloads the official Blender 5.2.5 Linux build (about 384 MB)
and installs a few runtime libraries. When it finishes, check
`MyDrive/BlenderRender/output/` for:

```
frames/frame_0001.png ... frame_0003.png
_renderfarm/render.log
sample_scene_0001-0003.mp4
```

For full instructions, settings, and troubleshooting, see
[`cloud/colab/README.md`](cloud/colab/README.md).

## Rendering your own project

Put the `.blend` and all of its assets in a ZIP, preserving the relative
folder structure:

```
project.zip
  scene.blend
  textures/...
  fonts/...
  libraries/...
```

Then update the settings cell in the notebook:

```python
PROJECT_PATH = "/content/drive/MyDrive/BlenderRender/project.zip"
OUTPUT_DIR  = "/content/drive/MyDrive/BlenderRender/output"
```

Keep paths relative (`//textures/...`), or use **File → External Data → Pack
Resources** in Blender. Absolute Windows paths such as `C:\Users\...` do not
exist in Colab and the missing-asset check will reject them.

The notebook installs Blender **5.2.5**. A project saved with a newer Blender
version may not open correctly.

### Main settings

| Setting | Purpose |
| --- | --- |
| `PROJECT_PATH` | `.zip`, `.blend`, or folder on Drive. |
| `OUTPUT_DIR` | Drive destination for frames, state, logs, and MP4. |
| `FRAME_START`, `FRAME_END` | Frame range; `0` uses the project's range. |
| `ENGINE` | `cycles` (recommended) or `eevee`. |
| `DEVICE` | `gpu` or `cpu`. |
| `ALLOW_CPU_FALLBACK` | Keep `False` so a GPU job cannot silently become a CPU render. |
| `SAMPLES`, `DENOISE` | Render quality overrides; `0` keeps the project value. |
| `OUTPUT_FORMAT` | `PNG`, `JPEG`, or `OPEN_EXR`. |
| `MAX_FRAME_RETRIES` | Retries per frame after an error. |
| `OVERWRITE_EXISTING` | Re-render frames even when a `.done` marker exists. |
| `ACKNOWLEDGE_MISSING_ASSETS` | Allow a render with missing files; leave `False` normally. |
| `MAKE_MP4` | Assemble PNG/JPEG frames after a successful render. |

Changing resolution, samples, or engine does **not** invalidate existing
markers. Use `OVERWRITE_EXISTING=True` or a new `OUTPUT_DIR` for a fresh render.

## Resume after a disconnect

1. Reopen the notebook.
2. Select a GPU runtime again.
3. Keep the same `PROJECT_PATH` and `OUTPUT_DIR`.
4. Run all again.

Frames with a valid Drive file and `.done` marker are skipped. Only missing or
failed frames are rendered.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Render completed. |
| `2` | Blocked by missing external assets. |
| `3` | One or more frames failed or are missing. |
| `4` | Drive upload failed; the local frame was kept. |
| `5` | Configuration or project error. |

## Optional dashboard (legacy)

The dashboard is not needed for the Colab workflow. It is useful if you want a
local UI for projects, jobs, logs, and frame previews.

Requirements: Python 3.11+ and Node.js 20+ (for building the frontend).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```

The backend serves the built frontend at <http://127.0.0.1:8000>. Build it
once before starting the backend:

```powershell
cd frontend
npm install
npm run build
```

Local rendering is disabled by default (`ENABLE_LOCAL_RENDERING=false` in
`.env`). Colab jobs are still launched manually with the notebook; the
dashboard does not start Colab sessions for you. Google Drive integration
requires your own Google Cloud OAuth client, configured in `.env`.

## Repository layout

```
backend/app/                  FastAPI API, job orchestration, local fallback
backend/app/worker_scripts/   Blender Python worker scripts
cloud/colab/                  Self-contained Colab notebook and worker
frontend/                     React + Vite dashboard
samples/                      Tiny test scene and Colab ZIP
scripts/                      Notebook builder and sample generator
run.py                        Start the backend
```

The notebook is generated from `cloud/colab/standalone_worker.py`. After
editing the worker, rebuild and validate it with:

```powershell
.\.venv\Scripts\python.exe scripts\build_colab_notebook.py
```

## Limitations

- Free Colab sessions are temporary. The notebook resumes, but a session can
  end before a long render completes.
- The free GPU model is not guaranteed. The notebook prints what it actually
  receives.
- Eevee needs a working headless GPU/EGL context and can fail even when Cycles
  works. Cycles is the reliable choice.
- The notebook installs Blender 5.2.5 with `--factory-startup`, so third-party
  addons from your local installation are not enabled.
- Drive storage counts against your Google account quota.
- This is a personal tool, not a hardened multi-user service. Run it locally
  and only open the dashboard on trusted networks.

## Security

- Blender runs with `--factory-startup -Y`, which disables automatic execution
  of scripts embedded in the `.blend`.
- ZIP extraction rejects absolute paths, `..` traversal, symlinks, encrypted
  entries, oversized archives, and excessive entry counts.
- Only render projects you trust. A `.blend` file is still a complex format.

## License

[MIT](LICENSE)
