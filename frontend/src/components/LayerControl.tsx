import { Building2, Info, Satellite, Trees } from "lucide-react";
import { useState } from "react";

import type { UhviRunMeta } from "../api/types";
import {
  classRanges, COMPONENT_COLORS, COMPONENT_NAMES, HEAT_RAMP, METHOD_LABELS, NO_DATA_COLOR, POP_RAMP, STABILITY_RAMP,
  UHVI_BREAKS, UHVI_CLASSES, UHVI_COLORS, VEG_RAMP,
} from "../lib/format";
import { LAYERS, type MapLayerId } from "../lib/layers";

interface Props {
  active: MapLayerId;
  onChange: (id: MapLayerId) => void;
  showGreenSpaces: boolean;
  onToggleGreen: (v: boolean) => void;
  showCities: boolean;
  onToggleCities: (v: boolean) => void;
  showSatellite: boolean;
  onToggleSatellite: (v: boolean) => void;
  hasCity: boolean;
  /** Metadata of the displayed UHVI run (method, breaks, weights). */
  uhviMeta?: UhviRunMeta;
}

function Ramp({ colors, from, to, inline }: { colors: string[]; from: string; to: string; inline?: boolean }) {
  return (
    <div className={inline ? "w-52" : ""}>
      <div className="h-2 rounded" style={{ background: `linear-gradient(to right, ${colors.join(",")})` }} />
      <div className="mt-0.5 flex justify-between text-[10px] text-slate-500"><span>{from}</span><span>{to}</span></div>
    </div>
  );
}

function Swatch({ color }: { color: string }) {
  return <span className="h-3 w-5 shrink-0 rounded-sm border border-black/10" style={{ background: color }} />;
}

export function Legend({ layer, meta, inline = false }: { layer: MapLayerId; meta?: UhviRunMeta; inline?: boolean }) {
  if (layer === "none") return null;
  const breaks = meta?.class_breaks?.length === 4 ? meta.class_breaks : [...UHVI_BREAKS];
  const ranges = classRanges(breaks);
  const method = meta?.classification_method ?? "equal_interval";
  const weighted = Object.entries(meta?.weights ?? { H: 0.4, P: 0.3, G: 0.2, B: 0.1 }).filter(([, w]) => w > 0);
  return (
    <div className={inline ? "flex flex-wrap items-center gap-x-4 gap-y-1" : "space-y-1.5"} aria-label="Legend">
      {layer === "uhvi" && (
        <>
          {UHVI_CLASSES.map((c, i) => (
            <div key={c} className="flex items-center gap-2 text-xs text-slate-700">
              <Swatch color={UHVI_COLORS[c]} /><span className={inline ? "" : "flex-1"}>{c}</span>
              <span className="tabular-nums text-[10px] text-slate-500">{ranges[i]}</span>
            </div>
          ))}
          <p className="text-[10px] text-slate-500">Classes: {METHOD_LABELS[method] ?? method}</p>
        </>
      )}
      {layer === "driver" && weighted.map(([k]) => (
        <div key={k} className="flex items-center gap-2 text-xs text-slate-700">
          <Swatch color={COMPONENT_COLORS[k] ?? NO_DATA_COLOR} />{COMPONENT_NAMES[k] ?? k}
        </div>
      ))}
      {layer === "stability" && (
        <>
          <Ramp inline={inline} colors={STABILITY_RAMP} from="≤ 50 % · fragile" to="100 % · robust" />
          {!meta?.sensitivity_tested && (
            <p className="text-[10px] text-slate-500">Not tested yet – run a sensitivity analysis.</p>
          )}
        </>
      )}
      {layer === "heat" && <Ramp inline={inline} colors={HEAT_RAMP} from="0 · cooler" to="100 · hotter" />}
      {layer === "vegetation" && <Ramp inline={inline} colors={VEG_RAMP} from="0 · green" to="100 · no vegetation" />}
      {layer === "population" && <Ramp inline={inline} colors={POP_RAMP} from="0" to="10k+ people/km²" />}
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <span className="h-3 w-5 rounded-sm border border-black/10" style={{ background: NO_DATA_COLOR }} />No data
      </div>
    </div>
  );
}

function Chip({ active, onClick, icon, label, title, role }: {
  active: boolean; onClick: () => void; icon: React.ReactNode; label: string; title?: string; role?: "radio";
}) {
  return (
    <button type="button" onClick={onClick} title={title} role={role}
      {...(role === "radio" ? { "aria-checked": active } : { "aria-pressed": active })}
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-[13px] transition-colors sm:px-3 sm:text-sm ${
        active ? "border-slate-900 bg-slate-900 text-white" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}>
      <span aria-hidden className="[&>svg]:h-4 [&>svg]:w-4">{icon}</span>{label}
    </button>
  );
}

/** Layer bar below the map: analysis layers, overlays and the legend of the layer shown. */
export default function LayerControl(p: Props) {
  const [legendOpen, setLegendOpen] = useState(false);
  const showLegend = p.hasCity && p.active !== "none";
  const toggles = (
    <>
      <Chip active={p.showSatellite} onClick={() => p.onToggleSatellite(!p.showSatellite)} icon={<Satellite />}
        label="Satellite" title="Satellite image (Sentinel-2, 2024)" />
      <Chip active={p.showGreenSpaces} onClick={() => p.onToggleGreen(!p.showGreenSpaces)} icon={<Trees />}
        label="Green spaces" />
      <Chip active={p.showCities} onClick={() => p.onToggleCities(!p.showCities)} icon={<Building2 />} label="Cities" />
    </>
  );
  return (
    <section aria-label="Map layers" className="shrink-0 border-t border-slate-200 bg-white pb-[env(safe-area-inset-bottom)]">
      <div className="flex items-center gap-1.5 overflow-x-auto px-3 py-2 [scrollbar-width:none]">
        <div role="radiogroup" aria-label="Analysis layer" className="flex items-center gap-1.5">
          {LAYERS.map((l) => {
            const Icon = l.icon;
            return <Chip key={l.id} role="radio" active={p.active === l.id} onClick={() => p.onChange(l.id)}
              icon={<Icon />} label={l.short} title={`${l.label}: ${l.description}`} />;
          })}
        </div>
        <div className="contents md:hidden">
          <span className="mx-1 h-6 w-px shrink-0 bg-slate-200" aria-hidden />
          {toggles}
        </div>
        {showLegend && (
          <button type="button" onClick={() => setLegendOpen((o) => !o)} aria-expanded={legendOpen}
            className="ml-1 inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2 py-1.5 text-sm text-slate-600 hover:bg-slate-50 md:hidden">
            <Info className="h-4 w-4" aria-hidden /> Legend
          </button>
        )}
      </div>
      {/* Tablet / desktop: overlays on the left, legend on the right */}
      <div className="hidden flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-100 px-3 py-1.5 md:flex">
        <div className="flex items-center gap-1.5">{toggles}</div>
        {showLegend && <div className="ml-auto"><Legend layer={p.active} meta={p.uhviMeta} inline /></div>}
        {!p.hasCity && <p className="ml-auto text-[11px] text-slate-500">Select a city to load its analysis layers.</p>}
      </div>
      {/* Phone: legend opens from the "Legend" chip */}
      {showLegend && legendOpen && (
        <div className="border-t border-slate-100 px-3 py-2 md:hidden"><Legend layer={p.active} meta={p.uhviMeta} inline /></div>
      )}
      {!p.hasCity && <p className="border-t border-slate-100 px-3 py-1.5 text-[11px] text-slate-500 md:hidden">Select a city to load its analysis layers.</p>}
    </section>
  );
}
