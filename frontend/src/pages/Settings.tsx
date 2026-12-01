import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { clsx } from "clsx";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Cloud,
  Copy,
  ExternalLink,
  Folder,
  FolderPlus,
  HardDrive,
  KeyRound,
  Link2,
  RefreshCw,
  Settings as SettingsIcon,
  ShieldCheck,
  Unplug,
} from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useToast } from "../components/Toast";
import { PageHeader, Spinner } from "../components/ui";
import type { DriveStatus } from "../lib/types";

function CopyField({ value, label }: { value: string; label?: string }) {
  const toast = useToast();
  return (
    <div>
      {label && <span className="label">{label}</span>}
      <div className="flex items-center gap-2 rounded-xl border border-white/[0.08] bg-ink-900/80 px-3 py-2">
        <code className="min-w-0 flex-1 truncate font-mono text-[11px] text-slate-300">{value}</code>
        <button
          type="button"
          className="rounded-md p-1.5 text-slate-500 transition hover:bg-white/[0.06] hover:text-slate-200"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(value);
              toast.push("Copied to clipboard.", "success");
            } catch {
              toast.push("Could not access the clipboard.", "error");
            }
          }}
          aria-label="Copy to clipboard"
        >
          <Copy className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}

function DriveBrowser({
  status,
  onChanged,
}: {
  status: DriveStatus;
  onChanged: () => Promise<void>;
}) {
  const toast = useToast();
  const [crumbs, setCrumbs] = useState<Array<{ id: string; name: string }>>([]);
  const [newFolder, setNewFolder] = useState("");
  const [creating, setCreating] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const parentId = crumbs.length ? crumbs[crumbs.length - 1].id : "root";
  const folders = useResource(() => api.driveFolders(parentId), [parentId], {
    enabled: status.connected,
  });

  const selectCurrent = async () => {
    setSelecting(true);
    try {
      await api.driveSelectRoot(parentId);
      toast.push("Renderfarm root folder updated.", "success");
      await onChanged();
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not select this folder", "error");
    } finally {
      setSelecting(false);
    }
  };

  const createFolder = async () => {
    if (!newFolder.trim()) return;
    setCreating(true);
    try {
      await api.driveCreateRoot(newFolder.trim(), parentId);
      toast.push(`Created “${newFolder.trim()}” and set it as the render root.`, "success");
      setNewFolder("");
      await Promise.all([onChanged(), folders.refresh()]);
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not create folder", "error");
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="mt-4 rounded-xl border border-white/[0.07] bg-ink-900/40">
      <div className="flex flex-wrap items-center gap-1 border-b border-white/[0.06] px-3 py-2.5 text-[11px]">
        <button type="button" className="rounded px-1.5 py-1 text-slate-400 transition hover:bg-white/[0.05] hover:text-slate-200" onClick={() => setCrumbs([])}>
          My Drive
        </button>
        {crumbs.map((crumb, index) => (
          <span key={crumb.id} className="flex items-center gap-1">
            <ChevronRight className="h-3 w-3 text-slate-600" />
            <button
              type="button"
              className="max-w-[160px] truncate rounded px-1.5 py-1 text-slate-400 transition hover:bg-white/[0.05] hover:text-slate-200"
              onClick={() => setCrumbs(crumbs.slice(0, index + 1))}
            >
              {crumb.name}
            </button>
          </span>
        ))}
        <button
          type="button"
          className="ml-auto flex items-center gap-1.5 rounded-lg border border-white/[0.08] px-2 py-1.5 text-[10px] text-slate-300 transition hover:border-white/[0.16] hover:bg-white/[0.04] disabled:opacity-50"
          onClick={() => void selectCurrent()}
          disabled={selecting}
        >
          {selecting ? <Spinner className="h-3 w-3" /> : <CheckCircle2 className="h-3 w-3" />}
          Use this folder as root
        </button>
      </div>

      <div className="max-h-64 overflow-y-auto p-2">
        {folders.loading && !folders.data ? (
          <div className="flex items-center justify-center py-8 text-xs text-slate-500">
            <Spinner className="mr-2 h-3.5 w-3.5" />
            Loading folders…
          </div>
        ) : folders.error ? (
          <div className="flex items-start gap-2 px-3 py-4 text-xs text-rose-200">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            {folders.error}
          </div>
        ) : folders.data?.folders.length ? (
          <div className="space-y-0.5">
            {folders.data.folders.map((folder) => (
              <button
                key={folder.id}
                type="button"
                onClick={() => setCrumbs([...crumbs, { id: folder.id, name: folder.name }])}
                className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs text-slate-400 transition hover:bg-white/[0.04] hover:text-slate-200"
              >
                <Folder className="h-4 w-4 shrink-0 text-amber-400/70" />
                <span className="min-w-0 flex-1 truncate">{folder.name}</span>
                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-600" />
              </button>
            ))}
          </div>
        ) : (
          <div className="px-3 py-6 text-center text-xs text-slate-500">
            This folder is empty. Create a subfolder below or use this folder as the render root.
          </div>
        )}
      </div>

      <div className="flex flex-col gap-2 border-t border-white/[0.06] p-3 sm:flex-row">
        <input
          className="input py-2 text-xs"
          placeholder="New folder name"
          value={newFolder}
          maxLength={255}
          onChange={(event) => setNewFolder(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void createFolder();
          }}
        />
        <button type="button" className="btn-secondary shrink-0 px-3 py-2 text-xs" onClick={() => void createFolder()} disabled={!newFolder.trim() || creating}>
          {creating ? <Spinner /> : <FolderPlus className="h-3.5 w-3.5" />}
          Create folder
        </button>
      </div>
      <p className="px-3 pb-3 text-[10px] leading-relaxed text-slate-600">
        Creating a folder selects it as Renderfarm's root. Projects, run folders and the internal{" "}
        <span className="font-mono">_renderfarm</span> folder are created inside it.
      </p>
    </div>
  );
}

export function Settings() {
  const [searchParams, setSearchParams] = useSearchParams();
  const toast = useToast();
  const handledRedirect = useRef(false);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [showLocalAdvanced, setShowLocalAdvanced] = useState(false);

  const status = useResource(api.driveStatus, [], { pollMs: 20000 });
  const system = useResource(api.system, [], { pollMs: 30000 });

  useEffect(() => {
    if (handledRedirect.current) return;
    const result = searchParams.get("drive");
    if (!result) return;
    handledRedirect.current = true;
    if (result === "connected") {
      toast.push(searchParams.get("email") ? `Google Drive connected as ${searchParams.get("email")}.` : "Google Drive connected.", "success");
    } else {
      toast.push(searchParams.get("message") ?? "Google Drive connection failed.", "error");
    }
    const next = new URLSearchParams(searchParams);
    next.delete("drive");
    next.delete("email");
    next.delete("message");
    setSearchParams(next, { replace: true });
    void status.refresh();
    void system.refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const connect = async () => {
    setConnecting(true);
    try {
      const { auth_url } = await api.driveAuthUrl();
      window.location.href = auth_url;
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not start Google OAuth", "error");
      setConnecting(false);
    }
  };

  const disconnect = async () => {
    setDisconnecting(true);
    try {
      await api.driveDisconnect();
      toast.push("Google Drive disconnected.", "success");
      setConfirmDisconnect(false);
      await status.refresh();
      await system.refresh();
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "Could not disconnect Google Drive", "error");
    } finally {
      setDisconnecting(false);
    }
  };

  const drive = status.data;
  const sys = system.data;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Settings"
        title="Workspace configuration"
        description="Connect Google Drive, choose the output root, and inspect the actual Blender and FFmpeg environment."
        actions={
          <button type="button" className="btn-secondary" onClick={() => { void status.refresh(); void system.refresh(); }} disabled={status.loading || system.loading}>
            <RefreshCw className={clsx("h-4 w-4", (status.loading || system.loading) && "animate-spin")} />
            Refresh
          </button>
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.4fr)_minmax(340px,1fr)]">
        <div className="space-y-6">
          <section className="panel overflow-hidden">
            <div className="flex items-start justify-between gap-3 border-b border-white/[0.06] p-5">
              <div className="flex items-center gap-3">
                <span className="grid h-10 w-10 place-items-center rounded-xl border border-amber-500/20 bg-amber-500/10">
                  <Cloud className="h-5 w-5 text-amber-300" />
                </span>
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">Google Drive</h2>
                  <p className="text-[11px] text-slate-500">OAuth for project bundles, frames and final videos</p>
                </div>
              </div>
              <span
                className={clsx(
                  "chip",
                  drive?.connected
                    ? "border-emerald-500/25 bg-emerald-500/10 text-emerald-300"
                    : drive?.configured
                      ? "border-amber-500/25 bg-amber-500/10 text-amber-300"
                      : "border-slate-500/25 bg-slate-500/10 text-slate-400",
                )}
              >
                <span className={clsx("h-1.5 w-1.5 rounded-full", drive?.connected ? "bg-emerald-400" : drive?.configured ? "bg-amber-400" : "bg-slate-500")} />
                {drive?.connected ? "Connected" : drive?.configured ? "Not connected" : "Not configured"}
              </span>
            </div>

            <div className="p-5">
              {status.loading && !drive ? (
                <div className="flex items-center text-sm text-slate-500">
                  <Spinner className="mr-2" />
                  Checking Drive status…
                </div>
              ) : !drive?.configured ? (
                <div>
                  <div className="flex items-start gap-3 rounded-xl border border-amber-500/20 bg-amber-500/[0.05] px-4 py-3">
                    <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                    <div className="text-xs leading-relaxed text-amber-100/75">
                      <p className="font-semibold text-amber-200">Google OAuth credentials are missing</p>
                      <p className="mt-1">
                        Add a Google Cloud OAuth client to the backend <span className="font-mono">.env</span> file and
                        restart Renderfarm. Credentials are never sent to the browser or stored in the frontend.
                      </p>
                    </div>
                  </div>

                  <ol className="mt-5 space-y-4 text-xs leading-relaxed text-slate-400">
                    <li className="flex gap-3">
                      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full border border-white/[0.08] bg-white/[0.03] text-[10px] font-semibold text-slate-300">1</span>
                      <span>
                        In <a href="https://console.cloud.google.com/" target="_blank" rel="noreferrer" className="link">Google Cloud Console</a>, create or select a project and enable the <strong>Google Drive API</strong>.
                      </span>
                    </li>
                    <li className="flex gap-3">
                      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full border border-white/[0.08] bg-white/[0.03] text-[10px] font-semibold text-slate-300">2</span>
                      <span>
                        Configure the OAuth consent screen (External is fine for personal use) and add your Google account as a test user.
                      </span>
                    </li>
                    <li className="flex gap-3">
                      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full border border-white/[0.08] bg-white/[0.03] text-[10px] font-semibold text-slate-300">3</span>
                      <span>
                        Create an <strong>OAuth client ID</strong> of type <strong>Web application</strong> and add this exact authorized redirect URI:
                        <div className="mt-2">
                          <CopyField value={drive?.redirect_uri ?? "http://127.0.0.1:8000/api/drive/oauth/callback"} />
                        </div>
                      </span>
                    </li>
                    <li className="flex gap-3">
                      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full border border-white/[0.08] bg-white/[0.03] text-[10px] font-semibold text-slate-300">4</span>
                      <span>
                        Add these values to <span className="font-mono">.env</span> and restart:
                        <div className="mt-2 space-y-2">
                          <CopyField label="GOOGLE_CLIENT_ID" value="your-client-id.apps.googleusercontent.com" />
                          <CopyField label="GOOGLE_CLIENT_SECRET" value="your-client-secret" />
                        </div>
                      </span>
                    </li>
                  </ol>

                  <div className="mt-4 rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-3 text-[10px] leading-relaxed text-slate-500">
                    Scopes requested by the backend: <span className="font-mono">drive.file</span>,{" "}
                    <span className="font-mono">drive.metadata.readonly</span>, <span className="font-mono">openid</span>,{" "}
                    <span className="font-mono">email</span>. The backend only sees files it creates plus metadata you
                    select. Colab uses its own Google authentication and never receives backend tokens.
                  </div>
                </div>
              ) : drive.connected ? (
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/15 bg-emerald-500/[0.04] px-4 py-3">
                    <div className="flex items-center gap-3">
                      <ShieldCheck className="h-4 w-4 text-emerald-400" />
                      <div>
                        <p className="text-xs font-medium text-emerald-100">{drive.account_email ?? "Google account connected"}</p>
                        <p className="text-[10px] text-emerald-100/50">Encrypted refresh token stored locally</p>
                      </div>
                    </div>
                    <button type="button" className="btn-ghost px-2.5 py-1.5 text-[11px] text-slate-400 hover:text-rose-300" onClick={() => setConfirmDisconnect(true)}>
                      <Unplug className="h-3.5 w-3.5" />
                      Disconnect
                    </button>
                  </div>

                  <div className="mt-4 rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-3">
                    <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Current output root</p>
                    <div className="mt-1.5 flex items-center justify-between gap-3">
                      <p className="truncate text-xs text-slate-300">
                        {drive.root_folder_name ?? "Default “Blender Renders” folder"}
                      </p>
                      {drive.root_folder_url && (
                        <a href={drive.root_folder_url} target="_blank" rel="noreferrer" className="btn-ghost shrink-0 px-2 py-1 text-[10px]">
                          Open
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  </div>

                  <DriveBrowser status={drive} onChanged={async () => { await status.refresh(); await system.refresh(); }} />
                </div>
              ) : (
                <div>
                  <p className="text-xs leading-relaxed text-slate-400">
                    OAuth credentials are configured. Connect your Google account to let Renderfarm create job
                    folders and upload frames. The token is encrypted with a local secret and never exposed to the
                    frontend.
                  </p>
                  <button type="button" className="btn-primary mt-4" onClick={() => void connect()} disabled={connecting}>
                    {connecting ? <Spinner /> : <Cloud className="h-4 w-4" />}
                    {connecting ? "Opening Google…" : "Connect Google Drive"}
                  </button>
                  <p className="mt-2 text-[10px] text-slate-600">
                    Redirect URI: <span className="font-mono">{drive.redirect_uri}</span>
                  </p>
                </div>
              )}

              {status.error && (
                <p className="mt-3 text-[11px] text-rose-300">{status.error}</p>
              )}
            </div>
          </section>

          <section className="panel overflow-hidden">
            <div className="flex items-center justify-between gap-3 border-b border-white/[0.06] p-5">
              <div className="flex items-center gap-3">
                <span className="grid h-10 w-10 place-items-center rounded-xl border border-sky-500/20 bg-sky-500/10">
                  <HardDrive className="h-5 w-5 text-sky-300" />
                </span>
                <div>
                  <h2 className="text-sm font-semibold text-slate-100">Local fallback</h2>
                  <p className="text-[11px] text-slate-500">Optional rendering on this computer</p>
                </div>
              </div>
              <span className={clsx("chip", sys?.providers.find((provider) => provider.id === "local")?.dispatchable ? "border-emerald-500/25 bg-emerald-500/10 text-emerald-300" : "border-slate-500/25 bg-slate-500/10 text-slate-400")}>
                {sys?.providers.find((provider) => provider.id === "local")?.dispatchable ? "Enabled" : "Disabled"}
              </span>
            </div>
            <div className="p-5">
              <p className="text-xs leading-relaxed text-slate-400">
                Local rendering is off by default and never runs unless <span className="font-mono text-slate-300">ENABLE_LOCAL_RENDERING=true</span> is
                set in the backend environment. It is useful for testing and small jobs, not as a free GPU.
              </p>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-3">
                  <p className="text-[10px] uppercase tracking-[0.14em] text-slate-500">Blender</p>
                  <p className="mt-1 text-xs font-medium text-slate-200">{sys?.blender.available ? sys.blender.version : "Not found"}</p>
                  <p className="mt-0.5 truncate font-mono text-[10px] text-slate-600" title={sys?.blender.path ?? ""}>{sys?.blender.path ?? sys?.blender.error ?? "—"}</p>
                </div>
                <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-4 py-3">
                  <p className="text-[10px] uppercase tracking-[0.14em] text-slate-500">FFmpeg</p>
                  <p className="mt-1 text-xs font-medium text-slate-200">{sys?.ffmpeg.available ? sys.ffmpeg.version : "Not found"}</p>
                  <p className="mt-0.5 truncate font-mono text-[10px] text-slate-600" title={sys?.ffmpeg.path ?? ""}>{sys?.ffmpeg.path ?? sys?.ffmpeg.error ?? "—"}</p>
                </div>
              </div>

              <button type="button" className="btn-secondary mt-4 px-3 py-2 text-xs" onClick={() => setShowLocalAdvanced((current) => !current)}>
                <SettingsIcon className="h-3.5 w-3.5" />
                {showLocalAdvanced ? "Hide setup details" : "Show setup details"}
              </button>

              {showLocalAdvanced && (
                <div className="mt-3 space-y-3 rounded-xl border border-white/[0.06] bg-ink-900/40 p-4">
                  <p className="text-[11px] leading-relaxed text-slate-500">
                    Add these to <span className="font-mono">.env</span>, then restart the backend:
                  </p>
                  <CopyField label="Enable local rendering" value="ENABLE_LOCAL_RENDERING=true" />
                  <CopyField label="Blender executable" value={sys?.blender.path ?? "C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe"} />
                  <CopyField label="FFmpeg executable" value={sys?.ffmpeg.path ?? "ffmpeg"} />
                  <p className="text-[10px] leading-relaxed text-slate-600">
                    Blender runs with <span className="font-mono">--factory-startup -Y</span> (auto-execution disabled).
                    This reduces risk but is not an OS-level sandbox. Only render projects you trust.
                  </p>
                </div>
              )}
            </div>
          </section>

          <section className="panel overflow-hidden">
            <div className="border-b border-white/[0.06] p-5">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <Cloud className="h-4 w-4 text-ember-400" />
                Cloud Blender builds
              </h2>
              <p className="mt-0.5 text-[11px] text-slate-500">Official Linux downloads used by generated Colab notebooks</p>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-left text-xs">
                <thead className="border-b border-white/[0.05] text-[10px] uppercase tracking-[0.14em] text-slate-600">
                  <tr>
                    <th className="px-5 py-2.5 font-semibold">Version</th>
                    <th className="px-5 py-2.5 font-semibold">Size</th>
                    <th className="px-5 py-2.5 font-semibold">Download</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.04]">
                  {(sys?.supported_cloud_versions ?? []).map((release) => (
                    <tr key={release.version}>
                      <td className="px-5 py-3 text-slate-300">{release.label}</td>
                      <td className="px-5 py-3 text-slate-500">{release.size_mb} MB</td>
                      <td className="px-5 py-3">
                        <a href={release.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-ember-300">
                          blender.org
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>

        <aside className="space-y-5">
          <section className="panel p-5">
            <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
              <Link2 className="h-4 w-4 text-ember-400" />
              Environment
            </h2>
            <dl className="divide-y divide-white/[0.05]">
              {[
                ["App", sys ? `${sys.app_name} v${sys.app_version}` : "—"],
                ["Mode", sys?.environment ?? "—"],
                ["Database", "Local SQLite"],
                ["Local render", sys?.providers.find((provider) => provider.id === "local")?.dispatchable ? "Enabled" : "Disabled"],
                ["Drive OAuth", sys?.drive.configured ? "Configured" : "Not configured"],
                ["Drive account", sys?.drive.account_email ?? "—"],
              ].map(([label, value]) => (
                <div key={label} className="flex items-start justify-between gap-3 py-2.5">
                  <dt className="text-xs text-slate-500">{label}</dt>
                  <dd className="max-w-[190px] break-words text-right text-xs text-slate-300">{value}</dd>
                </div>
              ))}
            </dl>
          </section>

          <section className="panel p-5">
            <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
              <ShieldCheck className="h-4 w-4 text-emerald-400" />
              Security model
            </h2>
            <ul className="space-y-2 text-[11px] leading-relaxed text-slate-500">
              <li>• OAuth tokens are encrypted at rest and never sent to the frontend.</li>
              <li>• Drive files are created private; Renderfarm never makes them public.</li>
              <li>• ZIP extraction blocks traversal, absolute paths, symlinks and oversized archives.</li>
              <li>• Missing textures and linked libraries block rendering unless explicitly acknowledged.</li>
              <li>• Colab notebooks use their own Google login and never receive backend tokens.</li>
              <li>• Local Blender runs with auto-execution disabled; it is not an OS sandbox.</li>
            </ul>
          </section>

          <section className="panel p-5">
            <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-200">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              Limits
            </h2>
            <dl className="divide-y divide-white/[0.05]">
              {[
                ["Max upload", `${sys?.limits.max_upload_mb ?? 4096} MB`],
                ["Max extracted", `${sys?.limits.max_extracted_mb ?? 16384} MB`],
                ["Max frames / job", String(sys?.limits.max_frames ?? 2000)],
                ["Colab frames / job", String(sys?.limits.colab_max_frames_per_job ?? 2000)],
              ].map(([label, value]) => (
                <div key={label} className="flex items-center justify-between py-2.5 text-xs">
                  <dt className="text-slate-500">{label}</dt>
                  <dd className="text-slate-300">{value}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-3 text-[10px] leading-relaxed text-slate-500">
              Free Colab limits are controlled by Google and can change. Renderfarm treats session limits as guidance,
              not a guarantee.
            </div>
          </section>

          <div className="rounded-2xl border border-rose-500/15 bg-rose-500/[0.03] p-4">
            <p className="text-[11px] font-semibold text-rose-200">Kaggle</p>
            <p className="mt-1 text-[10px] leading-relaxed text-rose-100/50">
              Not implemented because Kaggle's AUP restricts use to ML/data science. There is no hidden toggle.
            </p>
            <Link to="/providers" className="mt-2 inline-flex items-center gap-1 text-[10px] text-rose-300 underline-offset-4 hover:underline">
              Read the policy explanation
              <ChevronRight className="h-3 w-3" />
            </Link>
          </div>
        </aside>
      </div>

      {confirmDisconnect && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={() => setConfirmDisconnect(false)} />
          <div className="relative w-full max-w-md rounded-2xl border border-white/[0.09] bg-ink-850 p-6 shadow-panel">
            <h2 className="text-lg font-semibold text-white">Disconnect Google Drive?</h2>
            <p className="mt-2 text-sm leading-relaxed text-slate-400">
              Renderfarm will stop monitoring Colab jobs and cannot upload new renders until you reconnect. Files
              already in Drive are not deleted.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button type="button" className="btn-ghost" onClick={() => setConfirmDisconnect(false)} disabled={disconnecting}>
                Cancel
              </button>
              <button type="button" className="btn-danger" onClick={() => void disconnect()} disabled={disconnecting}>
                {disconnecting ? <Spinner /> : <Unplug className="h-4 w-4" />}
                Disconnect
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
