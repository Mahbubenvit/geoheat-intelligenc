import { Thermometer } from "lucide-react";

import { MODULES, type ModuleId } from "../lib/layers";

interface Props {
  active: ModuleId;
  onSelect: (id: ModuleId) => void;
  open: boolean;
  onClose: () => void;
}

export default function Sidebar({ active, onSelect, open, onClose }: Props) {
  return (
    <>
      {/* Mobile backdrop */}
      {open && <div className="fixed inset-0 z-30 bg-slate-900/40 lg:hidden" onClick={onClose} aria-hidden />}
      <nav
        aria-label="Modules"
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-slate-900 text-slate-300 transition-transform lg:static lg:w-16 lg:translate-x-0 xl:w-60 ${open ? "translate-x-0" : "-translate-x-full"}`}
      >
        <div className="flex h-14 items-center gap-2 border-b border-white/10 px-4 lg:justify-center lg:px-0 xl:justify-start xl:px-4">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-orange-500 text-white">
            <Thermometer className="h-5 w-5" aria-hidden />
          </span>
          <span className="text-sm font-semibold tracking-tight text-white lg:hidden xl:inline">GeoHeat Intelligence</span>
        </div>
        <ul className="flex-1 space-y-0.5 overflow-y-auto p-2">
          {MODULES.map((m) => {
            const Icon = m.icon;
            const isActive = m.id === active;
            return (
              <li key={m.id}>
                <button
                  onClick={() => {
                    onSelect(m.id);
                    onClose();
                  }}
                  aria-current={isActive ? "page" : undefined}
                  title={m.label}
                  className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm transition-colors lg:justify-center lg:px-0 xl:justify-start xl:px-3 ${
                    isActive ? "bg-white/10 text-white" : "hover:bg-white/5 hover:text-white"
                  }`}
                >
                  <Icon className={`h-4.5 w-4.5 shrink-0 ${isActive ? "text-orange-400" : ""}`} aria-hidden />
                  <span className="flex-1 lg:hidden xl:inline">{m.label}</span>
                  {m.plannedStage && (
                    <span className="rounded bg-white/5 px-1.5 text-[10px] text-slate-500 lg:hidden xl:inline">S{m.plannedStage}</span>
                  )}
                </button>
              </li>
            );
          })}
        </ul>
        <p className="border-t border-white/10 p-3 text-[10px] leading-snug text-slate-500 lg:hidden xl:block">
          Map data © OpenStreetMap contributors · Cities: Natural Earth
        </p>
      </nav>
    </>
  );
}
