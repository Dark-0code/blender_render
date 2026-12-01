import { useEffect } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  Boxes,
  CheckCircle2,
  Cloud,
  Cpu,
  Frame,
  HardDrive,
  Plus,
  Rocket,
  ShieldAlert,
  UploadCloud,
} from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";
import { formatBytes, formatRelative, isActiveStatus, jobStatusMeta } from "../lib/format";
import { ActiveJobCard, JobRow } from "../components/JobCard";
import { EmptyState, PageHeader, SectionTitle, Spinner, StatusChip } from "../components/ui";

function StatCard({
  label,
  value,
  hint,
  icon: Icon,
  accent,
}: {
  label: string;
  value: string | number;
  hint: string;
  icon: typeof Activity;
  accent: string;
}) {
  return (
    <div className="panel relative overflow-hidden p-5">
      <div className={`absolute -right-8 -top-8 h-24 w-24 rounded-full opacity-20 blur-2xl ${accent}`} />
      <div className="flex items-start justify-between">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">{label}</p>
          <p className="mt-3 text-3xl font-semibold tracking-tight text-white">{value}</p>
          <p className="mt-1 text-[11px] text-slate-500">{hint}</p>
        </div>
        <div className="grid h-9 w-9 place-items-center rounded-xl border border-white/[0.08] bg-white/[0.03]">
          <Icon className="h-4 w-4 text-slate-300" />
        </div>
      </div>
    </div>
  );
}

export function Dashboard() {
  const { data, loading, error, refresh } = useResource(api.dashboard, [], { pollMs: 15000 });
  const { event } = useLive();

  useEffect(() => {
    if (event) void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event?.seq]);

  if (loading && !data) {
    return (
      <div className="flex h-[60vh] items-center justify-center text-sm text-slate-500">
        <Spinner className="mr-2 h-4 w-4" />
        Loading render room…
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="panel border-rose-500/20 p-6">
        <h2 className="text-lg font-semibold text-rose-200">The dashboard could not be loaded</h2>
        <p className="mt-2 text-sm text-slate-400">{error}</p>
        <button type="button" className="btn-secondary mt-4" onClick={() => void refresh()}>
          Try again
        </button>
      </div>
    );
  }

  if (!data) return null;

  const { stats, active_jobs, recent_jobs, recent_projects, providers, drive_connected } = data;
  const active = active_jobs.filter((job) => isActiveStatus(job.status));
  const colab = providers.find((provider) => provider.id === "colab");
  const local = providers.find((provider) => provider.id === "local");

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Overview"
        title="Your render room"
        description="Queue Blender renders to an official Colab notebook, follow every frame, and keep finished work in Google Drive."
        actions={
          <>
            <Link to="/projects?upload=1" className="btn-secondary">
              <UploadCloud className="h-4 w-4" />
              Upload project
            </Link>
            <Link to="/render/new" className="btn-primary">
              <Plus className="h-4 w-4" />
              New render
            </Link>
          </>
        }
      />

      <section className="relative mb-7 overflow-hidden rounded-3xl border border-white/[0.07] bg-gradient-to-br from-ink-800 via-ink-850 to-ink-900 p-6 shadow-panel sm:p-8">
        <div className="pointer-events-none absolute inset-0 grid-noise opacity-40" />
        <div className="pointer-events-none absolute -right-24 -top-32 h-80 w-80 rounded-full bg-ember-500/10 blur-3xl" />
        <div className="relative flex flex-col gap-7 lg:flex-row lg:items-center lg:justify-between">
          <div className="max-w-2xl">
            <div className="mb-4 flex flex-wrap items-center gap-2">
              <span className="chip border-ember-500/30 bg-ember-500/10 text-ember-300">
                <Rocket className="h-3 w-3" />
                Personal render farm
              </span>
              <span className="chip border-white/10 bg-white/[0.03] text-slate-400">
                Budget $0 workflow
              </span>
            </div>
            <h2 className="text-balance text-2xl font-semibold tracking-tight text-white sm:text-[1.7rem]">
              Cloud GPU rendering without pretending a GPU is guaranteed.
            </h2>
            <p className="mt-2.5 max-w-xl text-sm leading-relaxed text-slate-400">
              Colab notebooks are generated per job and launched by you in Google Colab. Renderfarm tracks
              frames through Drive, resumes missing frames, and can fall back to this computer only when you
              explicitly enable it.
            </p>
            <div className="mt-5 flex flex-wrap items-center gap-4 text-[11px] text-slate-500">
              <span className="flex items-center gap-1.5">
                <Cloud className="h-3.5 w-3.5" />
                Drive {drive_connected ? "connected" : "not connected"}
              </span>
              <span className="flex items-center gap-1.5">
                <Cpu className="h-3.5 w-3.5" />
                Colab GPU: {colab?.gpu_label ?? "not verified"}
              </span>
              <span className="flex items-center gap-1.5">
                <HardDrive className="h-3.5 w-3.5" />
                Local fallback: {local?.dispatchable ? "enabled" : "off"}
              </span>
            </div>
          </div>
          <div className="grid shrink-0 grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-2">
            {[
              { label: "Active", value: active.length, icon: Activity },
              { label: "Queued", value: stats.queued_jobs, icon: Frame },
              { label: "Paused", value: stats.paused_jobs, icon: ShieldAlert },
              { label: "Completed", value: stats.completed_jobs, icon: CheckCircle2 },
            ].map((item) => (
              <div
                key={item.label}
                className="min-w-[104px] rounded-2xl border border-white/[0.06] bg-white/[0.025] px-4 py-3.5 backdrop-blur"
              >
                <item.icon className="h-4 w-4 text-ember-400" />
                <p className="mt-2.5 text-xl font-semibold text-white">{item.value}</p>
                <p className="text-[10px] uppercase tracking-[0.14em] text-slate-500">{item.label}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <div className="mb-8 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatCard
          label="Total renders"
          value={stats.total_jobs}
          hint="All jobs in this workspace"
          icon={Rocket}
          accent="bg-ember-500"
        />
        <StatCard
          label="Frames rendered"
          value={stats.total_frames_rendered.toLocaleString()}
          hint="Across completed and active jobs"
          icon={Frame}
          accent="bg-sky-500"
        />
        <StatCard
          label="Active now"
          value={stats.running_jobs + stats.queued_jobs}
          hint={`${stats.running_jobs} running · ${stats.queued_jobs} queued`}
          icon={Activity}
          accent="bg-emerald-500"
        />
        <StatCard
          label="Needs attention"
          value={stats.failed_jobs + stats.paused_jobs}
          hint={`${stats.failed_jobs} failed · ${stats.paused_jobs} paused`}
          icon={ShieldAlert}
          accent="bg-rose-500"
        />
      </div>

      <section className="mb-8">
        <SectionTitle
          title="Active renders"
          description="Live progress updates arrive over the local WebSocket."
          action={
            <Link to="/jobs" className="text-xs text-slate-400 transition hover:text-ember-300">
              View all jobs →
            </Link>
          }
        />
        {active.length ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {active.map((job) => (
              <ActiveJobCard key={job.id} job={job} />
            ))}
          </div>
        ) : (
          <EmptyState
            icon={Rocket}
            title="Nothing is rendering right now"
            description="Upload a .blend file or a ZIP with its textures, validate it, then queue your first render."
            action={
              <div className="flex gap-2">
                <Link to="/projects?upload=1" className="btn-secondary">
                  Upload a project
                </Link>
                <Link to="/render/new" className="btn-primary">
                  New render
                </Link>
              </div>
            }
          />
        )}
      </section>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(320px,1fr)]">
        <section className="panel overflow-hidden">
          <div className="flex items-center justify-between border-b border-white/[0.06] px-5 py-4">
            <div>
              <h2 className="text-sm font-semibold text-slate-200">Recent jobs</h2>
              <p className="mt-0.5 text-[11px] text-slate-500">The latest activity in this workspace</p>
            </div>
            <Link to="/jobs" className="btn-ghost px-2.5 py-1.5 text-xs">
              All jobs
              <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
          {recent_jobs.length ? (
            <div className="divide-y divide-white/[0.05]">
              {recent_jobs.map((job) => (
                <JobRow key={job.id} job={job} />
              ))}
            </div>
          ) : (
            <div className="px-5 py-10 text-center text-sm text-slate-500">No render jobs yet.</div>
          )}
        </section>

        <div className="space-y-6">
          <section className="panel p-5">
            <SectionTitle
              title="Providers"
              description="Only real, detected capability is shown."
              action={
                <Link to="/providers" className="text-xs text-slate-400 transition hover:text-ember-300">
                  Details →
                </Link>
              }
            />
            <div className="space-y-2.5">
              {providers.map((provider) => (
                <Link
                  key={provider.id}
                  to="/providers"
                  className="group flex items-center justify-between gap-3 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-3 transition hover:border-white/[0.12] hover:bg-white/[0.035]"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-slate-200">{provider.name}</span>
                      {provider.status === "blocked" && (
                        <span className="chip border-rose-500/25 bg-rose-500/10 text-[10px] text-rose-300">
                          Policy blocked
                        </span>
                      )}
                    </div>
                    <p className="mt-0.5 truncate text-[11px] text-slate-500">{provider.gpu_label}</p>
                  </div>
                  <span
                    className={`h-2 w-2 shrink-0 rounded-full ${
                      provider.status === "available"
                        ? "bg-emerald-400"
                        : provider.status === "blocked"
                          ? "bg-rose-400"
                          : "bg-slate-600"
                    }`}
                  />
                </Link>
              ))}
            </div>
          </section>

          <section className="panel p-5">
            <SectionTitle
              title="Recent projects"
              description="Uploads and validation results"
              action={
                <Link to="/projects" className="text-xs text-slate-400 transition hover:text-ember-300">
                  All →
                </Link>
              }
            />
            {recent_projects.length ? (
              <div className="space-y-2">
                {recent_projects.map((project) => (
                  <Link
                    key={project.id}
                    to={`/projects/${project.id}`}
                    className="group flex items-center justify-between gap-3 rounded-xl px-2 py-2 transition hover:bg-white/[0.03]"
                  >
                    <div className="flex min-w-0 items-center gap-3">
                      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-white/[0.07] bg-white/[0.03]">
                        <Boxes className="h-3.5 w-3.5 text-slate-400" />
                      </span>
                      <div className="min-w-0">
                        <p className="truncate text-xs font-medium text-slate-200">{project.name}</p>
                        <p className="truncate text-[10px] text-slate-500">
                          {formatBytes(project.size_bytes)} · {formatRelative(project.updated_at)}
                        </p>
                      </div>
                    </div>
                    <StatusChip status={project.status} kind="project" />
                  </Link>
                ))}
              </div>
            ) : (
              <p className="py-4 text-center text-xs text-slate-500">No projects uploaded yet.</p>
            )}
          </section>
        </div>
      </div>

      {stats.total_jobs > 0 && (
        <div className="mt-8 flex items-center justify-between rounded-2xl border border-white/[0.06] bg-white/[0.015] px-5 py-4">
          <div className="flex items-center gap-3">
            <span className="grid h-8 w-8 place-items-center rounded-lg bg-white/[0.04]">
              <ArrowUpRight className="h-4 w-4 text-slate-400" />
            </span>
            <div>
              <p className="text-xs font-medium text-slate-300">Keep an eye on long animations</p>
              <p className="text-[11px] text-slate-500">
                Free Colab sessions can stop without warning. Frames already on Drive are skipped on resume.
              </p>
            </div>
          </div>
          <Link to="/jobs" className="hidden text-xs text-slate-400 transition hover:text-ember-300 sm:block">
            Manage jobs →
          </Link>
        </div>
      )}

      {recent_jobs.length > 0 && (
        <div className="mt-6 flex flex-wrap gap-2">
          {Array.from(new Set(recent_jobs.map((job) => job.status))).map((status) => {
            const meta = jobStatusMeta[status];
            const count = recent_jobs.filter((job) => job.status === status).length;
            return (
              <span key={status} className={`chip ${meta.chip}`}>
                <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} />
                {meta.label} · {count}
              </span>
            );
          })}
        </div>
      )}
    </div>
  );
}
