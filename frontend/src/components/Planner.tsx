import { FileDown, Info, Loader2, MapPin } from "lucide-react";
import { useState } from "react";

import { api, ApiError } from "../api/client";
import { usePriorityZones } from "../api/hooks";
import type { ReportOut, ZoneProps } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { downloadReport } from "../lib/download";
import { COMPONENT_COLORS, COMPONENT_NAMES, fmtDate, fmtNumber, fmtPercent, NO_DATA } from "../lib/format";
import SampleBadge from "./SampleBadge";

const SHARES = [5, 10, 15, 20];
const num = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? NO_DATA : fmtNumber(v, d));

function ZoneCard({ z, onShow }: { z: ZoneProps; onShow?: () => void }) {
  const shares = Object.entries(z.driver_shares).sort((a, b) => b[1] - a[1]);
  return (
    <article className="rounded-xl border border-slate-200 bg-white p-3" aria-labelledby={`zone-${z.rank}`}>
      <div className="mb-1 flex items-start justify-between gap-2">
        <h3 id={`zone-${z.rank}`} className="text-sm font-semibold text-slate-900">
          Zone {z.rank}
          <span className="ml-2 font-normal text-slate-600">{num(z.area_km2, 2)} km² · {num(z.population, 0)} residents</span>
        </h3>
        {onShow && (
          <button type="button" onClick={onShow} aria-label={`Show zone ${z.rank} on the map`}
            className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-xs text-slate-600 hover:bg-slate-100">
            <MapPin className="h-3.5 w-3.5" /> Map
          </button>
        )}
      </div>
      <dl className="mb-2 grid grid-cols-4 gap-2 text-xs">
        {[["Mean UHVI", num(z.mean_uhvi)], ["Surface °C", num(z.mean_lst_c)], ["NDVI", num(z.mean_ndvi, 2)],
          ["Built-up", z.mean_builtup_pct === null ? NO_DATA : fmtPercent(z.mean_builtup_pct)]].map(([k, v]) => (
          <div key={k}><dt className="text-slate-500">{k}</dt><dd className="font-medium tabular-nums text-slate-900">{v}</dd></div>
        ))}
      </dl>
      {/* Share of the index per component: stacked bar with labels, so identity is not colour-only. */}
      <div className="mb-1 flex h-2 overflow-hidden rounded" aria-hidden>
        {shares.map(([k, v]) => <span key={k} style={{ width: `${v * 100}%`, background: COMPONENT_COLORS[k] }} className="border-r border-white last:border-0" />)}
      </div>
      <p className="mb-2 text-[11px] text-slate-600">
        Driven by <b>{z.driver_name?.toLowerCase() ?? NO_DATA}</b> · {shares.map(([k, v]) => `${COMPONENT_NAMES[k]?.toLowerCase()} ${Math.round(v * 100)} %`).join(", ")}
      </p>
      <ul className="space-y-1 text-xs text-slate-700">
        {z.measures.map((m) => (
          <li key={m.title} className="flex gap-2">
            <span className="mt-1 h-2 w-2 shrink-0 rounded-sm" style={{ background: COMPONENT_COLORS[m.driver] }} aria-hidden />
            <span><b className="text-slate-900">{m.title}</b> – {m.detail}</span>
          </li>
        ))}
      </ul>
    </article>
  );
}

/** Climate Action Planner: ranked priority zones with typical measures. */
export default function Planner({ cityId, cityName, onShowOnMap, onRequestLogin }: {
  cityId: number; cityName?: string; onShowOnMap?: (z: ZoneProps) => void; onRequestLogin: () => void;
}) {
  const [share, setShare] = useState(10);
  const q = usePriorityZones(cityId, share);
  const { user } = useAuth();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const meta = q.data?.metadata;
  const zones = q.data?.features ?? [];

  const plan = async () => {
    if (!user) return onRequestLogin();
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<ReportOut>("/api/reports/generate", { city_id: cityId, report_type: "action_plan" });
      await downloadReport(r);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not create the action plan");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="h-full overflow-y-auto bg-slate-50 p-3" aria-label="Climate Action Planner">
      <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-base font-semibold text-slate-900">Climate Action Planner{cityName ? ` · ${cityName}` : ""}</h2>
        {meta?.run?.is_sample && <SampleBadge />}
        <label className="flex items-center gap-1.5 text-xs text-slate-600">Zones from the top
          <select value={share} onChange={(e) => setShare(Number(e.target.value))} aria-label="Share of most vulnerable cells"
            className="rounded border border-slate-200 bg-white px-1 py-0.5 text-xs">
            {SHARES.map((s) => <option key={s} value={s}>{s} %</option>)}
          </select>
          of cells
        </label>
        {q.isFetching && <Loader2 className="h-4 w-4 animate-spin text-slate-400" />}
        <div className="ml-auto flex gap-2">
          <a href={`/api/cities/${cityId}/export?format=geojson&layer=zones`} download
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-800 hover:bg-slate-50">
            <FileDown className="h-3.5 w-3.5" /> Zones (GeoJSON)
          </a>
          <button type="button" onClick={plan} disabled={busy || zones.length === 0}
            className="inline-flex items-center gap-1 rounded-lg bg-orange-600 px-2.5 py-1 text-xs text-white hover:bg-orange-700 disabled:opacity-50">
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileDown className="h-3.5 w-3.5" />} Action plan (PDF)
          </button>
        </div>
      </div>
      {error && <p role="alert" className="mb-2 text-xs text-red-700">{error}</p>}
      {q.error && <p role="alert" className="rounded bg-red-50 p-2 text-sm text-red-800">{q.error.message}</p>}
      {meta && (
        meta.run === null ? (
          <p className="rounded-lg bg-white p-3 text-sm text-slate-600">No vulnerability index for this city yet – run the heat analysis first.</p>
        ) : (
          <p className="mb-3 text-xs text-slate-600">
            {meta.zones_total} zone{meta.zones_total === 1 ? "" : "s"} of contiguous cells with UHVI ≥ {num(meta.uhvi_threshold)}
            {meta.population_in_zones != null && <> · {fmtNumber(meta.population_in_zones)} residents on {num(meta.area_in_zones_km2)} km²</>}
            {" "}· ranked by vulnerability-weighted residents · run {meta.run.model_version}, {fmtDate(meta.run.analysis_date)}.
            {zones.length < meta.zones_total && ` Showing the top ${zones.length}.`}
          </p>
        )
      )}
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        {zones.map((f) => <ZoneCard key={f.id} z={f.properties} onShow={onShowOnMap ? () => onShowOnMap(f.properties) : undefined} />)}
      </div>
      {meta && meta.run && (
        <div className="mt-3 flex gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <p>{meta.caveat}</p>
            <p className="mt-1 text-slate-500">Sources for the measures: {Object.values(meta.references).join(" · ")}.</p>
          </div>
        </div>
      )}
    </div>
  );
}
