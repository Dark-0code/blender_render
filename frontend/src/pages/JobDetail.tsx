import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { clsx } from "clsx";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Cloud,
  Cpu,
  Download,
  ExternalLink,
  Film,
  Gauge,
  HardDrive,
  Image as ImageIcon,
  Layers,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Terminal,
  Trash2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import { api, previewUrl, videoUrl } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";
import { useToast } from "../components/Toast";
import {
  clampPercent,
  formatDate,
  formatDuration,
  formatRelative,
  gpuLabel,
  isActiveStatus,
  jobStatusMeta,
  providerMeta,
} from "../lib/format";
import { InfoRow, Modal, Spinner, StatusChip } from "../components/ui";
import type { Job } from "../lib/types";

function ActionButton({
  icon: Icon,
  label,
  onClick,
  loading,
  variant = "secondary",
}: {
  icon: typeof Pause;
  label: string;
  onClick: () => void;
  loading: boolean;
  variant?: "secondary" | "primary" | "danger" | "ghost";
}) {
  const className =
    variant === "primary"
      ? "btn-primary"
      : variant === "danger"
        ? "btn-danger"
        : variant === "ghost"
          ? "btn-ghost"
          : "btn-secondary";
  return (
    <button type="button" className={clsx(className, "px-3 py-2 text-xs")} onClick={onClick} disabled={loading}>
      {loading ? <Spinner /> : <Icon className="h-3.5 w-3.5" />}
      {label}
    </button>
  );
}

function Callout({
  tone,
  icon: Icon,
  title,
  children,
  action,
}: {
  tone: "amber" | "rose" | "violet" | "sky" | "emerald";
  icon: typeof AlertTriangle;
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  const styles = {
    amber: "border-amber-500/20 bg-amber-500/[0.05] text-amber-100/80",
    rose: "border-rose-500/20 bg-rose-500/[0.05] text-rose-100/80",
    violet: "border-violet-500/20 bg-violet-500/[0.05] text-violet-100/80",
    sky: "border-sky-500/20 bg-sky-500/[0.05] text-sky-100/80",
    emerald: "border-emerald-500/20 bg-emerald-500/[0.05] text-emerald-100/80",
  };
  const iconStyles = {
    amber: "text-amber-400",
    rose: "text-rose-400",
    violet: "text-violet-400",
    sky: "text-sky-400",
    emerald: "text-emerald-400",
  };
  return (
    <div className={clsx("rounded-2xl border p-4 sm:p-5", styles[tone])}>
      <div className="flex items-start gap-3">
        <Icon className={clsx("mt-0.5 h-4 w-4 shrink-0", iconStyles[tone])} />
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold">{title}</p>
          <div className="mt-1 text-xs leading-relaxed">{children}</div>
          {action && <div className="mt-3">{action}</div>}
        </div>
      </div>
    </div>
  );
}

export function JobDetail() {
  const { jobId } = useParams<{ jobId: string }>();
  const navigate = useNavigate();
  const toast = useToast();
  const { event } = useLive();
  const [action, setAction] = useState<string | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [selectedFrame, setSelectedFrame] = useState<number | null>(null);
  const [autoScroll, setAutoScroll] = useState(true);
  const logRef = useRef<HTMLPreElement>(null);

  const job = useResource(() => api.job(jobId ?? ""), [jobId], {
    enabled: Boolean(jobId),
    pollMs: 3500,
  });
  const active = Boolean(job.data && isActiveStatus(job.data.status));
  const frames = useResource(() => api.frames(jobId ?? ""), [jobId, job.data?.status], {
    enabled: Boolean(job.data),
    pollMs: active ? 4000 : undefined,
  });
  const logs = useResource(() => api.logs(jobId ?? ""), [jobId, job.data?.status], {
    enabled: Boolean(job.data),
    pollMs: active ? 4000 : undefined,
  });

  useEffect(() => {
    if (event?.type === "job_updated" && (!event.job_id || event.job_id === jobId)) {
      void job.refresh();
      void frames.refresh();
      void logs.refresh();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event?.seq]);

  useEffect(() => {
    const completed = frames.data?.completed ?? [];
    if (!completed.length) {
      setSelectedFrame(null);
      return;
    }
    setSelectedFrame((current) => (current !== null && completed.includes(current) ? current : completed[completed.length - 1]));
  }, [frames.data]);

  useEffect(() => {
    if (autoScroll && logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [logs.data?.logs, autoScroll]);

  const item: Job | null = job.data;
  const meta = item ? jobStatusMeta[item.status] : null;

  const runAction = async (name: string, success: string) => {
    if (!item || action) return;
    setAction(name);
    try {
      const updated = await api.jobAction(item.id, name);
      job.setData(updated);
      toast.push(success, "success");
      await Promise.all([job.refresh(), frames.refresh(), logs.refresh()]);
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Action failed", "error");
    } finally {
      setAction(null);
    }
  };

  const removeJob = async () => {
    if (!item) return;
    setAction("delete");
    try {
      await api.deleteJob(item.id);
      toast.push("Job deleted.", "success");
      navigate("/jobs");
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not delete job", "error");
      setAction(null);
    }
  };

  const downloadLogs = () => {
    if (!logs.data?.logs) return;
    const blob = new Blob([logs.data.logs], { type: "text/plain" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${item?.name ?? "render"}-log.txt`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const canPause = item?.provider === "local" && ["queued", "preparing", "rendering"].includes(item.status);
  const canResume = item?.provider === "local" && item.status === "paused";
  const canCancel = item && isActiveStatus(item.status) && !(item.provider === "local" && item.status === "uploading");
  const canRetry = item && ["failed", "cancelled", "paused"].includes(item.status);
  const canDelete = item && !isActiveStatus(item.status);
  const canAssemble =
    item?.provider === "local" &&
    item.status === "completed" &&
    !item.final_video_path &&
    item.config.output_format !== "OPEN_EXR";
  const canUpload =
    item?.provider === "local" &&
    item.status === "completed" &&
    !item.drive_output_folder_id;

  const config = item?.config ?? {};
  const percent = item?.total_frames ? (item.completed_frames / item.total_frames) * 100 : item?.progress ?? 0;
  const completedFrames = frames.data?.completed ?? [];
  const missingFrames = frames.data?.missing ?? [];
  const previewable = frames.data?.previewable ?? item?.config.output_format !== "OPEN_EXR";
  const frameStart = frames.data?.frame_start ?? config.frame_start ?? 1;
  const frameEnd = frames.data?.frame_end ?? config.frame_end ?? 1;
  const gpuName = item?.gpu ? gpuLabel(item.gpu) : null;

  const thumbnails = useMemo(() => {
    if (!item || !previewable) return [];
    if (item.provider === "local" && completedFrames.length <= 24) return completedFrames;
    return [];
  }, [completedFrames, item, previewable]);

  if (job.loading && !item) {
    return (
      <div className="flex h-[50vh] items-center justify-center text-sm text-slate-500">
        <Spinner className="mr-2" />
        Loading job…
      </div>
    );
  }

  if (!item || !meta) {
    return (
      <div className="animate-fade-up">
        <Link to="/jobs" className="btn-ghost mb-4 -ml-2 px-2 text-xs">
          <ArrowLeft className="h-3.5 w-3.5" />
          All jobs
        </Link>
        <div className="panel border-rose-500/20 p-6">
          <h1 className="text-lg font-semibold text-rose-200">Job not found</h1>
          <p className="mt-2 text-sm text-slate-400">{job.error ?? "This render job no longer exists."}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="animate-fade-up">
      <Link to="/jobs" className="btn-ghost mb-4 -ml-2 px-2 text-xs">
        <ArrowLeft className="h-3.5 w-3.5" />
        All jobs
      </Link>

      <div className="mb-6 flex flex-col gap-5 xl:flex-row xl:items-start xl:justify-between">
        <div className="min-w-0">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <StatusChip status={item.status} pulse />
            <span className={clsx("chip", providerMeta[item.provider].chip)}>{providerMeta[item.provider].label}</span>
            {item.attempt > 1 && (
              <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">Attempt {item.attempt}</span>
            )}
            <span className="text-[11px] text-slate-500">Updated {formatRelative(item.updated_at)}</span>
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">{item.name}</h1>
          <p className="mt-1.5 flex flex-wrap items-center gap-2 text-sm text-slate-400">
            <Link to={`/projects/${item.project_id}`} className="link">
              {item.project_name}
            </Link>
            <span className="text-slate-700">·</span>
            <span className="font-mono text-[11px] text-slate-600">{item.id}</span>
          </p>
          {item.message && <p className="mt-2 max-w-2xl text-xs leading-relaxed text-slate-400">{item.message}</p>}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {canPause && (
            <ActionButton icon={Pause} label="Pause" onClick={() => void runAction("pause", "Pause requested.")} loading={action === "pause"} />
          )}
          {canResume && (
            <ActionButton icon={Play} label="Resume" variant="primary" onClick={() => void runAction("resume", "Job resumed.")} loading={action === "resume"} />
          )}
          {item.provider === "colab" && active && (
            <ActionButton icon={RefreshCw} label="Refresh status" onClick={() => void runAction("refresh", "Colab status refreshed.")} loading={action === "refresh"} />
          )}
          {canRetry && (
            <ActionButton icon={RotateCcw} label="Retry" variant="primary" onClick={() => void runAction("retry", "Retry queued.")} loading={action === "retry"} />
          )}
          {canAssemble && (
            <ActionButton icon={Film} label="Assemble video" onClick={() => void runAction("assemble", "Video assembled.")} loading={action === "assemble"} />
          )}
          {canUpload && (
            <ActionButton icon={UploadCloud} label="Upload to Drive" onClick={() => void runAction("upload", "Uploaded to Google Drive.")} loading={action === "upload"} />
          )}
          {canCancel && (
            <ActionButton icon={XCircle} label="Cancel" variant="danger" onClick={() => setCancelOpen(true)} loading={action === "cancel"} />
          )}
          {canDelete && (
            <ActionButton icon={Trash2} label="Delete" variant="ghost" onClick={() => setDeleteOpen(true)} loading={action === "delete"} />
          )}
        </div>
      </div>

      {item.error && (
        <div className="mb-5">
          <Callout tone="rose" icon={AlertTriangle} title="Render error">
            <p className="break-words">{item.error}</p>
            {item.manual_action && <p className="mt-1.5 text-rose-200/60">{item.manual_action}</p>}
          </Callout>
        </div>
      )}

      {item.status === "awaiting_launch" && (
        <div className="mb-5">
          <Callout
            tone="violet"
            icon={Cloud}
            title="Launch the generated Colab notebook"
            action={
              <div className="flex flex-wrap gap-2">
                {item.provider_url ? (
                  <a href={item.provider_url} target="_blank" rel="noreferrer" className="btn-primary px-3 py-2 text-xs">
                    <ExternalLink className="h-3.5 w-3.5" />
                    Open notebook in Colab
                  </a>
                ) : (
                  <span className="btn-secondary px-3 py-2 text-xs opacity-60">
                    <Spinner />
                    Preparing notebook…
                  </span>
                )}
                <button type="button" className="btn-secondary px-3 py-2 text-xs" onClick={() => void runAction("refresh", "Status refreshed.")} disabled={action === "refresh"}>
                  {action === "refresh" ? <Spinner /> : <RefreshCw className="h-3.5 w-3.5" />}
                  Check status
                </button>
              </div>
            }
          >
            <ol className="mt-1 list-decimal space-y-1 pl-4">
              <li>Open the notebook and choose <strong>Runtime → Change runtime type → GPU</strong>.</li>
              <li>Click <strong>Runtime → Run all</strong>. The notebook prints the GPU Colab actually assigned.</li>
              <li>Keep the tab open. Rerun all cells after a disconnect to skip completed frames.</li>
            </ol>
          </Callout>
        </div>
      )}

      {item.status === "paused" && (
        <div className="mb-5">
          <Callout tone="amber" icon={Pause} title={item.provider === "local" ? "Local render paused" : "Colab job paused"}>
            {item.provider === "local"
              ? "Completed frames are kept on disk. Resume when you are ready; existing frames are skipped."
              : "Reopen the notebook and Run all to resume. Frames already on Drive are skipped."}
          </Callout>
        </div>
      )}

      {item.status === "cancelled" && (
        <div className="mb-5">
          <Callout tone="sky" icon={XCircle} title="Job cancelled">
            {item.message ?? "Monitoring stopped."} {item.provider === "colab" ? "Stop the notebook manually if it is still running." : "Completed frames are kept on disk."}
          </Callout>
        </div>
      )}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.5fr)_minmax(340px,1fr)]">
        <div className="space-y-6">
          <section className="panel p-5">
            <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-slate-500">Progress</p>
                <p className="mt-1 text-4xl font-semibold tracking-tight text-white">
                  {clampPercent(percent).toFixed(0)}
                  <span className="text-lg text-slate-500">%</span>
                </p>
              </div>
              <div className="flex flex-wrap gap-4 text-right text-[11px] text-slate-500">
                <span>
                  <span className="block text-sm font-medium text-slate-200">{item.completed_frames}</span>
                  completed
                </span>
                <span>
                  <span className="block text-sm font-medium text-slate-200">{item.total_frames}</span>
                  total frames
                </span>
                <span>
                  <span className="block text-sm font-medium text-slate-200">{item.failed_frames}</span>
                  failed
                </span>
                <span>
                  <span className="block text-sm font-medium text-slate-200">{item.current_frame ?? "—"}</span>
                  current
                </span>
              </div>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-white/[0.07]">
              <div className={clsx("h-full rounded-full transition-[width] duration-700", meta.bar)} style={{ width: `${clampPercent(percent)}%` }} />
            </div>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
              <span>Frames {frameStart}–{frameEnd} · {config.output_format ?? "PNG"}</span>
              <span>{item.started_at ? `Started ${formatDate(item.started_at)}` : "Not started yet"}</span>
            </div>
          </section>

          <section className="panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-4">
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                  <ImageIcon className="h-4 w-4 text-ember-400" />
                  Frame preview
                </h2>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  {completedFrames.length} of {item.total_frames} frames available
                </p>
              </div>
              {selectedFrame !== null && (
                <span className="chip border-white/10 bg-white/[0.03] font-mono text-[10px] text-slate-400">
                  frame {selectedFrame}
                </span>
              )}
            </div>
            <div className="p-5">
              {previewable && selectedFrame !== null ? (
                <div className="overflow-hidden rounded-xl border border-white/[0.06] bg-black/30">
                  <img
                    key={selectedFrame}
                    src={previewUrl(item.id, selectedFrame)}
                    alt={`Rendered frame ${selectedFrame}`}
                    className="max-h-[420px] w-full object-contain"
                    loading="eager"
                  />
                </div>
              ) : (
                <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-white/[0.08] bg-white/[0.015] px-6 py-12 text-center">
                  {!previewable ? (
                    <>
                      <Layers className="h-6 w-6 text-slate-500" />
                      <p className="mt-3 text-sm font-medium text-slate-300">OpenEXR output</p>
                      <p className="mt-1 max-w-sm text-xs leading-relaxed text-slate-500">
                        Frames are rendered and uploaded, but OpenEXR is not previewable in a browser.
                        Download them from Google Drive or the local job folder.
                      </p>
                    </>
                  ) : (
                    <>
                      <ImageIcon className="h-6 w-6 text-slate-600" />
                      <p className="mt-3 text-sm font-medium text-slate-300">
                        {item.status === "completed" ? "No preview frames found" : "Waiting for the first frame"}
                      </p>
                      <p className="mt-1 max-w-sm text-xs leading-relaxed text-slate-500">
                        {item.provider === "colab"
                          ? "Frames appear here after the notebook uploads them to Google Drive."
                          : "The preview updates as Blender finishes frames."}
                      </p>
                    </>
                  )}
                </div>
              )}

              {completedFrames.length > 0 && (
                <div className="mt-4">
                  <div className="no-scrollbar flex gap-2 overflow-x-auto pb-1">
                    {thumbnails.length > 0
                      ? thumbnails.map((frame) => (
                          <button
                            key={frame}
                            type="button"
                            onClick={() => setSelectedFrame(frame)}
                            className={clsx(
                              "relative shrink-0 overflow-hidden rounded-lg border transition",
                              selectedFrame === frame
                                ? "border-ember-500/60 ring-2 ring-ember-500/20"
                                : "border-white/[0.08] opacity-70 hover:opacity-100",
                            )}
                            title={`Frame ${frame}`}
                          >
                            <img src={previewUrl(item.id, frame)} alt={`Frame ${frame}`} className="h-16 w-24 object-cover" loading="lazy" />
                            <span className="absolute bottom-1 left-1 rounded bg-black/70 px-1 py-0.5 font-mono text-[9px] text-white">{frame}</span>
                          </button>
                        ))
                      : completedFrames.map((frame) => (
                          <button
                            key={frame}
                            type="button"
                            onClick={() => setSelectedFrame(frame)}
                            className={clsx(
                              "shrink-0 rounded-lg border px-2.5 py-1.5 font-mono text-[10px] transition",
                              selectedFrame === frame
                                ? "border-ember-500/50 bg-ember-500/10 text-ember-200"
                                : "border-white/[0.07] bg-white/[0.02] text-slate-400 hover:border-white/[0.14]",
                            )}
                          >
                            {frame}
                          </button>
                        ))}
                  </div>
                </div>
              )}

              {missingFrames.length > 0 && !active && item.status !== "completed" && (
                <div className="mt-4 rounded-xl border border-amber-500/20 bg-amber-500/[0.05] px-4 py-3 text-[11px] leading-relaxed text-amber-100/70">
                  <span className="font-semibold text-amber-200">{missingFrames.length} frame(s) missing.</span>{" "}
                  Retry the job to render only the missing frames. Missing frames are detected from the actual files,
                  not from progress counters.
                </div>
              )}
            </div>
          </section>

          <section className="panel overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-4">
              <div>
                <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                  <Terminal className="h-4 w-4 text-ember-400" />
                  Render log
                </h2>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  {logs.data?.truncated ? "Showing the end of a large log file" : "Blender stdout and worker events"}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <label className="flex cursor-pointer items-center gap-1.5 text-[10px] text-slate-500">
                  <input type="checkbox" className="h-3 w-3 accent-ember-500" checked={autoScroll} onChange={(event) => setAutoScroll(event.target.checked)} />
                  Auto-scroll
                </label>
                <button type="button" className="btn-ghost px-2 py-1.5 text-[10px]" onClick={downloadLogs} disabled={!logs.data?.logs}>
                  <Download className="h-3 w-3" />
                  Download
                </button>
                <button type="button" className="btn-ghost px-2 py-1.5 text-[10px]" onClick={() => void logs.refresh()} disabled={logs.loading}>
                  <RefreshCw className={clsx("h-3 w-3", logs.loading && "animate-spin")} />
                  Refresh
                </button>
              </div>
            </div>
            <pre
              ref={logRef}
              className="max-h-[420px] overflow-auto bg-black/25 px-5 py-4 font-mono text-[11px] leading-relaxed text-slate-400"
            >
              {logs.data?.logs?.trim() || "No log output yet. Blender writes here once the render starts."}
            </pre>
          </section>
        </div>

        <aside className="space-y-5">
          <section className="panel p-5">
            <h2 className="mb-3 text-sm font-semibold text-slate-200">Job details</h2>
            <dl className="divide-y divide-white/[0.05]">
              <InfoRow label="Provider" value={providerMeta[item.provider].label} />
              <InfoRow label="Engine" value={`${String(config.engine ?? "—")} · ${String(config.device ?? "auto")}`} />
              <InfoRow label="Resolution" value={`${config.resolution_x ?? "—"} × ${config.resolution_y ?? "—"} @ ${config.resolution_percentage ?? 100}%`} />
              <InfoRow label="Samples" value={String(config.samples ?? "—")} />
              <InfoRow label="Frame range" value={`${frameStart} – ${frameEnd} · ${config.fps ?? "—"} fps`} />
              <InfoRow label="Output" value={String(config.output_format ?? "PNG")} />
              <InfoRow label="Blender" value={String(config.blender_version ?? "Local build")} />
              <InfoRow label="GPU" value={gpuName ?? "Not reported yet"} />
              <InfoRow label="Attempt" value={String(item.attempt)} />
              <InfoRow label="Created" value={formatDate(item.created_at)} />
              <InfoRow label="Duration" value={formatDuration(item.started_at, item.completed_at)} />
              <InfoRow label="Job ID" value={item.id} mono />
            </dl>
          </section>

          {(item.provider === "colab" || item.drive_output_folder_id || item.drive_final_video_url) && (
            <section className="panel p-5">
              <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
                <Cloud className="h-4 w-4 text-ember-400" />
                Google Drive
              </h2>
              {item.drive_output_folder_url ? (
                <a href={item.drive_output_folder_url} target="_blank" rel="noreferrer" className="btn-secondary w-full px-3 py-2 text-xs">
                  <ExternalLink className="h-3.5 w-3.5" />
                  Open run folder in Drive
                </a>
              ) : (
                <p className="text-[11px] leading-relaxed text-slate-500">
                  {item.provider === "colab"
                    ? "The run folder is created when the notebook is prepared."
                    : "This local job has not been uploaded to Drive."}
                </p>
              )}
              {item.drive_upload_progress && (
                <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-3 text-[11px] text-slate-400">
                  <p className="font-medium text-slate-300">Upload {String(item.drive_upload_progress.state ?? "in progress")}</p>
                  {typeof item.drive_upload_progress.frames_uploaded === "number" && (
                    <p className="mt-0.5">
                      {item.drive_upload_progress.frames_uploaded} uploaded · {String(item.drive_upload_progress.frames_skipped ?? 0)} skipped ·{" "}
                      {String(item.drive_upload_progress.frames_total ?? item.total_frames)} total
                    </p>
                  )}
                </div>
              )}
              {item.drive_final_video_url && (
                <a href={item.drive_final_video_url} target="_blank" rel="noreferrer" className="btn-primary mt-3 w-full px-3 py-2 text-xs">
                  <Film className="h-3.5 w-3.5" />
                  Watch final video in Drive
                </a>
              )}
            </section>
          )}

          {(item.final_video_path || item.drive_final_video_url) && (
            <section className="panel overflow-hidden">
              <div className="border-b border-white/[0.06] px-5 py-4">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                  <Film className="h-4 w-4 text-ember-400" />
                  Final video
                </h2>
              </div>
              <div className="p-4">
                {item.final_video_path ? (
                  <>
                    <video controls className="w-full rounded-xl border border-white/[0.07] bg-black" src={videoUrl(item.id)} />
                    <a href={videoUrl(item.id)} download className="btn-secondary mt-3 w-full px-3 py-2 text-xs">
                      <Download className="h-3.5 w-3.5" />
                      Download MP4
                    </a>
                  </>
                ) : (
                  <a href={videoUrl(item.id)} target="_blank" rel="noreferrer" className="btn-primary w-full px-3 py-2 text-xs">
                    <ExternalLink className="h-3.5 w-3.5" />
                    Open video
                  </a>
                )}
              </div>
            </section>
          )}

          {item.provider === "colab" && item.provider_url && (
            <a href={item.provider_url} target="_blank" rel="noreferrer" className="panel panel-hover flex items-center justify-between gap-3 p-4">
              <span className="flex items-center gap-3">
                <span className="grid h-9 w-9 place-items-center rounded-xl border border-amber-500/20 bg-amber-500/10">
                  <Cloud className="h-4 w-4 text-amber-300" />
                </span>
                <span>
                  <span className="block text-xs font-semibold text-slate-200">Colab notebook</span>
                  <span className="block text-[10px] text-slate-500">Open, choose GPU, Run all</span>
                </span>
              </span>
              <ExternalLink className="h-4 w-4 text-slate-500" />
            </a>
          )}

          {item.status === "completed" && (
            <div className="rounded-2xl border border-emerald-500/20 bg-emerald-500/[0.04] p-4">
              <p className="flex items-center gap-2 text-xs font-semibold text-emerald-200">
                <CheckCircle2 className="h-4 w-4" />
                Render complete
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-emerald-100/60">
                {item.completed_at ? `Finished ${formatRelative(item.completed_at)}. ` : ""}
                {missingFrames.length === 0
                  ? "Every expected frame was found."
                  : `${missingFrames.length} expected frame(s) are still missing.`}
              </p>
            </div>
          )}

          <div className="rounded-2xl border border-white/[0.06] bg-white/[0.015] p-4">
            <p className="flex items-center gap-2 text-[11px] font-semibold text-slate-400">
              <Gauge className="h-3.5 w-3.5" />
              Frame integrity
            </p>
            <p className="mt-2 text-[10px] leading-relaxed text-slate-500">
              Completion is confirmed by checking actual frame files, not just counters. Retries keep existing
              frames and render only what is missing.
            </p>
            <div className="mt-3 flex items-center gap-2 text-[10px] text-slate-500">
              <HardDrive className="h-3 w-3" />
              Local artifacts: {item.has_local_artifacts ? "available" : "none"}
            </div>
            <div className="mt-1.5 flex items-center gap-2 text-[10px] text-slate-500">
              <Cpu className="h-3 w-3" />
              GPU source: {item.gpu ? "reported by worker" : "not reported"}
            </div>
          </div>
        </aside>
      </div>

      <Modal
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        title="Cancel render job?"
        description={
          item.provider === "colab"
            ? "This stops monitoring the job. If the notebook is still running, stop it in Colab as well."
            : "The Blender process is terminated. Completed frames are kept on disk."
        }
        footer={
          <>
            <button type="button" className="btn-ghost" onClick={() => setCancelOpen(false)} disabled={action === "cancel"}>
              Keep rendering
            </button>
            <button
              type="button"
              className="btn-danger"
              onClick={async () => {
                setCancelOpen(false);
                await runAction("cancel", "Job cancelled.");
              }}
              disabled={action === "cancel"}
            >
              {action === "cancel" ? <Spinner /> : <XCircle className="h-4 w-4" />}
              Cancel job
            </button>
          </>
        }
      >
        <div className="rounded-xl border border-amber-500/20 bg-amber-500/[0.05] px-4 py-3 text-xs leading-relaxed text-amber-100/70">
          <p className="font-medium text-amber-200">{item.name}</p>
          <p className="mt-1">
            {item.completed_frames} of {item.total_frames} frames are already complete. You can retry later; existing
            frames will be skipped.
          </p>
        </div>
      </Modal>

      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Delete job?"
        description="This removes local job files and logs. Frames and videos already uploaded to Google Drive are not deleted."
        footer={
          <>
            <button type="button" className="btn-ghost" onClick={() => setDeleteOpen(false)} disabled={action === "delete"}>
              Cancel
            </button>
            <button type="button" className="btn-danger" onClick={() => void removeJob()} disabled={action === "delete"}>
              {action === "delete" ? <Spinner /> : <Trash2 className="h-4 w-4" />}
              Delete job
            </button>
          </>
        }
      >
        <div className="rounded-xl border border-rose-500/20 bg-rose-500/[0.05] px-4 py-3 text-xs leading-relaxed text-rose-100/70">
          <p className="font-medium text-rose-200">{item.name}</p>
          <p className="mt-1">This action cannot be undone.</p>
        </div>
      </Modal>
    </div>
  );
}
