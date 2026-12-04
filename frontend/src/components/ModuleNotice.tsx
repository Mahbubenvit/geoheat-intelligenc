import { Hammer, X } from "lucide-react";

import type { ModuleInfo } from "../lib/layers";

/** Honest placeholder for modules whose workspace is built in a later stage. */
export default function ModuleNotice({ module, onClose }: { module: ModuleInfo; onClose: () => void }) {
  const Icon = module.icon;
  return (
    <div role="status" className="max-w-md rounded-xl border border-slate-200 bg-white/95 p-4 shadow-sm backdrop-blur">
      <div className="flex items-start gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-orange-50 text-orange-600">
          <Icon className="h-5 w-5" aria-hidden />
        </span>
        <div className="flex-1">
          <h2 className="font-semibold text-slate-900">{module.label}</h2>
          <p className="mt-0.5 flex items-center gap-1 text-xs font-medium text-slate-500">
            <Hammer className="h-3.5 w-3.5" aria-hidden /> Planned for Stage {module.plannedStage}
          </p>
          <p className="mt-2 text-sm text-slate-600">{module.plannedSummary}</p>
        </div>
        <button onClick={onClose} aria-label="Dismiss" className="rounded p-1 text-slate-400 hover:bg-slate-100">
          <X className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}
