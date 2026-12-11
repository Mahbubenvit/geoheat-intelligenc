import { Layers } from "lucide-react";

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

function Ramp({ colors, from, to }: { colors: string[]; from: string; to: string }) {
  return (
    <div>
      <div className="h-2 rounded" style={{ background: `linear-gradient(to right, ${colors.join(",")})` }} />
      <div className="mt-0.5 flex justify-between text-[10px] text-slate-500"><span>{from}</span><span>{to}</span></div>
    </div>
  );
}

function Swatch({ color }: { color: string }) {
  return <span className="h-3 w-5 shrink-0 rounded-sm border border-black/10" style={{ background: color }} />;
}

export function Legend({ layer, meta }: { layer: MapLayerId; meta?: UhviRunMeta }) {
  if (layer === "none") return null;
  const breaks = meta?.class_breaks?.length === 4 ? meta.class_breaks : [...UHVI_BREAKS];
  const ranges = classRanges(breaks);
  const method = meta?.classification_method ?? "equal_interval";
  const weighted = Object.entries(meta?.weights ?? { H: 0.4, P: 0.3, G: 0.2, B: 0.1 }).filter(([, w]) => w > 0);
  return (
    <div className="space-y-1.5" aria-label="Legend">
      {layer === "uhvi" && (
        <>
          {UHVI_CLASSES.map((c, i) => (
            <div key={c} className="flex items-center gap-2 text-xs text-slate-700">
              <Swatch color={UHVI_COLORS[c]} /><span className="flex-1">{c}</span>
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
          <Ramp colors={STABILITY_RAMP} from="≤ 50 % · fragile" to="100 % · robust" />
          {!meta?.sensitivity_tested && (
            <p className="text-[10px] text-slate-500">Not tested yet – run a sensitivity analysis.</p>
          )}
        </>
      )}
      {layer === "heat" && <Ramp colors={HEAT_RAMP} from="0 · cooler" to="100 · hotter" />}
      {layer === "vegetation" && <Ramp colors={VEG_RAMP} from="0 · green" to="100 · no vegetation" />}
      {layer === "population" && <Ramp colors={POP_RAMP} from="0" to="10k+ people/km²" />}
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <span className="h-3 w-5 rounded-sm border border-black/10" style={{ background: NO_DATA_COLOR }} />No data
      </div>
    </div>
  );
}

export default function LayerControl(p: Props) {
  return (
    <section className="w-60 rounded-xl border border-slate-200 bg-white/95 p-3 text-sm shadow-sm backdrop-blur" aria-labelledby="layers-h">
      <h2 id="layers-h" className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <Layers className="h-3.5 w-3.5" aria-hidden /> Layers
      </h2>
      <fieldset className="space-y-1">
        <legend className="sr-only">Analysis layer</legend>
        {LAYERS.map((l) => (
          <label key={l.id} className="flex cursor-pointer items-start gap-2 rounded px-1 py-0.5 hover:bg-slate-50">
            <input type="radio" name="layer" className="mt-1 accent-orange-500" checked={p.active === l.id}
              onChange={() => p.onChange(l.id)} />
            <span>
              <span className="block leading-tight text-slate-800">{l.label}</span>
              <span className="block text-[11px] leading-tight text-slate-500">{l.description}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <div className="my-2 border-t border-slate-100" />
      <label className="flex items-center gap-2 px-1 text-slate-800">
        <input type="checkbox" className="accent-sky-700" checked={p.showSatellite} onChange={(e) => p.onToggleSatellite(e.target.checked)} />
        Satellite image <span className="text-[11px] text-slate-500">(2024)</span>
      </label>
      <label className="flex items-center gap-2 px-1 text-slate-800">
        <input type="checkbox" className="accent-green-600" checked={p.showGreenSpaces} onChange={(e) => p.onToggleGreen(e.target.checked)} />
        Green spaces
      </label>
      <label className="flex items-center gap-2 px-1 text-slate-800">
        <input type="checkbox" className="accent-slate-700" checked={p.showCities} onChange={(e) => p.onToggleCities(e.target.checked)} />
        Cities
      </label>
      {p.hasCity && p.active !== "none" && (
        <>
          <div className="my-2 border-t border-slate-100" />
          <Legend layer={p.active} meta={p.uhviMeta} />
        </>
      )}
      {!p.hasCity && <p className="mt-2 text-[11px] text-slate-500">Select a city to load its analysis layers.</p>}
    </section>
  );
}
