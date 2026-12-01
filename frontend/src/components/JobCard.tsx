import { Link } from "react-router-dom";
import { clsx } from "clsx";
import { ArrowUpRight, Cpu, Frame, Images } from "lucide-react";
import type { Job } from "../lib/types";
import { formatRelative, gpuLabel, isActiveStatus, jobStatusMeta, providerMeta, clampPercent } from "../lib/format";
import { ProgressBar, StatusChip } from "./ui";

export function ProviderBadge({ provider }: { provider: Job["provider"] }) {
  const meta = providerMeta[provider];
  return <span className={clsx("chip", meta.chip)}>{meta.short}</span>;
}

export function JobRow({ job }: { job: Job }) {
  const meta = jobStatusMeta[job.status];
  const percent = job.total_frames
    ? (job.completed_frames / job.total_frames) * 100
    : job.progress;

  return (
    <Link
      to={`/jobs/${job.id}`}
      className="group flex flex-col gap-3 px-4 py-4 transition hover:bg-white/[0.025] sm:grid sm:grid-cols-[minmax(0,1.6fr)_100px_130px_150px_120px_28px] sm:items-center sm:gap-4"
    >
      <div className="min-w-0">
        <p className="truncate text-sm font-medium text-slate-200 group-hover:text-white">{job.name}</p>
        <p className="mt-0.5 truncate text-[11px] text-slate-500">
          {job.project_name} · {formatRelative(job.updated_at)}
        </p>
      </div>
      <div className="flex items-center gap-2 sm:block">
        <ProviderBadge provider={job.provider} />
      </div>
      <div className="flex items-center gap-2 sm:block">
        <StatusChip status={job.status} pulse />
      </div>
      <div className="min-w-0">
        <ProgressBar value={percent} tone={meta.bar} showLabel />
        <p className="mt-1.5 text-[10px] text-slate-500">
          {job.completed_frames} / {job.total_frames} frames
          {job.current_frame ? ` · frame ${job.current_frame}` : ""}
        </p>
      </div>
      <div className="hidden items-center gap-4 text-[11px] text-slate-500 sm:flex">
        <span className="flex items-center gap-1.5">
          <Frame className="h-3 w-3" />
          {job.config.frame_start}–{job.config.frame_end}
        </span>
        <span className="flex items-center gap-1.5">
          <Images className="h-3 w-3" />
          {job.config.output_format ?? "PNG"}
        </span>
      </div>
      <ArrowUpRight className="hidden h-4 w-4 text-slate-600 transition group-hover:text-ember-400 sm:block" />
    </Link>
  );
}

export function ActiveJobCard({ job }: { job: Job }) {
  const percent = job.total_frames ? (job.completed_frames / job.total_frames) * 100 : job.progress;
  const meta = jobStatusMeta[job.status];
  return (
    <Link
      to={`/jobs/${job.id}`}
      className="panel panel-hover group block overflow-hidden p-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-slate-100 group-hover:text-white">{job.name}</p>
          <p className="mt-0.5 truncate text-[11px] text-slate-500">{job.project_name}</p>
        </div>
        <StatusChip status={job.status} pulse />
      </div>

      <div className="mt-4">
        <div className="mb-2 flex items-end justify-between">
          <span className="text-2xl font-semibold tracking-tight text-white">
            {clampPercent(percent).toFixed(0)}
            <span className="text-sm text-slate-500">%</span>
          </span>
          <span className="text-[11px] text-slate-500">
            {job.completed_frames}/{job.total_frames} frames
          </span>
        </div>
        <ProgressBar value={percent} tone={meta.bar} />
      </div>

      <div className="mt-4 flex items-center justify-between text-[11px] text-slate-500">
        <span className="flex items-center gap-1.5 truncate">
          <Cpu className="h-3 w-3 shrink-0" />
          {gpuLabel(job.gpu, "Detecting GPU…")}
        </span>
        <span>{isActiveStatus(job.status) ? "Live" : formatRelative(job.updated_at)}</span>
      </div>
    </Link>
  );
}
