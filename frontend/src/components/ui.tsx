import { clsx } from "clsx";
import { Loader2, X, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import type { JobStatus, ProjectStatus } from "../lib/types";
import { jobStatusMeta, projectStatusMeta, clampPercent } from "../lib/format";

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-8 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {eyebrow && (
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-[0.22em] text-ember-400">
            {eyebrow}
          </p>
        )}
        <h1 className="text-3xl font-semibold tracking-tight text-white sm:text-[2.1rem]">{title}</h1>
        {description && (
          <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-400">{description}</p>
        )}
      </div>
      {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function StatusChip({
  status,
  kind = "job",
  pulse = false,
}: {
  status: JobStatus | ProjectStatus | string;
  kind?: "job" | "project";
  pulse?: boolean;
}) {
  const table: Record<string, { label: string; dot: string; chip: string }> =
    kind === "job" ? jobStatusMeta : projectStatusMeta;
  const meta = table[status] ?? {
    label: status.replaceAll("_", " "),
    dot: "bg-slate-400",
    chip: "border-slate-500/25 bg-slate-500/10 text-slate-300",
  };
  return (
    <span className={clsx("chip capitalize", meta.chip)}>
      <span
        className={clsx(
          "h-1.5 w-1.5 rounded-full",
          meta.dot,
          pulse && ["rendering", "extracting", "inspecting", "uploading", "preparing"].includes(status) && "animate-pulse",
        )}
      />
      {meta.label}
    </span>
  );
}

export function ProgressBar({
  value,
  tone,
  className,
  showLabel = false,
}: {
  value: number;
  tone?: string;
  className?: string;
  showLabel?: boolean;
}) {
  const percent = clampPercent(value);
  return (
    <div className={clsx("flex items-center gap-3", className)}>
      <div className="h-1.5 min-w-0 flex-1 overflow-hidden rounded-full bg-white/[0.07]">
        <div
          className={clsx("h-full rounded-full transition-[width] duration-700 ease-out", tone ?? "bg-ember-500")}
          style={{ width: `${percent}%` }}
        />
      </div>
      {showLabel && (
        <span className="w-10 shrink-0 text-right font-mono text-[11px] text-slate-400">
          {percent.toFixed(0)}%
        </span>
      )}
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx("h-4 w-4 animate-spin", className)} aria-hidden="true" />;
}

export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-white/[0.08] bg-white/[0.015] px-6 py-14 text-center">
      <div className="mb-4 grid h-12 w-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.035]">
        <Icon className="h-5 w-5 text-slate-400" />
      </div>
      <h3 className="text-base font-semibold text-slate-200">{title}</h3>
      <p className="mt-1.5 max-w-sm text-sm leading-relaxed text-slate-500">{description}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  width = "max-w-lg",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-4 sm:items-center">
      <div
        className="absolute inset-0 bg-black/70 backdrop-blur-sm"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={clsx(
          "relative w-full overflow-hidden rounded-2xl border border-white/[0.09] bg-ink-850 shadow-panel animate-fade-up",
          width,
        )}
      >
        <div className="flex items-start justify-between gap-4 border-b border-white/[0.06] px-6 py-5">
          <div>
            <h2 className="text-lg font-semibold text-white">{title}</h2>
            {description && <p className="mt-1 text-sm text-slate-400">{description}</p>}
          </div>
          <button type="button" onClick={onClose} className="btn-ghost -mr-2 px-2 py-2" aria-label="Close">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="max-h-[70vh] overflow-y-auto px-6 py-5">{children}</div>
        {footer && <div className="flex justify-end gap-2 border-t border-white/[0.06] px-6 py-4">{footer}</div>}
      </div>
    </div>
  );
}

export function Toggle({
  checked,
  onChange,
  label,
  description,
  disabled = false,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  label: string;
  description?: string;
  disabled?: boolean;
}) {
  return (
    <label
      className={clsx(
        "flex cursor-pointer items-start justify-between gap-4 rounded-xl border border-white/[0.07] bg-white/[0.02] px-4 py-3 transition",
        disabled ? "cursor-not-allowed opacity-50" : "hover:border-white/[0.12] hover:bg-white/[0.035]",
      )}
    >
      <span className="min-w-0">
        <span className="block text-sm font-medium text-slate-200">{label}</span>
        {description && <span className="mt-0.5 block text-xs leading-relaxed text-slate-500">{description}</span>}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={clsx(
          "relative mt-0.5 h-5 w-9 shrink-0 rounded-full border transition",
          checked ? "border-ember-500/40 bg-ember-500" : "border-white/10 bg-ink-700",
        )}
      >
        <span
          className={clsx(
            "absolute top-0.5 h-3.5 w-3.5 rounded-full bg-white shadow transition-all",
            checked ? "left-[18px]" : "left-0.5",
          )}
        />
      </button>
    </label>
  );
}

export function InfoRow({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4 py-2.5">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className={clsx("min-w-0 break-words text-right text-xs text-slate-300", mono && "font-mono")}>
        {value}
      </dd>
    </div>
  );
}

export function SectionTitle({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="mb-4 flex items-end justify-between gap-4">
      <div>
        <h2 className="text-sm font-semibold tracking-tight text-slate-200">{title}</h2>
        {description && <p className="mt-0.5 text-xs text-slate-500">{description}</p>}
      </div>
      {action}
    </div>
  );
}
