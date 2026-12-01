import { Link } from "react-router-dom";
import { Compass, Home, Plus } from "lucide-react";
import { PageHeader } from "../components/ui";

export function NotFound() {
  return (
    <div className="animate-fade-up">
      <PageHeader eyebrow="404" title="This page does not exist" description="The link may be stale, or the workspace moved." />
      <div className="panel flex flex-col items-center px-6 py-16 text-center">
        <span className="grid h-12 w-12 place-items-center rounded-2xl border border-white/[0.08] bg-white/[0.03]">
          <Compass className="h-5 w-5 text-slate-400" />
        </span>
        <h2 className="mt-4 text-base font-semibold text-slate-200">Nothing rendered here</h2>
        <p className="mt-1.5 max-w-sm text-sm leading-relaxed text-slate-500">
          Head back to the overview or start a new render job.
        </p>
        <div className="mt-5 flex gap-2">
          <Link to="/" className="btn-secondary">
            <Home className="h-4 w-4" />
            Overview
          </Link>
          <Link to="/render/new" className="btn-primary">
            <Plus className="h-4 w-4" />
            New render
          </Link>
        </div>
      </div>
    </div>
  );
}
