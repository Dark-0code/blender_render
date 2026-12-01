import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { clsx } from "clsx";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  FileBox,
  Image as ImageIcon,
  Layers,
  PackageCheck,
  Plus,
  RefreshCw,
  Trash2,
  Video,
} from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";
import { useToast } from "../components/Toast";
import { formatBytes, formatDate, formatRelative, projectStatusMeta } from "../lib/format";
import { EmptyState, Modal, PageHeader, Spinner, StatusChip } from "../components/ui";
import { JobRow } from "../components/JobCard";
import type { Project } from "../lib/types";

function valueOf(inspection: Record<string, unknown> | null, key: string): string {
  const value = inspection?.[key];
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return value.toLocaleString();
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function InspectionTile({
  icon: Icon,
  label,
  value,
  hint,
}: {
  icon: typeof Layers;
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-3.5">
      <div className="flex items-center gap-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">
        <Icon className="h-3.5 w-3.5" />
        {label}
      </div>
      <p className="mt-2 truncate text-sm font-medium text-slate-200" title={value}>
        {value}
      </p>
      {hint && <p className="mt-0.5 truncate text-[10px] text-slate-600">{hint}</p>}
    </div>
  );
}

export function ProjectDetail() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const toast = useToast();
  const { event } = useLive();
  const [selectedBlend, setSelectedBlend] = useState<string>("");
  const [selecting, setSelecting] = useState(false);
  const [inspecting, setInspecting] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const project = useResource(
    () => api.project(projectId ?? ""),
    [projectId],
    { pollMs: 4000, enabled: Boolean(projectId) },
  );
  const jobs = useResource(
    () => api.jobs({ project_id: projectId, limit: 50 }),
    [projectId],
    { enabled: Boolean(projectId) },
  );

  useEffect(() => {
    if (event?.type === "project_updated" || event?.type === "job_updated") {
      void project.refresh();
      void jobs.refresh();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event?.seq]);

  useEffect(() => {
    if (project.data?.blend_candidates?.length && !selectedBlend) {
      setSelectedBlend(project.data.blend_relative_path ?? project.data.blend_candidates[0]);
    }
  }, [project.data, selectedBlend]);

  const confirmBlend = async () => {
    if (!project.data || !selectedBlend) return;
    setSelecting(true);
    try {
      await api.selectBlend(project.data.id, selectedBlend);
      toast.push("Blend file selected. Blender is inspecting the project.", "success");
      await project.refresh();
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not select this .blend file", "error");
    } finally {
      setSelecting(false);
    }
  };

  const reinspect = async () => {
    if (!project.data) return;
    setInspecting(true);
    try {
      await api.inspectProject(project.data.id);
      toast.push("Project re-inspected.", "success");
      await project.refresh();
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not inspect the project", "error");
    } finally {
      setInspecting(false);
    }
  };

  const remove = async () => {
    if (!project.data) return;
    setDeleting(true);
    try {
      await api.deleteProject(project.data.id);
      toast.push("Project deleted.", "success");
      navigate("/projects");
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not delete the project", "error");
    } finally {
      setDeleting(false);
    }
  };

  if (project.loading && !project.data) {
    return (
      <div className="flex h-[50vh] items-center justify-center text-sm text-slate-500">
        <Spinner className="mr-2" />
        Loading project…
      </div>
    );
  }

  if (!project.data) {
    return (
      <div className="animate-fade-up">
        <Link to="/projects" className="btn-ghost mb-4 -ml-2 px-2">
          <ArrowLeft className="h-4 w-4" />
          Projects
        </Link>
        <div className="panel border-rose-500/20 p-6">
          <h1 className="text-lg font-semibold text-rose-200">Project not found</h1>
          <p className="mt-2 text-sm text-slate-400">{project.error ?? "This project no longer exists."}</p>
        </div>
      </div>
    );
  }

  const item: Project = project.data;
  const inspection = item.inspection;
  const missing = item.missing_assets ?? [];
  const warnings = Array.isArray(inspection?.warnings) ? (inspection.warnings as string[]) : [];
  const processing = ["uploaded", "extracting", "inspecting"].includes(item.status);
  const hasJobs = (jobs.data?.length ?? 0) > 0;

  return (
    <div className="animate-fade-up">
      <Link to="/projects" className="btn-ghost mb-4 -ml-2 px-2 text-xs">
        <ArrowLeft className="h-3.5 w-3.5" />
        All projects
      </Link>

      <PageHeader
        eyebrow="Project"
        title={item.name}
        description={`${item.original_filename} · uploaded ${formatDate(item.created_at)}`}
        actions={
          <>
            <button type="button" className="btn-secondary" onClick={() => void reinspect()} disabled={inspecting || processing || !item.blend_relative_path}>
              {inspecting ? <Spinner /> : <RefreshCw className="h-4 w-4" />}
              Re-inspect
            </button>
            {item.status === "ready" && (
              <Link to={`/render/new?project=${item.id}`} className="btn-primary">
                <Plus className="h-4 w-4" />
                New render
              </Link>
            )}
            <button type="button" className="btn-ghost px-2.5 text-slate-500 hover:text-rose-300" onClick={() => setDeleteOpen(true)} aria-label="Delete project">
              <Trash2 className="h-4 w-4" />
            </button>
          </>
        }
      />

      <div className="mb-6 flex flex-wrap items-center gap-2">
        <StatusChip status={item.status} kind="project" pulse />
        <span className="chip border-white/10 bg-white/[0.03] text-slate-400">{item.kind.toUpperCase()}</span>
        <span className="chip border-white/10 bg-white/[0.03] text-slate-400">{formatBytes(item.size_bytes)}</span>
        {item.blend_relative_path && (
          <span className="chip border-white/10 bg-white/[0.03] font-mono text-[10px] text-slate-400">
            {item.blend_relative_path}
          </span>
        )}
        {missing.length > 0 && (
          <span className="chip border-amber-500/25 bg-amber-500/10 text-amber-300">
            <AlertTriangle className="h-3 w-3" />
            {missing.length} missing asset{missing.length === 1 ? "" : "s"}
          </span>
        )}
      </div>

      {processing && (
        <div className="panel mb-6 flex items-center gap-4 p-5">
          <span className="grid h-10 w-10 place-items-center rounded-xl border border-sky-500/20 bg-sky-500/10">
            <Spinner className="h-5 w-5 text-sky-300" />
          </span>
          <div>
            <p className="text-sm font-medium text-slate-200">
              {item.status === "uploaded" ? "Upload received" : item.status === "extracting" ? "Extracting archive" : "Inspecting with Blender"}
            </p>
            <p className="mt-0.5 text-xs text-slate-500">
              This page updates automatically. Validation can take a minute for large projects.
            </p>
          </div>
        </div>
      )}

      {item.status === "needs_blend_selection" && (
        <section className="panel mb-6 border-violet-500/20 p-5">
          <div className="mb-4 flex items-start gap-3">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-violet-500/20 bg-violet-500/10">
              <Layers className="h-4 w-4 text-violet-300" />
            </span>
            <div>
              <h2 className="text-sm font-semibold text-slate-200">Choose the .blend file to render</h2>
              <p className="mt-0.5 text-xs leading-relaxed text-slate-500">
                This archive contains several Blender files. Pick the one that should be rendered; the others stay in the project.
              </p>
            </div>
          </div>
          <div className="space-y-2">
            {(item.blend_candidates ?? []).map((candidate) => (
              <label
                key={candidate}
                className={clsx(
                  "flex cursor-pointer items-center gap-3 rounded-xl border px-4 py-3 transition",
                  selectedBlend === candidate
                    ? "border-violet-400/40 bg-violet-500/[0.08]"
                    : "border-white/[0.06] bg-white/[0.015] hover:border-white/[0.12]",
                )}
              >
                <input
                  type="radio"
                  name="blend-candidate"
                  className="h-4 w-4 accent-violet-400"
                  checked={selectedBlend === candidate}
                  onChange={() => setSelectedBlend(candidate)}
                />
                <FileBox className="h-4 w-4 text-slate-400" />
                <span className="min-w-0 flex-1 truncate font-mono text-xs text-slate-300">{candidate}</span>
              </label>
            ))}
          </div>
          <div className="mt-4 flex justify-end">
            <button type="button" className="btn-primary" onClick={() => void confirmBlend()} disabled={!selectedBlend || selecting}>
              {selecting ? <Spinner /> : <ArrowRight className="h-4 w-4" />}
              Inspect selected file
            </button>
          </div>
        </section>
      )}

      {item.status === "invalid" && (
        <div className="panel mb-6 border-rose-500/20 p-5">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <h2 className="text-sm font-semibold text-rose-200">Blender could not validate this project</h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-400">{item.error ?? "Unknown inspection error"}</p>
              <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
                Fix the file or re-upload it. Rendering stays blocked until inspection succeeds.
              </p>
            </div>
          </div>
        </div>
      )}

      {item.status === "ready" && (
        <>
          <section className="mb-6">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-200">Blender inspection</h2>
              <span className="text-[11px] text-slate-500">Inspected by {valueOf(inspection, "inspected_by_blender")}</span>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <InspectionTile icon={Layers} label="Scene" value={valueOf(inspection, "scene_name")} hint={`${valueOf(inspection, "scene_count")} scene(s)`} />
              <InspectionTile icon={PackageCheck} label="Engine" value={valueOf(inspection, "engine_label")} hint={valueOf(inspection, "engine")} />
              <InspectionTile icon={Video} label="Camera" value={valueOf(inspection, "camera")} hint={`${valueOf(inspection, "objects")} objects`} />
              <InspectionTile
                icon={ImageIcon}
                label="Resolution"
                value={`${valueOf(inspection, "resolution_x")} × ${valueOf(inspection, "resolution_y")}`}
                hint={`${valueOf(inspection, "resolution_percentage")}% · ${valueOf(inspection, "fps")} fps`}
              />
              <InspectionTile
                icon={FileBox}
                label="Frame range"
                value={`${valueOf(inspection, "frame_start")} – ${valueOf(inspection, "frame_end")}`}
                hint={`Current frame ${valueOf(inspection, "frame_current")}`}
              />
              <InspectionTile
                icon={ImageIcon}
                label="Images"
                value={valueOf(inspection, "images")}
                hint={`${valueOf(inspection, "packed_images")} packed · ${valueOf(inspection, "external_images")} external`}
              />
              <InspectionTile icon={Layers} label="Materials" value={valueOf(inspection, "materials")} hint={`${valueOf(inspection, "actions")} actions`} />
              <InspectionTile icon={PackageCheck} label="File Blender" value={valueOf(inspection, "file_blender_version")} hint={`Saved with Blender ${valueOf(inspection, "file_blender_version")}`} />
            </div>
          </section>

          {warnings.length > 0 && (
            <section className="panel mb-6 border-amber-500/20 p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-amber-200">
                <AlertTriangle className="h-4 w-4" />
                Validation warnings
              </h2>
              <ul className="mt-3 space-y-2">
                {warnings.map((warning) => (
                  <li key={warning} className="flex items-start gap-2 text-xs leading-relaxed text-slate-400">
                    <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-amber-400" />
                    {warning}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {missing.length > 0 && (
            <section className="panel mb-6 overflow-hidden border-amber-500/20">
              <div className="border-b border-amber-500/15 bg-amber-500/[0.04] px-5 py-4">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-amber-200">
                  <AlertTriangle className="h-4 w-4" />
                  Missing external assets ({missing.length})
                </h2>
                <p className="mt-1 text-[11px] leading-relaxed text-amber-100/60">
                  Rendering is blocked by default. Fix these paths and re-inspect, or explicitly acknowledge the
                  warning when creating a render job. Missing textures are never silently ignored.
                </p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-left text-xs">
                  <thead className="border-b border-white/[0.05] text-[10px] uppercase tracking-[0.14em] text-slate-600">
                    <tr>
                      <th className="px-5 py-2.5 font-semibold">Type</th>
                      <th className="px-5 py-2.5 font-semibold">Name</th>
                      <th className="px-5 py-2.5 font-semibold">Referenced path</th>
                      <th className="px-5 py-2.5 font-semibold">Resolved path</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-white/[0.04]">
                    {missing.map((asset, index) => (
                      <tr key={`${asset.type}-${index}`}>
                        <td className="px-5 py-3">
                          <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">{asset.type ?? "asset"}</span>
                        </td>
                        <td className="px-5 py-3 text-slate-300">{asset.name ?? "—"}</td>
                        <td className="max-w-[240px] truncate px-5 py-3 font-mono text-[10px] text-slate-500" title={asset.path ?? ""}>
                          {asset.path ?? "—"}
                        </td>
                        <td className="max-w-[280px] truncate px-5 py-3 font-mono text-[10px] text-rose-300/70" title={String(asset.resolved_path ?? "")}>
                          {String(asset.resolved_path ?? "—")}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {inspection && inspection.ok === false && (
            <div className="panel mb-6 border-amber-500/20 p-5 text-xs leading-relaxed text-amber-100/80">
              <p className="font-semibold text-amber-200">Inspection warning</p>
              <p className="mt-1">{String(inspection.warning ?? inspection.error ?? "Blender could not fully inspect this project.")}</p>
            </div>
          )}
        </>
      )}

      <section className="panel overflow-hidden">
        <div className="flex items-center justify-between border-b border-white/[0.06] px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-200">Render jobs</h2>
            <p className="mt-0.5 text-[11px] text-slate-500">Every job created from this project</p>
          </div>
          {item.status === "ready" && (
            <Link to={`/render/new?project=${item.id}`} className="btn-secondary px-3 py-1.5 text-xs">
              <Plus className="h-3.5 w-3.5" />
              New render
            </Link>
          )}
        </div>
        {jobs.data?.length ? (
          <div className="divide-y divide-white/[0.05]">
            {jobs.data.map((job) => (
              <JobRow key={job.id} job={job} />
            ))}
          </div>
        ) : (
          <div className="px-5 py-10">
            <EmptyState
              icon={Video}
              title={hasJobs ? "Jobs could not be loaded" : "No renders yet"}
              description={
                item.status === "ready"
                  ? "Queue a render to see frames, logs and progress here."
                  : "Finish project validation before creating a render job."
              }
              action={
                item.status === "ready" ? (
                  <Link to={`/render/new?project=${item.id}`} className="btn-primary">
                    <Plus className="h-4 w-4" />
                    Create a render job
                  </Link>
                ) : undefined
              }
            />
          </div>
        )}
      </section>

      <div className="mt-6 grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-white/[0.06] bg-white/[0.015] px-4 py-3">
          <p className="text-[10px] uppercase tracking-[0.14em] text-slate-600">Project ID</p>
          <p className="mt-1 truncate font-mono text-[10px] text-slate-400">{item.id}</p>
        </div>
        <div className="rounded-xl border border-white/[0.06] bg-white/[0.015] px-4 py-3">
          <p className="text-[10px] uppercase tracking-[0.14em] text-slate-600">Updated</p>
          <p className="mt-1 text-xs text-slate-400">{formatRelative(item.updated_at)}</p>
        </div>
        <div className="rounded-xl border border-white/[0.06] bg-white/[0.015] px-4 py-3">
          <p className="text-[10px] uppercase tracking-[0.14em] text-slate-600">Status</p>
          <p className={clsx("mt-1 text-xs capitalize", projectStatusMeta[item.status].chip.split(" ").at(-1))}>
            {projectStatusMeta[item.status].label}
          </p>
        </div>
      </div>

      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Delete project?"
        description="This removes the project files, inspection results and local render output. Drive files are untouched."
        footer={
          <>
            <button type="button" className="btn-ghost" onClick={() => setDeleteOpen(false)} disabled={deleting}>
              Cancel
            </button>
            <button type="button" className="btn-danger" onClick={() => void remove()} disabled={deleting}>
              {deleting ? <Spinner /> : <Trash2 className="h-4 w-4" />}
              Delete project
            </button>
          </>
        }
      >
        <div className="rounded-xl border border-rose-500/20 bg-rose-500/[0.05] px-4 py-3 text-xs leading-relaxed text-rose-100/80">
          <p className="font-medium text-rose-200">{item.name}</p>
          <p className="mt-1">
            {item.job_count} render job(s) will also be removed. Files already uploaded to Google Drive are not deleted.
          </p>
        </div>
      </Modal>
    </div>
  );
}
