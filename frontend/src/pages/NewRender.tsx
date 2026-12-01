import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { clsx } from "clsx";
import {
  AlertTriangle,
  ArrowRight,
  Ban,
  CheckCircle2,
  Cloud,
  Cpu,
  ExternalLink,
  Film,
  Gauge,
  HardDrive,
  Info,
  Layers,
  MonitorPlay,
  Settings,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useToast } from "../components/Toast";
import { formatBytes, providerMeta } from "../lib/format";
import { PageHeader, Spinner, Toggle } from "../components/ui";
import type {
  Project,
  Provider,
  ProviderId,
  RenderConfigInput,
} from "../lib/types";

const DEFAULTS: RenderConfigInput = {
  engine: "cycles",
  device: "auto",
  allow_cpu_fallback: true,
  blender_version: "4.2.0",
  resolution_x: 1920,
  resolution_y: 1080,
  resolution_percentage: 100,
  frame_mode: "animation",
  frame_start: 1,
  frame_end: 1,
  fps: 24,
  samples: 64,
  denoise: true,
  output_format: "PNG",
  assemble_video: true,
  upload_to_drive: true,
  acknowledge_missing_assets: false,
  max_frame_retries: 2,
};

function numeric(value: unknown, fallback: number): number {
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function projectDefaults(project: Project, base: RenderConfigInput): RenderConfigInput {
  const inspection = project.inspection ?? {};
  const frameStart = Math.max(0, Math.round(numeric(inspection.frame_start, 1)));
  const frameEnd = Math.max(frameStart, Math.round(numeric(inspection.frame_end, frameStart)));
  const engineRaw = String(inspection.engine ?? "").toUpperCase();
  const engine = engineRaw.includes("EEVEE") ? "eevee" : "cycles";
  return {
    ...base,
    engine,
    frame_mode: frameEnd > frameStart ? "animation" : "single",
    frame_start: frameStart,
    frame_end: frameEnd,
    fps: Math.max(1, Math.round(numeric(inspection.fps, 24))),
    resolution_x: Math.max(16, Math.round(numeric(inspection.resolution_x, 1920))),
    resolution_y: Math.max(16, Math.round(numeric(inspection.resolution_y, 1080))),
    resolution_percentage: Math.min(100, Math.max(1, Math.round(numeric(inspection.resolution_percentage, 100)))),
    assemble_video: true,
    upload_to_drive: base.upload_to_drive,
    acknowledge_missing_assets: false,
  };
}

function ProviderCard({
  provider,
  selected,
  onSelect,
  driveConnected,
}: {
  provider: Provider;
  selected: boolean;
  onSelect: () => void;
  driveConnected: boolean;
}) {
  const blocked = provider.status === "blocked";
  const unavailable = !provider.dispatchable && !blocked;
  return (
    <button
      type="button"
      onClick={onSelect}
      disabled={blocked || unavailable}
      className={clsx(
        "relative w-full rounded-2xl border p-4 text-left transition",
        selected && !blocked && !unavailable
          ? "border-ember-500/50 bg-ember-500/[0.07] shadow-glow"
          : "border-white/[0.07] bg-white/[0.015] hover:border-white/[0.14] hover:bg-white/[0.03]",
        (blocked || unavailable) && "cursor-not-allowed opacity-65 hover:border-white/[0.07] hover:bg-white/[0.015]",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span
            className={clsx(
              "grid h-9 w-9 place-items-center rounded-xl border",
              provider.id === "colab"
                ? "border-amber-500/20 bg-amber-500/10 text-amber-300"
                : provider.id === "local"
                  ? "border-sky-500/20 bg-sky-500/10 text-sky-300"
                  : "border-rose-500/20 bg-rose-500/10 text-rose-300",
            )}
          >
            {provider.id === "colab" ? <Cloud className="h-4 w-4" /> : provider.id === "local" ? <HardDrive className="h-4 w-4" /> : <Ban className="h-4 w-4" />}
          </span>
          <div>
            <p className="text-sm font-semibold text-slate-200">{provider.name}</p>
            <p className="text-[10px] uppercase tracking-[0.14em] text-slate-500">
              {provider.id === "colab" ? "Free cloud GPU" : provider.id === "local" ? "This computer" : "Policy blocked"}
            </p>
          </div>
        </div>
        {selected && !blocked && !unavailable && <CheckCircle2 className="h-4 w-4 text-ember-400" />}
      </div>
      <p className="mt-3 text-[11px] leading-relaxed text-slate-500">
        {provider.id === "colab"
          ? driveConnected
            ? "A per-job notebook is uploaded to Drive. You launch it manually and choose a GPU runtime."
            : "Connect Google Drive in Settings before creating a Colab job."
          : provider.id === "local"
            ? provider.dispatchable
              ? "Runs Blender on this computer. Opt-in fallback for testing and small jobs."
              : "Disabled. Set ENABLE_LOCAL_RENDERING=true and restart the backend to enable it."
            : "Kaggle's AUP restricts resources to ML/data science; Renderfarm does not dispatch Blender jobs there."}
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">
          <Gauge className="h-3 w-3" />
          {provider.gpu_label}
        </span>
        {provider.requires_drive && (
          <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">Drive required</span>
        )}
        {blocked && (
          <span className="chip border-rose-500/25 bg-rose-500/10 text-[10px] text-rose-300">
            <ShieldAlert className="h-3 w-3" />
            Not implemented
          </span>
        )}
      </div>
    </button>
  );
}

function Field({
  label,
  hint,
  children,
  className,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={className}>
      <span className="label">{label}</span>
      {children}
      {hint && <p className="mt-1 text-[10px] leading-relaxed text-slate-600">{hint}</p>}
    </div>
  );
}

export function NewRender() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const projects = useResource(api.projects, [], { pollMs: 8000 });
  const system = useResource(api.system, []);
  const [projectId, setProjectId] = useState(searchParams.get("project") ?? "");
  const [name, setName] = useState("");
  const [provider, setProvider] = useState<ProviderId>("colab");
  const [config, setConfig] = useState<RenderConfigInput>(DEFAULTS);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [initialized, setInitialized] = useState(false);

  const readyProjects = useMemo(
    () => (projects.data ?? []).filter((project) => project.status === "ready"),
    [projects.data],
  );
  const project = useMemo(
    () => projects.data?.find((item) => item.id === projectId) ?? null,
    [projects.data, projectId],
  );
  const providers = system.data?.providers ?? [];
  const driveConnected = Boolean(system.data?.drive.connected);
  const selectedProvider = providers.find((item) => item.id === provider);
  const cloudVersions = system.data?.supported_cloud_versions ?? [];

  useEffect(() => {
    if (initialized || !projects.data || !system.data) return;
    const requested = searchParams.get("project");
    const candidate =
      (requested && readyProjects.find((item) => item.id === requested)) || readyProjects[0] || null;
    const preferred: ProviderId = providers.find((item) => item.id === "colab" && item.dispatchable)
      ? "colab"
      : providers.find((item) => item.id === "local" && item.dispatchable)
        ? "local"
        : "colab";
    if (candidate) {
      setProjectId(candidate.id);
      setName(`${candidate.name} · render`);
      setConfig({
        ...projectDefaults(candidate, DEFAULTS),
        upload_to_drive: preferred === "colab" ? true : driveConnected ? DEFAULTS.upload_to_drive : false,
      });
    }
    setProvider(preferred);
    setInitialized(true);
  }, [initialized, projects.data, readyProjects, searchParams, system.data, providers]);

  const chooseProject = (id: string) => {
    setProjectId(id);
    const next = readyProjects.find((item) => item.id === id);
    if (next) {
      setConfig((current) => projectDefaults(next, current));
      if (!name.trim()) setName(`${next.name} · render`);
    }
  };

  const frameCount = Math.max(1, config.frame_end - config.frame_start + 1);
  const effectiveFrameCount = config.frame_mode === "single" ? 1 : frameCount;
  const maxFrames = system.data?.limits.max_frames ?? 2000;
  const missingAssets = project?.missing_assets ?? [];
  const fileVersion = String((project?.inspection ?? {}).file_blender_version ?? "");
  const projectVersion = fileVersion.match(/^(\d+)\.(\d+)/);
  const selectedVersion = config.blender_version.split(".").map(Number);
  const versionTooOld =
    provider === "colab" &&
    projectVersion !== null &&
    (selectedVersion[0] < Number(projectVersion[1]) ||
      (selectedVersion[0] === Number(projectVersion[1]) && selectedVersion[1] < Number(projectVersion[2])));

  const validation: string[] = [];
  if (!project) validation.push("Choose a validated project to render.");
  if (project && project.status !== "ready") validation.push("The selected project is not ready.");
  if (provider === "colab" && !driveConnected) validation.push("Connect Google Drive to create a Colab job.");
  if (provider === "colab" && !config.upload_to_drive) validation.push("Colab jobs must upload output to Google Drive.");
  if (provider === "local" && !selectedProvider?.dispatchable) validation.push("Local rendering is disabled on this backend.");
  if (provider === "local" && config.upload_to_drive && !driveConnected) validation.push("Connect Google Drive or disable the upload toggle.");
  if (config.frame_end < config.frame_start) validation.push("The end frame must be greater than or equal to the start frame.");
  if (effectiveFrameCount > maxFrames) validation.push(`This render requests ${effectiveFrameCount} frames; the limit is ${maxFrames}.`);
  if (config.engine === "eevee" && config.device === "cpu") validation.push("Eevee requires a GPU context. Choose auto or GPU.");
  if (config.output_format === "OPEN_EXR" && config.assemble_video) validation.push("OpenEXR sequences cannot be assembled into MP4.");
  if (missingAssets.length > 0 && !config.acknowledge_missing_assets) validation.push(`This project has ${missingAssets.length} missing external asset(s). Fix them or acknowledge the warning.`);
  if (versionTooOld) validation.push(`The project was saved with Blender ${fileVersion}; choose a cloud build at least that new.`);
  if (provider === "kaggle") validation.push("Kaggle rendering is not implemented.");

  const warnings: string[] = [];
  if (provider === "colab") {
    warnings.push("This app cannot start Colab for you. After creating the job, open the generated notebook, choose a GPU runtime, and Run all.");
    warnings.push("GPU availability is detected inside the notebook; a GPU from a previous session is not a guarantee.");
  }
  if (provider === "local") {
    warnings.push("Blender runs on this computer and the computer must stay on for the whole render.");
  }
  if (config.engine === "eevee") {
    warnings.push("Eevee in a headless Colab VM is unreliable and may fail without an EGL/GPU context. Cycles is recommended.");
  }
  if (config.device === "gpu" && !config.allow_cpu_fallback) {
    warnings.push("This job will fail instead of using CPU if the notebook does not detect a usable GPU.");
  }
  if (config.output_format === "OPEN_EXR") {
    warnings.push("OpenEXR frames can be downloaded, but they are not previewable in this browser and cannot be assembled to MP4.");
  }

  const update = <K extends keyof RenderConfigInput>(key: K, value: RenderConfigInput[K]) => {
    setConfig((current) => {
      const next = { ...current, [key]: value };
      if (key === "frame_mode" && value === "single") next.frame_end = next.frame_start;
      if (key === "frame_start" && next.frame_mode === "single") next.frame_end = Number(value);
      if (key === "output_format" && value === "OPEN_EXR") next.assemble_video = false;
      if (key === "engine" && value === "eevee" && next.device === "cpu") next.device = "auto";
      return next;
    });
  };

  const submit = async () => {
    if (!project || validation.length || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const job = await api.createJob({
        project_id: project.id,
        provider,
        name: name.trim() || undefined,
        config: {
          ...config,
          frame_end: config.frame_mode === "single" ? config.frame_start : config.frame_end,
          upload_to_drive: provider === "colab" ? true : config.upload_to_drive,
        },
      });
      toast.push(
        provider === "colab" ? "Colab job created. Preparing the notebook…" : "Local render queued.",
        "success",
      );
      navigate(`/jobs/${job.id}`);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not create the render job";
      setError(message);
      toast.push(message, "error");
    } finally {
      setSubmitting(false);
    }
  };

  if (projects.loading && !projects.data) {
    return (
      <div className="flex h-[50vh] items-center justify-center text-sm text-slate-500">
        <Spinner className="mr-2" />
        Loading render options…
      </div>
    );
  }

  if (!readyProjects.length) {
    return (
      <div className="animate-fade-up">
        <PageHeader
          eyebrow="New render"
          title="Set up a render job"
          description="A validated project is required before any frames can be rendered."
        />
        <div className="panel flex flex-col items-center px-6 py-16 text-center">
          <span className="grid h-12 w-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03]">
            <Layers className="h-5 w-5 text-slate-400" />
          </span>
          <h2 className="mt-4 text-base font-semibold text-slate-200">No validated projects yet</h2>
          <p className="mt-1.5 max-w-md text-sm leading-relaxed text-slate-500">
            Upload a .blend or ZIP and let Blender inspect it. Once its dependencies are validated, it appears here.
          </p>
          <Link to="/projects?upload=1" className="btn-primary mt-5">
            Upload a project
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="New render"
        title="Set up a render job"
        description="Choose a provider and render settings. Cloud jobs are prepared as a notebook you launch yourself."
        actions={
          <Link to="/projects" className="btn-secondary">
            <Layers className="h-4 w-4" />
            Projects
          </Link>
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-6">
          <section className="panel p-5">
            <h2 className="mb-4 flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Layers className="h-4 w-4 text-ember-400" />
              Project
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Validated project">
                <select className="select" value={projectId} onChange={(event) => chooseProject(event.target.value)}>
                  {readyProjects.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Job name" hint="Shown in the dashboard and Colab notebook.">
                <input
                  className="input"
                  value={name}
                  maxLength={255}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="My animation"
                />
              </Field>
            </div>
            {project && (
              <div className="mt-4 flex flex-wrap gap-1.5">
                <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">{formatBytes(project.size_bytes)}</span>
                <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">
                  {String((project.inspection ?? {}).engine_label ?? "Unknown engine")}
                </span>
                <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">
                  {String((project.inspection ?? {}).objects ?? "?")} objects
                </span>
                {missingAssets.length > 0 && (
                  <span className="chip border-amber-500/25 bg-amber-500/10 text-[10px] text-amber-300">
                    <AlertTriangle className="h-3 w-3" />
                    {missingAssets.length} missing assets
                  </span>
                )}
              </div>
            )}
          </section>

          <section className="panel p-5">
            <div className="mb-4 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                <Cloud className="h-4 w-4 text-ember-400" />
                Provider
              </h2>
              {!driveConnected && (
                <Link to="/settings" className="flex items-center gap-1 text-[11px] text-amber-300 hover:text-amber-200">
                  <Settings className="h-3 w-3" />
                  Connect Drive
                </Link>
              )}
            </div>
            <div className="grid gap-3 md:grid-cols-3">
              {providers.map((item) => (
                <ProviderCard
                  key={item.id}
                  provider={item}
                  selected={provider === item.id}
                  driveConnected={driveConnected}
                  onSelect={() => {
                    setProvider(item.id);
                    setConfig((current) => ({
                      ...current,
                      upload_to_drive:
                        item.id === "colab" ? true : driveConnected ? current.upload_to_drive : false,
                    }));
                  }}
                />
              ))}
            </div>
            {provider === "kaggle" && (
              <div className="mt-3 rounded-xl border border-rose-500/20 bg-rose-500/[0.05] px-4 py-3 text-xs leading-relaxed text-rose-100/80">
                <p className="font-semibold text-rose-200">Kaggle rendering is deliberately not implemented.</p>
                <p className="mt-1">
                  Kaggle's Acceptable Use Policy restricts resources to ML/data-science work. Using its GPUs for
                  Blender rendering risks account enforcement.
                </p>
                <a href="https://www.kaggle.com/aup" target="_blank" rel="noreferrer" className="mt-2 inline-flex items-center gap-1 text-rose-300 underline-offset-4 hover:underline">
                  Read the policy <ExternalLink className="h-3 w-3" />
                </a>
              </div>
            )}
            {provider === "colab" && !driveConnected && (
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-500/20 bg-amber-500/[0.05] px-4 py-3 text-xs leading-relaxed text-amber-100/80">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                Colab jobs need Google Drive for the project bundle, notebook and output frames. Connect Drive in Settings first.
              </div>
            )}
          </section>

          <section className="panel p-5">
            <h2 className="mb-4 flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Cpu className="h-4 w-4 text-ember-400" />
              Render settings
            </h2>

            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Engine" hint={config.engine === "eevee" ? "Faster previews; headless Eevee may fail." : "Path-traced and reliable in headless sessions."}>
                <div className="grid grid-cols-2 gap-2">
                  {(["cycles", "eevee"] as const).map((engine) => (
                    <button
                      key={engine}
                      type="button"
                      onClick={() => update("engine", engine)}
                      className={clsx(
                        "rounded-xl border px-3 py-2.5 text-xs font-semibold capitalize transition",
                        config.engine === engine
                          ? "border-ember-500/40 bg-ember-500/10 text-ember-200"
                          : "border-white/[0.07] bg-white/[0.02] text-slate-400 hover:border-white/[0.14]",
                      )}
                    >
                      {engine}
                    </button>
                  ))}
                </div>
              </Field>
              <Field label="Device">
                <select className="select" value={config.device} onChange={(event) => update("device", event.target.value as RenderConfigInput["device"])}>
                  <option value="auto">Auto — prefer GPU</option>
                  <option value="gpu">GPU only (unless fallback allowed)</option>
                  <option value="cpu">CPU only</option>
                </select>
              </Field>
            </div>

            {provider === "colab" && (
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <Field label="Cloud Blender version" hint="The notebook downloads this official Linux build.">
                  <select
                    className="select"
                    value={config.blender_version}
                    onChange={(event) => update("blender_version", event.target.value)}
                  >
                    {cloudVersions.map((release) => (
                      <option key={release.version} value={release.version}>
                        {release.label} · {release.size_mb} MB
                      </option>
                    ))}
                  </select>
                </Field>
                <div className="flex items-end">
                  <div className={clsx("w-full rounded-xl border px-4 py-3 text-[11px] leading-relaxed", versionTooOld ? "border-amber-500/25 bg-amber-500/[0.06] text-amber-200" : "border-white/[0.06] bg-white/[0.02] text-slate-500")}>
                    {projectVersion ? (
                      <>
                        Project saved with Blender <span className="font-mono">{fileVersion}</span>.
                        {versionTooOld ? " Choose a cloud build at least that new, or use local Blender." : " The selected build is compatible by version."}
                      </>
                    ) : (
                      "The project's Blender version was not reported by inspection."
                    )}
                  </div>
                </div>
              </div>
            )}

            <div className="mt-4 grid gap-4 sm:grid-cols-3">
              <Field label="Resolution X">
                <input
                  type="number"
                  className="input"
                  min={16}
                  max={16384}
                  value={config.resolution_x}
                  onChange={(event) => update("resolution_x", Math.max(16, Math.min(16384, Number(event.target.value) || 16)))}
                />
              </Field>
              <Field label="Resolution Y">
                <input
                  type="number"
                  className="input"
                  min={16}
                  max={16384}
                  value={config.resolution_y}
                  onChange={(event) => update("resolution_y", Math.max(16, Math.min(16384, Number(event.target.value) || 16)))}
                />
              </Field>
              <Field label="Resolution %">
                <input
                  type="number"
                  className="input"
                  min={1}
                  max={100}
                  value={config.resolution_percentage}
                  onChange={(event) => update("resolution_percentage", Math.max(1, Math.min(100, Number(event.target.value) || 100)))}
                />
              </Field>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <Field label="Frame mode">
                <div className="grid grid-cols-2 gap-2">
                  {(["animation", "single"] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      onClick={() => update("frame_mode", mode)}
                      className={clsx(
                        "rounded-xl border px-3 py-2.5 text-xs font-semibold capitalize transition",
                        config.frame_mode === mode
                          ? "border-ember-500/40 bg-ember-500/10 text-ember-200"
                          : "border-white/[0.07] bg-white/[0.02] text-slate-400 hover:border-white/[0.14]",
                      )}
                    >
                      {mode}
                    </button>
                  ))}
                </div>
              </Field>
              <div className="grid grid-cols-3 gap-2">
                <Field label="Start frame">
                  <input
                    type="number"
                    className="input"
                    min={0}
                    value={config.frame_start}
                    onChange={(event) => update("frame_start", Math.max(0, Number(event.target.value) || 0))}
                  />
                </Field>
                <Field label="End frame">
                  <input
                    type="number"
                    className="input"
                    min={0}
                    disabled={config.frame_mode === "single"}
                    value={config.frame_mode === "single" ? config.frame_start : config.frame_end}
                    onChange={(event) => update("frame_end", Math.max(0, Number(event.target.value) || 0))}
                  />
                </Field>
                <Field label="FPS">
                  <input
                    type="number"
                    className="input"
                    min={1}
                    max={240}
                    value={config.fps}
                    onChange={(event) => update("fps", Math.max(1, Math.min(240, Number(event.target.value) || 24)))}
                  />
                </Field>
              </div>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-3">
              <Field label="Samples" hint="Cycles samples per pixel.">
                <input
                  type="number"
                  className="input"
                  min={1}
                  max={10000}
                  value={config.samples}
                  onChange={(event) => update("samples", Math.max(1, Math.min(10000, Number(event.target.value) || 1)))}
                />
              </Field>
              <Field label="Output format">
                <select className="select" value={config.output_format} onChange={(event) => update("output_format", event.target.value as RenderConfigInput["output_format"])}>
                  <option value="PNG">PNG</option>
                  <option value="JPEG">JPEG</option>
                  <option value="OPEN_EXR">OpenEXR</option>
                </select>
              </Field>
              <Field label="Frame retries" hint="Retries per frame inside the worker.">
                <input
                  type="number"
                  className="input"
                  min={0}
                  max={5}
                  value={config.max_frame_retries}
                  onChange={(event) => update("max_frame_retries", Math.max(0, Math.min(5, Number(event.target.value) || 0)))}
                />
              </Field>
            </div>

            <div className="mt-4 grid gap-2 sm:grid-cols-2">
              <Toggle
                checked={config.denoise}
                onChange={(value) => update("denoise", value)}
                label="Denoise"
                description="Enable Blender's denoiser for Cycles."
              />
              <Toggle
                checked={config.allow_cpu_fallback}
                onChange={(value) => update("allow_cpu_fallback", value)}
                label="Allow CPU fallback"
                description="Continue on CPU if no usable GPU is found."
              />
              <Toggle
                checked={config.assemble_video}
                onChange={(value) => update("assemble_video", value)}
                label="Assemble MP4"
                description="Use FFmpeg after the frames are complete. Unavailable for OpenEXR."
                disabled={config.output_format === "OPEN_EXR"}
              />
              <Toggle
                checked={provider === "colab" ? true : config.upload_to_drive}
                onChange={(value) => update("upload_to_drive", value)}
                label="Upload to Google Drive"
                description={provider === "colab" ? "Required for Colab jobs so work survives disconnects." : "Optional for local jobs."}
                disabled={provider === "colab" || !driveConnected}
              />
            </div>

            {missingAssets.length > 0 && (
              <div className="mt-4 rounded-xl border border-amber-500/20 bg-amber-500/[0.05] p-4">
                <div className="flex items-start gap-3">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-semibold text-amber-200">
                      {missingAssets.length} missing external asset(s)
                    </p>
                    <p className="mt-1 text-[11px] leading-relaxed text-amber-100/60">
                      Rendering will fail or produce incomplete frames unless the dependencies are fixed. You can
                      acknowledge the warning below, but Renderfarm will never silently ignore missing files.
                    </p>
                    <label className="mt-3 flex cursor-pointer items-start gap-2 text-xs text-amber-100/80">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-3.5 w-3.5 accent-amber-400"
                        checked={config.acknowledge_missing_assets}
                        onChange={(event) => update("acknowledge_missing_assets", event.target.checked)}
                      />
                      I understand and want to render anyway.
                    </label>
                  </div>
                </div>
              </div>
            )}
          </section>
        </div>

        <aside className="space-y-4 xl:sticky xl:top-[84px] xl:self-start">
          <div className="panel overflow-hidden">
            <div className="border-b border-white/[0.06] bg-gradient-to-r from-ember-500/[0.08] to-transparent px-5 py-4">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                <Sparkles className="h-4 w-4 text-ember-400" />
                Render summary
              </h2>
              <p className="mt-0.5 text-[11px] text-slate-500">Review before queueing</p>
            </div>
            <dl className="divide-y divide-white/[0.05] px-5">
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Project</dt>
                <dd className="max-w-[190px] truncate text-right text-slate-300">{project?.name ?? "—"}</dd>
              </div>
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Provider</dt>
                <dd className={clsx("chip", providerMeta[provider].chip)}>{providerMeta[provider].label}</dd>
              </div>
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Frames</dt>
                <dd className="text-slate-300">
                  {effectiveFrameCount} {effectiveFrameCount === 1 ? "frame" : "frames"}
                  <span className="ml-1 text-slate-600">({config.frame_mode})</span>
                </dd>
              </div>
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Resolution</dt>
                <dd className="text-slate-300">
                  {config.resolution_x} × {config.resolution_y} @ {config.resolution_percentage}%
                </dd>
              </div>
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Engine</dt>
                <dd className="capitalize text-slate-300">
                  {config.engine} · {config.device} · {config.samples} spp
                </dd>
              </div>
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Output</dt>
                <dd className="flex items-center gap-1.5 text-slate-300">
                  <Film className="h-3 w-3 text-slate-500" />
                  {config.output_format}
                  {config.assemble_video && config.output_format !== "OPEN_EXR" ? " + MP4" : ""}
                </dd>
              </div>
              <div className="flex items-center justify-between py-3 text-xs">
                <dt className="text-slate-500">Google Drive</dt>
                <dd className={config.upload_to_drive ? "text-emerald-300" : "text-slate-500"}>
                  {config.upload_to_drive ? "Upload output" : "Local only"}
                </dd>
              </div>
            </dl>

            {warnings.length > 0 && (
              <div className="border-t border-white/[0.06] px-5 py-4">
                <p className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-amber-300">
                  <Info className="h-3 w-3" />
                  Before you queue
                </p>
                <ul className="mt-2 space-y-1.5">
                  {warnings.map((warning) => (
                    <li key={warning} className="flex items-start gap-1.5 text-[10px] leading-relaxed text-slate-500">
                      <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-600" />
                      {warning}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="border-t border-white/[0.06] p-4">
              {error && (
                <div className="mb-3 flex items-start gap-2 rounded-lg border border-rose-500/20 bg-rose-500/[0.06] px-3 py-2 text-[11px] text-rose-200">
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                  {error}
                </div>
              )}
              {validation.length > 0 && (
                <div className="mb-3 rounded-lg border border-amber-500/20 bg-amber-500/[0.05] px-3 py-2">
                  <ul className="space-y-1">
                    {validation.map((message) => (
                      <li key={message} className="text-[10px] leading-relaxed text-amber-200/80">
                        {message}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <button
                type="button"
                className="btn-primary w-full"
                disabled={validation.length > 0 || submitting}
                onClick={() => void submit()}
              >
                {submitting ? <Spinner /> : provider === "colab" ? <Cloud className="h-4 w-4" /> : <MonitorPlay className="h-4 w-4" />}
                {submitting ? "Creating job…" : provider === "colab" ? "Create Colab job" : "Queue local render"}
              </button>
              <p className="mt-2 text-center text-[10px] leading-relaxed text-slate-600">
                {provider === "colab"
                  ? "You will launch the notebook yourself and select a GPU runtime."
                  : "The render starts on this computer immediately."}
              </p>
            </div>
          </div>

          <div className="rounded-2xl border border-white/[0.06] bg-white/[0.015] p-4">
            <p className="flex items-center gap-2 text-[11px] font-semibold text-slate-400">
              <ShieldAlert className="h-3.5 w-3.5" />
              Honest limits
            </p>
            <ul className="mt-2 space-y-1.5 text-[10px] leading-relaxed text-slate-500">
              <li>• Free Colab GPU availability is not guaranteed and can change between sessions.</li>
              <li>• Sessions can stop without warning; completed frames on Drive are skipped on resume.</li>
              <li>• Renderfarm never starts Colab sessions through automation or bypasses runtime limits.</li>
              <li>• Kaggle rendering is blocked by policy, not by a missing button.</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  );
}
