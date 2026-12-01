import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { clsx } from "clsx";
import {
  AlertTriangle,
  ArrowRight,
  Boxes,
  FileArchive,
  FileBox,
  FolderOpen,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { api, uploadProject } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";
import { useToast } from "../components/Toast";
import { formatBytes, formatDate, formatRelative, projectStatusMeta } from "../lib/format";
import { EmptyState, Modal, PageHeader, Spinner, StatusChip } from "../components/ui";
import type { Project } from "../lib/types";

function ProjectRow({
  project,
  onDelete,
}: {
  project: Project;
  onDelete: (project: Project) => void;
}) {
  const missing = project.missing_assets?.length ?? 0;
  return (
    <div className="group grid gap-4 px-4 py-4 transition hover:bg-white/[0.025] sm:grid-cols-[minmax(0,1.8fr)_110px_130px_minmax(0,1fr)_150px] sm:items-center">
      <Link to={`/projects/${project.id}`} className="flex min-w-0 items-center gap-3">
        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-white/[0.07] bg-white/[0.03]">
          {project.kind === "zip" ? (
            <FileArchive className="h-4 w-4 text-slate-400" />
          ) : (
            <FileBox className="h-4 w-4 text-ember-400" />
          )}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium text-slate-200 group-hover:text-white">
            {project.name}
          </span>
          <span className="mt-0.5 block truncate text-[11px] text-slate-500">
            {project.original_filename}
          </span>
        </span>
      </Link>

      <div className="flex items-center gap-2 sm:block">
        <StatusChip status={project.status} kind="project" pulse />
      </div>

      <div className="text-[11px] text-slate-500">
        <p>{formatBytes(project.size_bytes)}</p>
        <p className="mt-0.5">
          {project.job_count} {project.job_count === 1 ? "job" : "jobs"} · {formatRelative(project.updated_at)}
        </p>
      </div>

      <div className="min-w-0 text-[11px]">
        {project.status === "needs_blend_selection" ? (
          <Link to={`/projects/${project.id}`} className="text-violet-300 hover:underline">
            Choose one of {project.blend_candidates?.length ?? 0} .blend files
          </Link>
        ) : project.blend_relative_path ? (
          <p className="truncate font-mono text-[10px] text-slate-500" title={project.blend_relative_path}>
            {project.blend_relative_path}
          </p>
        ) : (
          <p className="text-slate-600">No .blend selected</p>
        )}
        {missing > 0 && (
          <p className="mt-1 flex items-center gap-1 text-amber-300">
            <AlertTriangle className="h-3 w-3" />
            {missing} missing asset{missing === 1 ? "" : "s"}
          </p>
        )}
      </div>

      <div className="flex items-center justify-end gap-1.5">
        {project.status === "ready" && (
          <Link to={`/render/new?project=${project.id}`} className="btn-secondary px-2.5 py-1.5 text-xs">
            <Plus className="h-3.5 w-3.5" />
            Render
          </Link>
        )}
        <Link to={`/projects/${project.id}`} className="btn-ghost px-2.5 py-1.5 text-xs">
          Open
          <ArrowRight className="h-3.5 w-3.5" />
        </Link>
        <button
          type="button"
          onClick={() => onDelete(project)}
          className="btn-ghost px-2 py-1.5 text-slate-500 hover:text-rose-300"
          aria-label={`Delete ${project.name}`}
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}

function UploadDialog({
  open,
  onClose,
  onUploaded,
  maxUploadMb,
}: {
  open: boolean;
  onClose: () => void;
  onUploaded: (project: Project) => void;
  maxUploadMb: number;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const toast = useToast();

  const choose = (next: File | null) => {
    setError(null);
    if (!next) {
      setFile(null);
      return;
    }
    const lower = next.name.toLowerCase();
    if (!lower.endsWith(".blend") && !lower.endsWith(".zip")) {
      setError("Choose a .blend file or a .zip archive that contains the project and its assets.");
      return;
    }
    if (next.size > maxUploadMb * 1024 * 1024) {
      setError(`This file is larger than the ${maxUploadMb} MB upload limit.`);
      return;
    }
    setFile(next);
    if (!name) setName(next.name.replace(/\.(blend|zip)$/i, ""));
  };

  const submit = async () => {
    if (!file || uploading) return;
    setUploading(true);
    setError(null);
    setProgress(0);
    try {
      const project = await uploadProject(file, name, setProgress);
      toast.push("Upload complete. Blender validation is starting.", "success");
      onUploaded(project);
      setFile(null);
      setName("");
      setProgress(0);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Upload failed";
      setError(message);
      toast.push(message, "error");
    } finally {
      setUploading(false);
    }
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    choose(event.dataTransfer.files?.[0] ?? null);
  };

  return (
    <Modal
      open={open}
      onClose={() => {
        if (!uploading) onClose();
      }}
      title="Upload a Blender project"
      description="Send a .blend file or a ZIP that contains the .blend and its external assets."
      footer={
        <>
          <button type="button" className="btn-ghost" onClick={onClose} disabled={uploading}>
            Cancel
          </button>
          <button type="button" className="btn-primary" onClick={() => void submit()} disabled={!file || uploading}>
            {uploading ? <Spinner /> : <UploadCloud className="h-4 w-4" />}
            {uploading ? `Uploading ${progress}%` : "Upload project"}
          </button>
        </>
      }
    >
      <div className="space-y-4">
        <div
          role="button"
          tabIndex={0}
          onClick={() => inputRef.current?.click()}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") inputRef.current?.click();
          }}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={clsx(
            "flex cursor-pointer flex-col items-center justify-center rounded-2xl border border-dashed px-6 py-10 text-center transition",
            dragging
              ? "border-ember-400/60 bg-ember-500/[0.08]"
              : "border-white/[0.12] bg-white/[0.015] hover:border-ember-500/40 hover:bg-white/[0.03]",
          )}
        >
          <span className="mb-3 grid h-12 w-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.04]">
            <UploadCloud className="h-5 w-5 text-ember-400" />
          </span>
          {file ? (
            <>
              <p className="text-sm font-medium text-slate-200">{file.name}</p>
              <p className="mt-1 text-xs text-slate-500">{formatBytes(file.size)} · click to replace</p>
            </>
          ) : (
            <>
              <p className="text-sm font-medium text-slate-200">Drop a .blend or .zip here</p>
              <p className="mt-1 text-xs text-slate-500">or click to browse · up to {maxUploadMb} MB</p>
            </>
          )}
          <input
            ref={inputRef}
            type="file"
            accept=".blend,.zip,application/zip"
            className="hidden"
            onChange={(event) => choose(event.target.files?.[0] ?? null)}
          />
        </div>

        <div>
          <label className="label" htmlFor="project-name">
            Project name (optional)
          </label>
          <input
            id="project-name"
            className="input"
            value={name}
            maxLength={255}
            onChange={(event) => setName(event.target.value)}
            placeholder="e.g. Product hero animation"
            disabled={uploading}
          />
        </div>

        {uploading && (
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px] text-slate-400">
              <span>Uploading to this computer</span>
              <span>{progress}%</span>
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-white/[0.07]">
              <div className="h-full rounded-full bg-ember-500 transition-all" style={{ width: `${progress}%` }} />
            </div>
          </div>
        )}

        {error && (
          <div className="flex items-start gap-2 rounded-xl border border-rose-500/20 bg-rose-500/[0.06] px-3.5 py-3 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-3">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-500">What happens next</p>
          <ol className="mt-2 space-y-1.5 text-xs leading-relaxed text-slate-400">
            <li>1. ZIPs are extracted safely and checked for path traversal and size limits.</li>
            <li>2. Blender inspects the project for missing textures, linked libraries, fonts and caches.</li>
            <li>3. If several .blend files exist, you choose which one to render.</li>
            <li>4. Missing dependencies block rendering unless you explicitly acknowledge them.</li>
          </ol>
        </div>
      </div>
    </Modal>
  );
}

export function Projects() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [uploadOpen, setUploadOpen] = useState(searchParams.get("upload") === "1");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [pendingDelete, setPendingDelete] = useState<Project | null>(null);
  const [deleting, setDeleting] = useState(false);
  const navigate = useNavigate();
  const toast = useToast();
  const { event } = useLive();
  const { data: system } = useResource(api.system, []);
  const projects = useResource(api.projects, [], { pollMs: 5000 });

  useEffect(() => {
    if (event?.type === "project_updated") void projects.refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event?.seq]);

  useEffect(() => {
    if (searchParams.get("upload") === "1") setUploadOpen(true);
  }, [searchParams]);

  const closeUpload = useCallback(() => {
    setUploadOpen(false);
    if (searchParams.get("upload")) {
      searchParams.delete("upload");
      setSearchParams(searchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const filtered = useMemo(() => {
    const list = projects.data ?? [];
    return list.filter((project) => {
      const matchesStatus = statusFilter === "all" || project.status === statusFilter;
      const haystack = `${project.name} ${project.original_filename} ${project.blend_relative_path ?? ""}`.toLowerCase();
      return matchesStatus && haystack.includes(query.toLowerCase());
    });
  }, [projects.data, query, statusFilter]);

  const handleDelete = async () => {
    if (!pendingDelete) return;
    setDeleting(true);
    try {
      await api.deleteProject(pendingDelete.id);
      toast.push(`Deleted project “${pendingDelete.name}”.`, "success");
      setPendingDelete(null);
      await projects.refresh();
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not delete project", "error");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Projects"
        title="Source files"
        description="Upload .blend files or ZIP archives. Renderfarm extracts them safely and validates dependencies before any render."
        actions={
          <button type="button" className="btn-primary" onClick={() => setUploadOpen(true)}>
            <UploadCloud className="h-4 w-4" />
            Upload project
          </button>
        }
      />

      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            className="input pl-9"
            placeholder="Search projects…"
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
        <div className="flex items-center gap-2">
          <select className="select w-auto py-2 text-xs" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
            <option value="all">All statuses</option>
            {Object.entries(projectStatusMeta).map(([value, meta]) => (
              <option key={value} value={value}>
                {meta.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn-secondary px-3 py-2 text-xs"
            onClick={() => void projects.refresh()}
            disabled={projects.loading}
          >
            <RefreshCw className={clsx("h-3.5 w-3.5", projects.loading && "animate-spin")} />
            Refresh
          </button>
        </div>
      </div>

      {projects.error && !projects.data && (
        <div className="panel mb-5 border-rose-500/20 p-4 text-sm text-rose-200">{projects.error}</div>
      )}

      {projects.loading && !projects.data ? (
        <div className="panel flex h-48 items-center justify-center text-sm text-slate-500">
          <Spinner className="mr-2" />
          Loading projects…
        </div>
      ) : filtered.length ? (
        <div className="panel overflow-hidden">
          <div className="hidden border-b border-white/[0.06] px-4 py-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-600 sm:grid sm:grid-cols-[minmax(0,1.8fr)_110px_130px_minmax(0,1fr)_150px] sm:gap-4">
            <span>Project</span>
            <span>Status</span>
            <span>Size / jobs</span>
            <span>Selected .blend</span>
            <span className="text-right">Actions</span>
          </div>
          <div className="divide-y divide-white/[0.05]">
            {filtered.map((project) => (
              <ProjectRow key={project.id} project={project} onDelete={setPendingDelete} />
            ))}
          </div>
        </div>
      ) : projects.data?.length ? (
        <EmptyState
          icon={Search}
          title="No projects match this filter"
          description="Try a different status or clear the search to see every uploaded project."
          action={
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setQuery("");
                setStatusFilter("all");
              }}
            >
              Clear filters
            </button>
          }
        />
      ) : (
        <EmptyState
          icon={FolderOpen}
          title="No projects yet"
          description="Upload a .blend file, or a ZIP containing the .blend plus textures and linked libraries."
          action={
            <button type="button" className="btn-primary" onClick={() => setUploadOpen(true)}>
              <UploadCloud className="h-4 w-4" />
              Upload your first project
            </button>
          }
        />
      )}

      {filtered.length > 0 && (
        <p className="mt-3 px-1 text-[11px] text-slate-600">
          Showing {filtered.length} of {projects.data?.length ?? 0} projects. Validation refreshes automatically.
        </p>
      )}

      <UploadDialog
        open={uploadOpen}
        onClose={closeUpload}
        onUploaded={(project) => {
          closeUpload();
          void projects.refresh();
          navigate(`/projects/${project.id}`);
        }}
        maxUploadMb={system?.limits.max_upload_mb ?? 4096}
      />

      <Modal
        open={Boolean(pendingDelete)}
        onClose={() => setPendingDelete(null)}
        title="Delete project?"
        description="This removes the uploaded files and any local render output for this project. Files already in Google Drive are left untouched."
        footer={
          <>
            <button type="button" className="btn-ghost" onClick={() => setPendingDelete(null)} disabled={deleting}>
              Cancel
            </button>
            <button type="button" className="btn-danger" onClick={() => void handleDelete()} disabled={deleting}>
              {deleting ? <Spinner /> : <Trash2 className="h-4 w-4" />}
              Delete project
            </button>
          </>
        }
      >
        <div className="flex items-start gap-3 rounded-xl border border-rose-500/20 bg-rose-500/[0.05] px-4 py-3">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <div className="text-xs leading-relaxed text-rose-100/80">
            <p className="font-medium text-rose-200">{pendingDelete?.name}</p>
            <p className="mt-1">
              {pendingDelete?.job_count ?? 0} render job(s) and {formatBytes(pendingDelete?.size_bytes ?? 0)} of
              project files will be deleted. This cannot be undone.
            </p>
            <p className="mt-1 text-rose-200/60">Uploaded {formatDate(pendingDelete?.created_at)}</p>
          </div>
        </div>
      </Modal>

      <div className="mt-8 flex items-start gap-3 rounded-2xl border border-white/[0.06] bg-white/[0.015] px-5 py-4">
        <Boxes className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
        <p className="text-[11px] leading-relaxed text-slate-500">
          ZIP extraction rejects absolute paths, <span className="font-mono">..</span> traversal, symlinks and
          oversized archives. Blender runs with auto-execution disabled during inspection. This is not an OS-level
          sandbox — only upload projects you trust.
        </p>
      </div>
    </div>
  );
}
