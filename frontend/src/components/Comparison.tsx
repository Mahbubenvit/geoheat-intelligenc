import { AlertTriangle, Loader2, X } from "lucide-react";
import { Bar, BarChart, Cell, LabelList, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { useCompare } from "../api/hooks";
import type { CitySearchHit, CityStatistics } from "../api/types";
import { fmtCompact, fmtDate, fmtNumber, NO_DATA } from "../lib/format";
import ChartCard, { EmptyChart } from "./charts/ChartCard";
import CitySearch from "./CitySearch";
import SampleBadge from "./SampleBadge";

interface Props {
  ids: number[];
  onChange: (ids: number[]) => void;
}

type Getter = (c: CityStatistics) => { value: number | null; note?: string };

interface Metric {
  key: string;
  title: string;
  unit: string;
  digits: number;
  color: string;
  get: Getter;
  footnote: string;
}

const METRICS: Metric[] = [
  {
    key: "lst", title: "Mean daytime land surface temperature", unit: "°C", digits: 1, color: "#D55E00",
    get: (c) => ({ value: c.heat?.day?.mean_lst_c ?? null, note: c.heat?.day ? fmtDate(c.heat.day.observation_date) : undefined }),
    footnote: "Satellite surface temperature on the date shown under each city. Different dates and weather make this an indication, not a ranking.",
  },
  {
    key: "anomaly", title: "Surface heat vs. the city's own green areas", unit: "°C", digits: 1, color: "#D55E00",
    get: (c) => ({ value: c.heat?.day?.anomaly_c ?? null }),
    footnote: "Mean LST minus the median LST of densely vegetated pixels in the same scene – less sensitive to the date than the absolute LST.",
  },
  {
    key: "veg", title: "Vegetated share of land", unit: "%", digits: 0, color: "#1a9850",
    get: (c) => ({ value: c.vegetation?.vegetation_percentage ?? null, note: c.vegetation ? fmtDate(c.vegetation.observation_date) : undefined }),
    footnote: "Share of clear land pixels with NDVI ≥ 0.3 (Sentinel-2).",
  },
  {
    key: "hotspot", title: "Hotspot area", unit: "km²", digits: 1, color: "#D55E00",
    get: (c) => ({ value: c.heat?.day?.hotspot_area_km2 ?? null }),
    footnote: "Area hotter than the city's mean + 1σ. The threshold is relative to each city, so larger cities have larger areas.",
  },
  {
    key: "green", title: "Mapped green space (OSM)", unit: "km²", digits: 1, color: "#1a9850",
    get: (c) => ({ value: c.green_space?.total_area_km2 ?? null }),
    footnote: "Total area of OpenStreetMap parks, forests, meadows etc. inside the boundary; completeness of OSM varies by city.",
  },
  {
    key: "exposed", title: "Residents in High / Very High UHVI cells", unit: "%", digits: 0, color: "#7b3294",
    get: (c) => {
      const p = c.population;
      if (!p?.population_high_or_very_high_uhvi || !p.population_covered_by_uhvi) return { value: null };
      return { value: (p.population_high_or_very_high_uhvi / p.population_covered_by_uhvi) * 100 };
    },
    footnote: "UHVI classes are relative within each city, so this share describes how concentrated exposure is – not which city is more vulnerable.",
  },
];

function MetricChart({ metric, cities }: { metric: Metric; cities: CityStatistics[] }) {
  const data = cities.map((c) => {
    const { value, note } = metric.get(c);
    const sample = !!(c.contains_sample_data);
    return { name: c.city_name, value, note, sample, label: value === null ? NO_DATA : fmtNumber(value, metric.digits) };
  });
  const present = data.filter((d) => d.value !== null);
  return (
    <ChartCard title={metric.title} footnote={metric.footnote}
      table={{ columns: ["City", metric.unit, "Date / note"], rows: data.map((d) => [d.name, d.label, `${d.note ?? ""}${d.sample ? " (sample)" : ""}`]) }}>
      {present.length === 0 ? <EmptyChart>No city has this value yet.</EmptyChart> : (
        <div style={{ height: 28 * data.length + 16 }}>
          <ResponsiveContainer>
            <BarChart data={data} layout="vertical" margin={{ top: 0, right: 56, bottom: 0, left: 4 }} barCategoryGap={5}>
              <XAxis type="number" hide domain={[0, "dataMax"]} />
              <YAxis type="category" dataKey="name" width={96} tickLine={false} axisLine={false}
                tick={({ x, y, payload }) => {
                  const row = data.find((d) => d.name === payload.value);
                  return (
                    <text x={x} y={y} dy={3} textAnchor="end" fontSize={11} fill="#334155">
                      {payload.value}{row?.sample ? " *" : ""}
                    </text>
                  );
                }} />
              <Tooltip cursor={{ fill: "#f1f5f9" }} contentStyle={{ fontSize: 12, borderRadius: 8 }}
                formatter={(v, _n, p) => [`${fmtNumber(Number(v), metric.digits)} ${metric.unit}`, (p?.payload as { note?: string }).note ?? metric.title]} />
              <Bar dataKey="value" radius={[0, 4, 4, 0]} isAnimationActive={false}>
                {data.map((d) => <Cell key={d.name} fill={metric.color} fillOpacity={d.sample ? 0.35 : 1} />)}
                <LabelList dataKey="label" position="right" fontSize={10} fill="#334155" />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}

/** City Comparison module: 2–5 cities side by side (GET /api/cities/compare). */
export default function Comparison({ ids, onChange }: Props) {
  const q = useCompare(ids);
  const cities = q.data?.cities ?? [];
  const add = (hit: CitySearchHit) => {
    if (!ids.includes(hit.id) && ids.length < 5) onChange([...ids, hit.id]);
  };
  const anySample = cities.some((c) => c.contains_sample_data);
  return (
    <div className="h-full overflow-y-auto bg-slate-50 p-3" aria-label="City comparison">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-base font-semibold text-slate-900">City comparison</h2>
        {cities.map((c) => (
          <span key={c.city_id} className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white py-0.5 pl-2.5 pr-1 text-sm">
            {c.city_name}
            <button type="button" onClick={() => onChange(ids.filter((i) => i !== c.city_id))} aria-label={`Remove ${c.city_name}`}
              className="rounded-full p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"><X className="h-3.5 w-3.5" /></button>
          </span>
        ))}
        {ids.length < 5 && <div className="w-64"><CitySearch onSelect={add} placeholder="Add a city…" shortcut={false} /></div>}
        {q.isFetching && <Loader2 className="h-4 w-4 animate-spin text-slate-400" />}
      </div>
      {ids.length < 2 ? (
        <p className="rounded-lg bg-white p-4 text-sm text-slate-600">Add two to five cities to compare them. Each value shows its own date and source; cities without processed data show “No data”.</p>
      ) : q.error ? (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-800">{q.error.message}</p>
      ) : (
        <>
          {anySample && (
            <p className="mb-3 flex items-center gap-2 text-xs text-amber-900"><SampleBadge /> * = city uses sample (synthetic) data – shown faded, not comparable to real measurements.</p>
          )}
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2 2xl:grid-cols-3">
            {METRICS.map((m) => <MetricChart key={m.key} metric={m} cities={cities} />)}
          </div>
          <div className="mt-3 rounded-xl border border-slate-200 bg-white p-3 text-xs text-slate-600">
            <p className="mb-1 flex items-center gap-1.5 font-medium text-slate-800"><AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> Reading these charts</p>
            <ul className="list-disc space-y-0.5 pl-5">
              <li>The UHVI itself is <b>not</b> compared: its scores are scaled within each city, so a “Very High” in one city is not the same level as in another.</li>
              <li>Land surface temperature depends on the date, time and weather of each scene – compare cities observed in the same season.</li>
              <li>Population totals: {cities.map((c) => `${c.city_name} ${c.population?.population_in_grid ? fmtCompact(c.population.population_in_grid) : NO_DATA}`).join(" · ")} (gridded).</li>
            </ul>
          </div>
        </>
      )}
    </div>
  );
}
