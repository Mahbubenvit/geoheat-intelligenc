import { Flame, Leaf, ShieldAlert, Thermometer, Users } from "lucide-react";
import type { ReactNode } from "react";

import type { CityStatistics } from "../api/types";
import { classifyUhvi, fmtArea, fmtCompact, fmtDate, fmtNdvi, fmtNumber, fmtTemp, UHVI_COLORS } from "../lib/format";

interface Card {
  label: string;
  value: string;
  sub: string;
  icon: ReactNode;
  accent?: string;
  empty: boolean;
}

function buildCards(s: CityStatistics | undefined): Card[] {
  const day = s?.heat?.day;
  const veg = s?.vegetation;
  const pop = s?.population;
  const vul = s?.vulnerability;
  const uhviClass = classifyUhvi(vul?.mean_uhvi);
  return [
    { label: "Avg. land surface temp.", value: fmtTemp(day?.mean_lst_c), icon: <Thermometer className="h-4 w-4" />,
      sub: day ? `Daytime · ${fmtDate(day.observation_date)}` : "No LST processed", empty: day?.mean_lst_c == null },
    { label: "High heat exposure area", value: fmtArea(day?.hotspot_area_km2), icon: <Flame className="h-4 w-4" />,
      sub: day ? "Surface hotspots" : "No LST processed", empty: day?.hotspot_area_km2 == null },
    { label: "Population exposed", value: fmtCompact(pop?.population_high_or_very_high_uhvi),
      icon: <Users className="h-4 w-4" />,
      sub: pop ? `In High/Very High UHVI · ${pop.source.startsWith("SAMPLE") ? "sample" : pop.source} ${pop.year}` : "No population grid",
      empty: pop?.population_high_or_very_high_uhvi == null },
    { label: "Average NDVI", value: fmtNdvi(veg?.mean_ndvi), icon: <Leaf className="h-4 w-4" />,
      sub: veg ? `${fmtNumber(veg.vegetation_percentage, 0)} % vegetated · ${fmtDate(veg.observation_date)}` : "No NDVI processed",
      empty: veg?.mean_ndvi == null },
    { label: "Heat vulnerability (UHVI)", value: fmtNumber(vul?.mean_uhvi, 1), icon: <ShieldAlert className="h-4 w-4" />,
      sub: vul ? `${uhviClass ?? "No class"} · mean of ${vul.scored_units} units` : "Not computed",
      accent: uhviClass ? UHVI_COLORS[uhviClass] : undefined, empty: vul?.mean_uhvi == null },
  ];
}

export default function StatCards({ stats, loading }: { stats: CityStatistics | undefined; loading: boolean }) {
  return (
    <div
      className="grid auto-cols-[minmax(10.5rem,1fr)] grid-flow-col gap-2 overflow-x-auto sm:grid-flow-row sm:grid-cols-3 xl:grid-cols-5"
      aria-busy={loading}
    >
      {buildCards(stats).map((c) => (
        <div
          key={c.label}
          data-testid="stat-card"
          className="relative overflow-hidden rounded-xl border border-slate-200 bg-white/95 px-3 py-2.5 shadow-sm backdrop-blur"
        >
          {c.accent && <span className="absolute inset-y-0 left-0 w-1" style={{ background: c.accent }} aria-hidden />}
          <div className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-slate-500">
            <span className="text-orange-500">{c.icon}</span>
            {c.label}
          </div>
          <div className={`mt-0.5 text-xl font-semibold tabular-nums ${c.empty ? "text-slate-300" : "text-slate-900"}`}>
            {loading ? <span className="inline-block h-6 w-20 animate-pulse rounded bg-slate-100" /> : c.value}
          </div>
          <div className="truncate text-xs text-slate-500" title={c.sub}>{c.sub}</div>
        </div>
      ))}
    </div>
  );
}
