import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { clsx } from "clsx";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Cloud,
  Cpu,
  ExternalLink,
  Gauge,
  HardDrive,
  Info,
  RefreshCw,
  Settings,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";
import { useToast } from "../components/Toast";
import { PageHeader, Spinner } from "../components/ui";
import type { Provider } from "../lib/types";

function ProviderCard({
  provider,
  driveConnected,
  onProbe,
  probing,
}: {
  provider: Provider;
  driveConnected: boolean;
  onProbe?: () => void;
  probing?: boolean;
}) {
  const isKaggle = provider.id === "kaggle";
  const isColab = provider.id === "colab";
  const isLocal = provider.id === "local";
  const statusTone = isKaggle
    ? "border-rose-500/25 bg-rose-500/10 text-rose-300"
    : provider.dispatchable
      ? "border-emerald-500/25 bg-emerald-500/10 text-emerald-300"
      : "border-slate-500/25 bg-slate-500/10 text-slate-400";

  return (
    <article
      className={clsx(
        "panel flex flex-col overflow-hidden",
        isKaggle ? "border-rose-500/20" : provider.dispatchable ? "" : "border-white/[0.06]",
      )}
    >
      <div className="border-b border-white/[0.06] p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <span
              className={clsx(
                "grid h-11 w-11 place-items-center rounded-2xl border",
                isColab
                  ? "border-amber-500/20 bg-amber-500/10 text-amber-300"
                  : isLocal
                    ? "border-sky-500/20 bg-sky-500/10 text-sky-300"
                    : "border-rose-500/20 bg-rose-500/10 text-rose-300",
              )}
            >
              {isColab ? <Cloud className="h-5 w-5" /> : isLocal ? <HardDrive className="h-5 w-5" /> : <Ban className="h-5 w-5" />}
            </span>
            <div>
              <h2 className="text-base font-semibold text-slate-100">{provider.name}</h2>
              <p className="text-[11px] uppercase tracking-[0.14em] text-slate-500">
                {isColab ? "Free cloud GPU" : isLocal ? "Opt-in fallback" : "Not available by policy"}
              </p>
            </div>
          </div>
          <span className={clsx("chip", statusTone)}>
            <span
              className={clsx(
                "h-1.5 w-1.5 rounded-full",
                isKaggle ? "bg-rose-400" : provider.dispatchable ? "bg-emerald-400" : "bg-slate-500",
              )}
            />
            {isKaggle ? "Blocked" : provider.dispatchable ? "Available" : "Unavailable"}
          </span>
        </div>

        <div className="mt-4 flex flex-wrap gap-1.5">
          <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">
            <Gauge className="h-3 w-3" />
            {provider.gpu_label}
          </span>
          {provider.requires_drive && (
            <span className="chip border-white/10 bg-white/[0.03] text-[10px] text-slate-400">Drive required</span>
          )}
          {provider.gpu_verified && (
            <span className="chip border-emerald-500/25 bg-emerald-500/10 text-[10px] text-emerald-300">
              <CheckCircle2 className="h-3 w-3" />
              GPU verified
            </span>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-4 p-5">
        {isKaggle ? (
          <div className="rounded-xl border border-rose-500/20 bg-rose-500/[0.05] p-4">
            <p className="flex items-center gap-2 text-xs font-semibold text-rose-200">
              <ShieldAlert className="h-4 w-4" />
              Deliberately not implemented
            </p>
            <p className="mt-2 text-xs leading-relaxed text-rose-100/70">
              Kaggle's Acceptable Use Policy (effective June 22, 2025) restricts use to activity related to ML/data
              science and prohibits "server farming". Blender rendering is not ML/data-science work, so this app does
              not dispatch jobs to Kaggle. This is a policy decision, not a missing integration.
            </p>
            <a
              href={provider.docs_url ?? "https://www.kaggle.com/aup"}
              target="_blank"
              rel="noreferrer"
              className="mt-3 inline-flex items-center gap-1 text-[11px] text-rose-300 underline-offset-4 hover:underline"
            >
              Read Kaggle's Acceptable Use Policy
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        ) : (
          <>
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Current capability</p>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                {isColab
                  ? driveConnected
                    ? "Ready to generate a per-job notebook. You still choose the runtime and start it manually."
                    : "Google OAuth is not connected. Connect Drive before creating a Colab job."
                  : provider.dispatchable
                    ? "Local rendering is enabled and Blender was found. The app will start a Blender subprocess."
                    : "Local rendering is disabled. Set ENABLE_LOCAL_RENDERING=true and restart the backend to opt in."}
              </p>
            </div>

            <div>
              <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Limits</p>
              <ul className="mt-2 space-y-1.5">
                {provider.limits.slice(0, 5).map((limit) => (
                  <li key={limit} className="flex items-start gap-2 text-[11px] leading-relaxed text-slate-500">
                    <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-slate-600" />
                    {limit}
                  </li>
                ))}
              </ul>
            </div>

            {provider.limitations.length > 0 && (
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Honest limitations</p>
                <ul className="mt-2 space-y-1.5">
                  {provider.limitations.map((limitation) => (
                    <li key={limitation} className="flex items-start gap-2 text-[11px] leading-relaxed text-amber-100/50">
                      <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0 text-amber-500/70" />
                      {limitation}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {provider.note && (
              <p className="rounded-xl border border-white/[0.06] bg-white/[0.02] px-3.5 py-3 text-[10px] leading-relaxed text-slate-500">
                {provider.note}
              </p>
            )}
          </>
        )}
      </div>

      <div className="flex flex-wrap gap-2 border-t border-white/[0.06] p-4">
        {isColab &&
          (driveConnected ? (
            <Link to="/render/new" className="btn-primary px-3 py-2 text-xs">
              <Sparkles className="h-3.5 w-3.5" />
              Create a Colab job
            </Link>
          ) : (
            <Link to="/settings" className="btn-primary px-3 py-2 text-xs">
              <Settings className="h-3.5 w-3.5" />
              Connect Google Drive
            </Link>
          ))}
        {isColab && (
          <a href={provider.docs_url ?? "https://research.google.com/colaboratory/faq.html"} target="_blank" rel="noreferrer" className="btn-secondary px-3 py-2 text-xs">
            <ExternalLink className="h-3.5 w-3.5" />
            Colab FAQ
          </a>
        )}
        {isLocal && (
          <>
            {provider.dispatchable ? (
              <Link to="/render/new" className="btn-primary px-3 py-2 text-xs">
                <Cpu className="h-3.5 w-3.5" />
                Queue a local render
              </Link>
            ) : (
              <Link to="/settings" className="btn-secondary px-3 py-2 text-xs">
                <Settings className="h-3.5 w-3.5" />
                Setup instructions
              </Link>
            )}
            <button type="button" className="btn-secondary px-3 py-2 text-xs" onClick={onProbe} disabled={probing}>
              {probing ? <Spinner /> : <RefreshCw className="h-3.5 w-3.5" />}
              {probing ? "Probing…" : "Detect GPU"}
            </button>
          </>
        )}
        {isKaggle && (
          <a href={provider.docs_url ?? "https://www.kaggle.com/aup"} target="_blank" rel="noreferrer" className="btn-secondary px-3 py-2 text-xs">
            <ExternalLink className="h-3.5 w-3.5" />
            Read the policy
          </a>
        )}
        {provider.checked_at && (
          <span className="ml-auto self-center text-[10px] text-slate-600">
            Checked {new Date(provider.checked_at).toLocaleString()}
          </span>
        )}
      </div>
    </article>
  );
}

export function Providers() {
  const system = useResource(api.system, [], { pollMs: 30000 });
  const { event } = useLive();
  const toast = useToast();
  const [probing, setProbing] = useState(false);

  useEffect(() => {
    if (event?.type === "system_updated") void system.refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event?.seq]);

  const probe = async () => {
    setProbing(true);
    try {
      const result = await api.probeLocalGpu();
      const probeData = result.probe as {
        ok?: boolean;
        error?: string;
        probe?: { gpu_usable?: boolean; summary?: string; cycles?: { gpu_devices?: Array<{ name?: string }> } };
      };
      const usable = Boolean(probeData.probe?.gpu_usable);
      const device = probeData.probe?.cycles?.gpu_devices?.[0]?.name;
      if (probeData.ok && usable) {
        toast.push(`GPU detected: ${device ?? probeData.probe?.summary ?? "usable GPU"}.`, "success");
      } else {
        toast.push(
          probeData.error ??
            probeData.probe?.summary ??
            "No usable GPU was detected. Cycles CPU rendering still works if allowed.",
          "info",
        );
      }
      await system.refresh();
    } catch (err) {
      toast.push(err instanceof Error ? err.message : "GPU probe failed", "error");
    } finally {
      setProbing(false);
    }
  };

  if (system.loading && !system.data) {
    return (
      <div className="flex h-[50vh] items-center justify-center text-sm text-slate-500">
        <Spinner className="mr-2" />
        Loading provider status…
      </div>
    );
  }

  if (!system.data) {
    return (
      <div className="panel border-rose-500/20 p-6">
        <h2 className="text-lg font-semibold text-rose-200">Provider status could not be loaded</h2>
        <p className="mt-2 text-sm text-slate-400">{system.error ?? "Unknown error"}</p>
        <button type="button" className="btn-secondary mt-4" onClick={() => void system.refresh()}>
          Try again
        </button>
      </div>
    );
  }

  const driveConnected = system.data.drive.connected;

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Providers"
        title="Where renders can run"
        description="Renderfarm only shows capability it can actually verify. A GPU seen in a previous Colab session is never treated as a promise for the next one."
        actions={
          <button type="button" className="btn-secondary" onClick={() => void system.refresh()} disabled={system.loading}>
            <RefreshCw className={clsx("h-4 w-4", system.loading && "animate-spin")} />
            Refresh status
          </button>
        }
      />

      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="panel p-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Backend</p>
          <p className="mt-2 text-sm font-medium text-slate-200">{system.data.environment}</p>
          <p className="mt-0.5 text-[10px] text-slate-600">v{system.data.app_version}</p>
        </div>
        <div className="panel p-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Blender</p>
          <p className="mt-2 truncate text-sm font-medium text-slate-200">
            {system.data.blender.available ? system.data.blender.version : "Not found"}
          </p>
          <p className="mt-0.5 truncate text-[10px] text-slate-600" title={system.data.blender.path ?? ""}>
            {system.data.blender.path ?? system.data.blender.error ?? "—"}
          </p>
        </div>
        <div className="panel p-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">FFmpeg</p>
          <p className="mt-2 text-sm font-medium text-slate-200">
            {system.data.ffmpeg.available ? system.data.ffmpeg.version : "Not found"}
          </p>
          <p className="mt-0.5 text-[10px] text-slate-600">{system.data.ffmpeg.available ? "MP4 assembly ready" : "MP4 assembly unavailable"}</p>
        </div>
        <div className="panel p-4">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">Google Drive</p>
          <p className="mt-2 text-sm font-medium text-slate-200">{driveConnected ? "Connected" : "Not connected"}</p>
          <p className="mt-0.5 truncate text-[10px] text-slate-600">{system.data.drive.account_email ?? "OAuth not configured"}</p>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-2 xl:grid-cols-3">
        {system.data.providers.map((provider) => (
          <ProviderCard
            key={provider.id}
            provider={provider}
            driveConnected={driveConnected}
            onProbe={provider.id === "local" ? () => void probe() : undefined}
            probing={probing}
          />
        ))}
      </div>

      <div className="mt-8 grid gap-4 lg:grid-cols-2">
        <div className="rounded-2xl border border-white/[0.06] bg-white/[0.015] p-5">
          <p className="flex items-center gap-2 text-xs font-semibold text-slate-300">
            <Info className="h-4 w-4 text-sky-400" />
            How GPU verification works
          </p>
          <ul className="mt-2.5 space-y-2 text-[11px] leading-relaxed text-slate-500">
            <li>• The local GPU probe runs Blender's own device detection on this computer.</li>
            <li>• Colab GPU status is recorded only after the notebook reports what runtime it actually received.</li>
            <li>• A previous Colab GPU never marks a future session as GPU-ready.</li>
            <li>• If no GPU is found, the job can fall back to CPU only when that option is enabled.</li>
          </ul>
        </div>
        <div className="rounded-2xl border border-white/[0.06] bg-white/[0.015] p-5">
          <p className="flex items-center gap-2 text-xs font-semibold text-slate-300">
            <ShieldAlert className="h-4 w-4 text-amber-400" />
            Platform boundaries
          </p>
          <ul className="mt-2.5 space-y-2 text-[11px] leading-relaxed text-slate-500">
            <li>• Colab is launched through the official interactive notebook UI, never automated.</li>
            <li>• Renderfarm does not bypass Colab runtime limits, idle shutdowns or GPU quotas.</li>
            <li>• Kaggle dispatch is omitted because its AUP limits use to ML/data science.</li>
            <li>• Local Blender runs with auto-execution disabled but is not an OS-level sandbox.</li>
          </ul>
        </div>
      </div>
    </div>
  );
}
