import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { clsx } from "clsx";
import {
  Aperture,
  Boxes,
  ChevronRight,
  CircleDot,
  Cloud,
  LayoutDashboard,
  Menu,
  Plus,
  Server,
  Settings,
  X,
} from "lucide-react";
import { api } from "../lib/api";
import { useResource } from "../lib/useResource";
import { useLive } from "../lib/live";

const navigation = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/projects", label: "Projects", icon: Boxes },
  { to: "/jobs", label: "Render jobs", icon: Aperture },
  { to: "/providers", label: "Providers", icon: Cloud },
  { to: "/settings", label: "Settings", icon: Settings },
];

function Brand() {
  return (
    <NavLink to="/" className="group flex items-center gap-3 px-3">
      <span className="relative grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-br from-ember-400 to-ember-600 shadow-glow">
        <Aperture className="h-5 w-5 text-ink-950" strokeWidth={2.4} />
        <span className="absolute inset-0 rounded-xl ring-1 ring-inset ring-white/25" />
      </span>
      <span>
        <span className="block text-[13px] font-bold uppercase tracking-[0.24em] text-white">
          Renderfarm
        </span>
        <span className="block text-[10px] font-medium uppercase tracking-[0.16em] text-slate-500">
          Blender orchestrator
        </span>
      </span>
    </NavLink>
  );
}

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  const { connected } = useLive();
  const { data: system } = useResource(api.system, []);
  const driveConnected = Boolean(system?.drive.connected);

  return (
    <div className="flex h-full flex-col">
      <div className="flex h-[76px] items-center justify-between">
        <Brand />
        {onNavigate && (
          <button
            type="button"
            onClick={onNavigate}
            className="btn-ghost mr-2 px-2 py-2 lg:hidden"
            aria-label="Close navigation"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <div className="px-4">
        <NavLink
          to="/render/new"
          onClick={onNavigate}
          className="group flex items-center justify-between gap-3 rounded-xl border border-ember-500/25 bg-gradient-to-r from-ember-500/15 to-amber-500/[0.04] px-3.5 py-3 text-sm font-semibold text-ember-200 transition hover:border-ember-400/40 hover:from-ember-500/25"
        >
          <span className="flex items-center gap-2.5">
            <Plus className="h-4 w-4" />
            New render
          </span>
          <ChevronRight className="h-4 w-4 opacity-50 transition group-hover:translate-x-0.5 group-hover:opacity-100" />
        </NavLink>
      </div>

      <nav className="mt-7 flex-1 space-y-1 px-3">
        <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-600">
          Workspace
        </p>
        {navigation.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            onClick={onNavigate}
            className={({ isActive }) =>
              clsx(
                "group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition",
                isActive
                  ? "bg-white/[0.07] text-white"
                  : "text-slate-400 hover:bg-white/[0.035] hover:text-slate-200",
              )
            }
          >
            {({ isActive }) => (
              <>
                <item.icon
                  className={clsx(
                    "h-[18px] w-[18px] transition",
                    isActive ? "text-ember-400" : "text-slate-500 group-hover:text-slate-300",
                  )}
                />
                {item.label}
                {isActive && <span className="ml-auto h-1.5 w-1.5 rounded-full bg-ember-400" />}
              </>
            )}
          </NavLink>
        ))}
      </nav>

      <div className="space-y-3 px-4 pb-5">
        <div className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-3.5">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-2 text-[11px] font-medium text-slate-400">
              <CircleDot className={clsx("h-3 w-3", connected ? "text-emerald-400" : "text-amber-400")} />
              {connected ? "Live updates" : "Reconnecting"}
            </span>
            <span
              className={clsx(
                "h-1.5 w-1.5 rounded-full",
                connected ? "bg-emerald-400" : "animate-pulse bg-amber-400",
              )}
            />
          </div>
          <div className="mt-2.5 h-px bg-white/[0.05]" />
          <div className="mt-2.5 flex items-center justify-between text-[11px]">
            <span className="text-slate-500">Google Drive</span>
            <span className={driveConnected ? "text-emerald-300" : "text-slate-500"}>
              {driveConnected ? "Connected" : "Not connected"}
            </span>
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11px]">
            <span className="text-slate-500">Blender</span>
            <span className={system?.blender.available ? "text-slate-300" : "text-slate-600"}>
              {system?.blender.available ? system.blender.version : "Not found"}
            </span>
          </div>
        </div>
        <div className="flex items-center justify-between px-1 text-[10px] text-slate-600">
          <span className="flex items-center gap-1.5">
            <Server className="h-3 w-3" />
            v{system?.app_version ?? "1.0.0"}
          </span>
          <a href="/docs" target="_blank" rel="noreferrer" className="transition hover:text-slate-400">
            API docs ↗
          </a>
        </div>
      </div>
    </div>
  );
}

export function Layout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const location = useLocation();
  const pageLabel =
    navigation.find((item) =>
      item.end ? location.pathname === item.to : location.pathname.startsWith(item.to),
    )?.label ?? (location.pathname.startsWith("/render") ? "New render" : "Workspace");

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[248px_minmax(0,1fr)]">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[248px] border-r border-white/[0.06] bg-ink-900/70 backdrop-blur-xl lg:block">
        <SidebarContent />
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-black/70 backdrop-blur-sm" onClick={() => setMobileOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-[280px] border-r border-white/[0.08] bg-ink-900 shadow-panel animate-fade-up">
            <SidebarContent onNavigate={() => setMobileOpen(false)} />
          </aside>
        </div>
      )}

      <div className="lg:col-start-2">
        <header className="sticky top-0 z-20 flex h-[60px] items-center justify-between border-b border-white/[0.05] bg-ink-950/80 px-4 backdrop-blur-xl sm:px-6 lg:px-10">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="btn-ghost px-2 py-2 lg:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <span className="hidden sm:inline">Workspace</span>
              <ChevronRight className="hidden h-3 w-3 sm:inline" />
              <span className="font-medium text-slate-300">{pageLabel}</span>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <a
              href="https://colab.research.google.com/"
              target="_blank"
              rel="noreferrer"
              className="hidden items-center gap-1.5 text-xs text-slate-500 transition hover:text-slate-300 sm:flex"
            >
              Colab ↗
            </a>
            <span className="hidden h-3 w-px bg-white/10 sm:block" />
            <NavLink
              to="/render/new"
              className="flex items-center gap-1.5 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-white/[0.15] hover:bg-white/[0.06]"
            >
              <Plus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">New render</span>
            </NavLink>
          </div>
        </header>

        <main className="mx-auto w-full max-w-[1440px] px-4 py-7 sm:px-6 lg:px-10 lg:py-9">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
