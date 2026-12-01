import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { clsx } from "clsx";
import { Aperture, Plus, RefreshCw, Search, X } from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";
import { isActiveStatus, jobStatusMeta } from "../lib/format";
import { JobRow } from "../components/JobCard";
import { EmptyState, PageHeader, Spinner } from "../components/ui";

export function Jobs() {
  const { event } = useLive();
  const jobs = useResource(() => api.jobs({ limit: 300 }), [], { pollMs: 6000 });
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("all");
  const [provider, setProvider] = useState("all");

  useEffect(() => {
    if (event?.type === "job_updated") void jobs.refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event?.seq]);

  const counts = useMemo(() => {
    const list = jobs.data ?? [];
    return {
      all: list.length,
      active: list.filter((job) => isActiveStatus(job.status)).length,
      attention: list.filter((job) => ["failed", "paused"].includes(job.status)).length,
      completed: list.filter((job) => job.status === "completed").length,
    };
  }, [jobs.data]);

  const filtered = useMemo(() => {
    const list = jobs.data ?? [];
    return list.filter((job) => {
      if (status !== "all" && job.status !== status) return false;
      if (provider !== "all" && job.provider !== provider) return false;
      const haystack = `${job.name} ${job.project_name} ${job.id}`.toLowerCase();
      return haystack.includes(query.toLowerCase());
    });
  }, [jobs.data, provider, query, status]);

  const filtersActive = query !== "" || status !== "all" || provider !== "all";

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Render jobs"
        title="Render queue"
        description="Follow every job from preparation through frame rendering, video assembly and Drive upload."
        actions={
          <Link to="/render/new" className="btn-primary">
            <Plus className="h-4 w-4" />
            New render
          </Link>
        }
      />

      <div className="mb-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          { key: "all", label: "All jobs", value: counts.all },
          { key: "active", label: "Active", value: counts.active },
          { key: "completed", label: "Completed", value: counts.completed },
          { key: "attention", label: "Needs attention", value: counts.attention },
        ].map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => {
              if (item.key === "active") {
                setStatus("rendering");
              } else if (item.key === "completed") {
                setStatus("completed");
              } else if (item.key === "attention") {
                setStatus("failed");
              } else {
                setStatus("all");
              }
            }}
            className={clsx(
              "panel p-4 text-left transition hover:border-white/[0.12]",
              (item.key === "all" && status === "all") ||
                (item.key === "active" && status === "rendering") ||
                (item.key === "completed" && status === "completed") ||
                (item.key === "attention" && status === "failed")
                ? "border-ember-500/30 bg-ember-500/[0.04]"
                : "",
            )}
          >
            <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{item.label}</p>
            <p className="mt-2 text-2xl font-semibold text-white">{item.value}</p>
          </button>
        ))}
      </div>

      <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div className="relative w-full lg:max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            className="input pl-9"
            placeholder="Search jobs or projects…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          {query && (
            <button
              type="button"
              className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-500 hover:text-slate-300"
              onClick={() => setQuery("")}
              aria-label="Clear search"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select className="select w-auto py-2 text-xs" value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="all">All statuses</option>
            {Object.entries(jobStatusMeta).map(([value, meta]) => (
              <option key={value} value={value}>
                {meta.label}
              </option>
            ))}
          </select>
          <select className="select w-auto py-2 text-xs" value={provider} onChange={(event) => setProvider(event.target.value)}>
            <option value="all">All providers</option>
            <option value="colab">Google Colab</option>
            <option value="local">Local fallback</option>
          </select>
          {filtersActive && (
            <button
              type="button"
              className="btn-ghost px-2.5 py-2 text-xs"
              onClick={() => {
                setQuery("");
                setStatus("all");
                setProvider("all");
              }}
            >
              Clear
            </button>
          )}
          <button
            type="button"
            className="btn-secondary px-3 py-2 text-xs"
            onClick={() => void jobs.refresh()}
            disabled={jobs.loading}
          >
            <RefreshCw className={clsx("h-3.5 w-3.5", jobs.loading && "animate-spin")} />
            Refresh
          </button>
        </div>
      </div>

      {jobs.error && !jobs.data && (
        <div className="panel mb-5 border-rose-500/20 p-4 text-sm text-rose-200">{jobs.error}</div>
      )}

      {jobs.loading && !jobs.data ? (
        <div className="panel flex h-48 items-center justify-center text-sm text-slate-500">
          <Spinner className="mr-2" />
          Loading jobs…
        </div>
      ) : filtered.length ? (
        <div className="panel overflow-hidden">
          <div className="hidden border-b border-white/[0.06] px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600 sm:grid sm:grid-cols-[minmax(0,1.6fr)_100px_130px_150px_120px_28px] sm:gap-4">
            <span>Job</span>
            <span>Provider</span>
            <span>Status</span>
            <span>Progress</span>
            <span>Frames</span>
            <span />
          </div>
          <div className="divide-y divide-white/[0.05]">
            {filtered.map((job) => (
              <JobRow key={job.id} job={job} />
            ))}
          </div>
        </div>
      ) : jobs.data?.length ? (
        <EmptyState
          icon={Search}
          title="No jobs match these filters"
          description="Try another status or provider, or clear the search."
          action={
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setQuery("");
                setStatus("all");
                setProvider("all");
              }}
            >
              Clear filters
            </button>
          }
        />
      ) : (
        <EmptyState
          icon={Aperture}
          title="No renders yet"
          description="Validate a project, then create a Colab or local render job. Progress will appear here in real time."
          action={
            <Link to="/render/new" className="btn-primary">
              <Plus className="h-4 w-4" />
              Create your first render
            </Link>
          }
        />
      )}

      {filtered.length > 0 && (
        <p className="mt-3 px-1 text-[11px] text-slate-600">
          Showing {filtered.length} of {jobs.data?.length ?? 0} jobs. Active jobs refresh automatically.
        </p>
      )}
    </div>
  );
}
