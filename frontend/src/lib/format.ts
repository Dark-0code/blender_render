import type { JobStatus, ProviderId, ProjectStatus } from "./types";

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${value >= 10 || exponent === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[exponent]}`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function formatRelative(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const seconds = Math.round((date.getTime() - Date.now()) / 1000);
  const abs = Math.abs(seconds);
  const formatter = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  if (abs < 60) return formatter.format(seconds, "second");
  if (abs < 3600) return formatter.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return formatter.format(Math.round(seconds / 3600), "hour");
  return formatter.format(Math.round(seconds / 86400), "day");
}

export function formatDuration(start: string | null, end: string | null): string {
  if (!start) return "—";
  const from = new Date(start).getTime();
  const to = end ? new Date(end).getTime() : Date.now();
  if (Number.isNaN(from) || Number.isNaN(to) || to < from) return "—";
  const seconds = Math.floor((to - from) / 1000);
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

export function clampPercent(value: number | null | undefined): number {
  if (!Number.isFinite(value ?? NaN)) return 0;
  return Math.max(0, Math.min(100, Number(value)));
}

/**
 * Describe the device a worker actually reported. A GPU is only named when
 * the worker explicitly reported `device: "GPU"`; a CPU report is never
 * rewritten as "GPU detected".
 */
export function gpuLabel(
  gpu: Record<string, unknown> | null | undefined,
  fallback = "Not reported yet",
): string {
  if (!gpu) return fallback;
  const device = typeof gpu.device === "string" ? gpu.device : "";
  const name =
    typeof gpu.name === "string"
      ? gpu.name
      : typeof gpu.gpu_name === "string"
        ? gpu.gpu_name
        : "";
  if (device === "GPU") return name || "GPU detected";
  if (device === "CPU") return "CPU only — no usable GPU";
  return name || fallback;
}

export interface StatusMeta {
  label: string;
  dot: string;
  chip: string;
  bar: string;
}

export const jobStatusMeta: Record<JobStatus, StatusMeta> = {
  queued: {
    label: "Queued",
    dot: "bg-slate-400",
    chip: "border-slate-500/25 bg-slate-500/10 text-slate-300",
    bar: "bg-slate-400",
  },
  preparing: {
    label: "Preparing",
    dot: "bg-sky-400",
    chip: "border-sky-500/25 bg-sky-500/10 text-sky-300",
    bar: "bg-sky-400",
  },
  awaiting_launch: {
    label: "Awaiting launch",
    dot: "bg-violet-400",
    chip: "border-violet-500/25 bg-violet-500/10 text-violet-300",
    bar: "bg-violet-400",
  },
  rendering: {
    label: "Rendering",
    dot: "bg-ember-400",
    chip: "border-ember-500/30 bg-ember-500/10 text-ember-300",
    bar: "bg-gradient-to-r from-ember-500 to-amber-400",
  },
  uploading: {
    label: "Uploading",
    dot: "bg-cyan-400",
    chip: "border-cyan-500/25 bg-cyan-500/10 text-cyan-300",
    bar: "bg-cyan-400",
  },
  completed: {
    label: "Completed",
    dot: "bg-emerald-400",
    chip: "border-emerald-500/25 bg-emerald-500/10 text-emerald-300",
    bar: "bg-emerald-400",
  },
  failed: {
    label: "Failed",
    dot: "bg-rose-400",
    chip: "border-rose-500/25 bg-rose-500/10 text-rose-300",
    bar: "bg-rose-400",
  },
  paused: {
    label: "Paused",
    dot: "bg-amber-400",
    chip: "border-amber-500/25 bg-amber-500/10 text-amber-300",
    bar: "bg-amber-400",
  },
  cancelled: {
    label: "Cancelled",
    dot: "bg-zinc-500",
    chip: "border-zinc-500/25 bg-zinc-500/10 text-zinc-400",
    bar: "bg-zinc-500",
  },
};

export const projectStatusMeta: Record<ProjectStatus, StatusMeta> = {
  uploaded: {
    label: "Uploaded",
    dot: "bg-slate-400",
    chip: "border-slate-500/25 bg-slate-500/10 text-slate-300",
    bar: "bg-slate-400",
  },
  extracting: {
    label: "Extracting",
    dot: "bg-sky-400",
    chip: "border-sky-500/25 bg-sky-500/10 text-sky-300",
    bar: "bg-sky-400",
  },
  needs_blend_selection: {
    label: "Choose .blend",
    dot: "bg-violet-400",
    chip: "border-violet-500/25 bg-violet-500/10 text-violet-300",
    bar: "bg-violet-400",
  },
  inspecting: {
    label: "Inspecting",
    dot: "bg-cyan-400",
    chip: "border-cyan-500/25 bg-cyan-500/10 text-cyan-300",
    bar: "bg-cyan-400",
  },
  ready: {
    label: "Ready",
    dot: "bg-emerald-400",
    chip: "border-emerald-500/25 bg-emerald-500/10 text-emerald-300",
    bar: "bg-emerald-400",
  },
  invalid: {
    label: "Invalid",
    dot: "bg-rose-400",
    chip: "border-rose-500/25 bg-rose-500/10 text-rose-300",
    bar: "bg-rose-400",
  },
};

export const providerMeta: Record<ProviderId, { label: string; short: string; chip: string }> = {
  colab: {
    label: "Google Colab",
    short: "Colab",
    chip: "border-amber-400/25 bg-amber-400/10 text-amber-200",
  },
  local: {
    label: "Local fallback",
    short: "Local",
    chip: "border-sky-400/25 bg-sky-400/10 text-sky-200",
  },
  kaggle: {
    label: "Kaggle",
    short: "Kaggle",
    chip: "border-rose-400/25 bg-rose-400/10 text-rose-200",
  },
};

export function isActiveStatus(status: JobStatus): boolean {
  return ["queued", "preparing", "awaiting_launch", "rendering", "uploading"].includes(status);
}

export function statusLabel(status: string): string {
  return status.replaceAll("_", " ");
}
