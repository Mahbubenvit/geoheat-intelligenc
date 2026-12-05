import { CalendarSearch } from "lucide-react";
import { useState } from "react";

import { useCityHeat, useCityVegetation } from "../api/hooks";
import type { TemperatureStat, VegetationStat } from "../api/types";
import { fmtDate, fmtNdvi, fmtNumber, fmtPercent, fmtTemp } from "../lib/format";
import SampleBadge from "./SampleBadge";

/** Real measurements hide synthetic ones, so the two are never listed together. */
function preferReal<T extends { is_sample: boolean }>(rows: T[]): T[] {
  const real = rows.filter((r) => !r.is_sample);
  return real.length ? real : rows;
}

function source(p: TemperatureStat["provenance"]) {
  return `${p.satellite} ${p.sensor} · ${fmtNumber(p.spatial_resolution_m)} m`;
}

function Values({ title, sample, note, rows }: { title: string; sample: boolean; note: string; rows: [string, string][] }) {
  return (
    <div className="mt-2" data-testid="date-values">
      <p className="flex items-center justify-between text-sm font-medium text-slate-700">{title} {sample && <SampleBadge />}</p>
      <dl>
        {rows.map(([label, value]) => (
          <div key={label} className="flex items-baseline justify-between gap-3 py-0.5 text-sm">
            <dt className="text-slate-500">{label}</dt>
            <dd className={`text-right tabular-nums ${value === "No data" ? "text-slate-300" : "font-medium text-slate-900"}`}>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-[11px] text-slate-400">{note}</p>
    </div>
  );
}

const temperature = (t: TemperatureStat) => (
  <Values
    key={`t${t.id}`}
    title={`${t.time_of_day === "day" ? "Day" : "Night"} surface temperature`}
    sample={t.is_sample}
    note={source(t.provenance)}
    rows={[
      ["Mean", fmtTemp(t.mean_lst_c)],
      ["Range", t.min_lst_c == null ? "No data" : `${fmtTemp(t.min_lst_c)} – ${fmtTemp(t.max_lst_c)}`],
      ["Usable pixels", fmtPercent(t.valid_pixel_fraction == null ? null : t.valid_pixel_fraction * 100)],
    ]}
  />
);

const vegetation = (v: VegetationStat) => (
  <Values
    key={`v${v.id}`}
    title="Vegetation"
    sample={v.is_sample}
    note={source(v.provenance)}
    rows={[
      ["Mean NDVI", fmtNdvi(v.mean_ndvi)],
      [`Vegetated (NDVI ≥ ${v.ndvi_vegetation_threshold})`, fmtPercent(v.vegetation_percentage)],
      ["Usable pixels", fmtPercent(v.valid_pixel_fraction == null ? null : v.valid_pixel_fraction * 100)],
    ]}
  />
);

/** Pick any satellite date already processed for the city and read that day's values.
 * Read-only and open to everyone: it never downloads or recomputes anything. */
export default function DateBrowser({ cityId }: { cityId: number }) {
  const heatQuery = useCityHeat(cityId);
  const vegQuery = useCityVegetation(cityId);
  const [chosen, setChosen] = useState<string | null>(null);

  const heat = preferReal(heatQuery.data?.items ?? []);
  const veg = preferReal(vegQuery.data?.items ?? []);
  const dates = [...new Set([...heat, ...veg].map((r) => r.observation_date))].sort().reverse();
  const date = chosen && dates.includes(chosen) ? chosen : dates[0];

  const kinds = (d: string) =>
    [
      heat.some((t) => t.observation_date === d && t.time_of_day === "day") && "day temp.",
      heat.some((t) => t.observation_date === d && t.time_of_day === "night") && "night temp.",
      veg.some((v) => v.observation_date === d) && "vegetation",
    ].filter(Boolean).join(", ");

  const dayHeat = heat.filter((t) => t.observation_date === date);
  const dayVeg = veg.filter((v) => v.observation_date === date);
  const loading = heatQuery.isLoading || vegQuery.isLoading;
  const failed = heatQuery.isError || vegQuery.isError;

  return (
    <section className="border-t border-slate-100 py-3" aria-labelledby="dates-h">
      <h3 id="dates-h" className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <CalendarSearch className="h-3.5 w-3.5" aria-hidden /> Browse by date
      </h3>
      {loading ? <p className="text-sm text-slate-400">Loading dates…</p>
        : failed && !date ? <p className="text-sm text-slate-400">Dates could not be loaded.</p>
        : !date ? <p className="text-sm text-slate-400">No processed satellite dates yet.</p>
        : (
          <>
            <select
              aria-label="Satellite date"
              value={date}
              onChange={(e) => setChosen(e.target.value)}
              className="w-full rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900"
            >
              {dates.map((d) => <option key={d} value={d}>{fmtDate(d)} · {kinds(d)}</option>)}
            </select>
            {dayHeat.map(temperature)}
            {dayHeat.length === 0 && <p className="mt-2 text-sm text-slate-400">Surface temperature: no data for this date.</p>}
            {dayVeg.map(vegetation)}
            {dayVeg.length === 0 && <p className="mt-2 text-sm text-slate-400">Vegetation: no data for this date.</p>}
            {failed && <p className="mt-1 text-xs text-slate-400">Some values could not be loaded.</p>}
          </>
        )}
    </section>
  );
}
