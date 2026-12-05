/** Dashboard charts for one city (Stage 8). Each takes API data as-is; no values are invented –
 *  missing values are left out and said so. Colour: one hue per single-series chart, UHVI
 *  classes use the map's ordinal ramp, components use the map's categorical palette. */
import { MapPin } from "lucide-react";
import {
  Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, ErrorBar, LabelList, Legend, Line, ReferenceLine,
  ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";

import type { ClassRow, Dashboard, Histogram, Hotspot, TempPoint, VegPoint } from "../../api/types";
import {
  COMPONENT_COLORS, COMPONENT_NAMES, fmtCompact, fmtDate, fmtNumber, fmtPercent, NO_DATA, NO_DATA_COLOR,
  UHVI_COLORS,
} from "../../lib/format";
import { SENSOR_COLORS, SERIES } from "../../lib/chartColors";
import ChartCard, { EmptyChart } from "./ChartCard";


const AXIS = { fontSize: 10, fill: "#64748b" };
const GRID = <CartesianGrid stroke="#e2e8f0" vertical={false} />;
const tooltipStyle = { fontSize: 12, borderRadius: 8, border: "1px solid #e2e8f0", boxShadow: "0 2px 6px rgb(0 0 0 / 0.08)" };

const num = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? NO_DATA : fmtNumber(v, d));

// ----------------------------------------------------------------------------- histograms
interface HistProps {
  hist: Histogram | null | undefined;
  title: string;
  unit: string;
  digits: number;
  color?: string;
  /** UHVI: colour bins by class and mark the run's breaks. */
  breaks?: number[];
  takeaway?: React.ReactNode;
  footnote?: React.ReactNode;
}

export function HistogramChart({ hist, title, unit, digits, color, breaks, takeaway, footnote }: HistProps) {
  if (!hist) return <ChartCard title={title}><EmptyChart>No values for this run.</EmptyChart></ChartCard>;
  const data = hist.bins.map((b) => ({ ...b, mid: (b.x0 + b.x1) / 2, label: `${fmtNumber(b.x0, digits)}–${fmtNumber(b.x1, digits)}` }));
  return (
    <ChartCard title={title} takeaway={takeaway}
      footnote={<>{hist.n.toLocaleString()} grid cells{hist.nodata ? `; ${hist.nodata.toLocaleString()} without data are left out` : ""}.{footnote ? <> {footnote}</> : null}</>}
      table={{ columns: [`Range (${unit})`, "Cells"], rows: data.map((d) => [d.label, d.count]) }}>
      <div className="h-44">
        <ResponsiveContainer>
          <BarChart data={data} margin={{ top: 6, right: 6, bottom: 0, left: -18 }} barCategoryGap={1}>
            {GRID}
            <XAxis dataKey="mid" type="number" domain={[data[0]!.x0, data[data.length - 1]!.x1]} tick={AXIS}
              tickLine={false} tickFormatter={(v: number) => fmtNumber(v, digits > 1 ? 1 : digits)} />
            <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#f1f5f9" }}
              labelFormatter={(_, p) => `${p?.[0]?.payload?.label ?? ""} ${unit}`}
              formatter={(v, _n, p) => [`${v} cells`, (p?.payload as { class?: string })?.class ?? "Count"]} />
            {breaks?.map((b) => <ReferenceLine key={b} x={b} stroke="#475569" strokeWidth={1} />)}
            <Bar dataKey="count" radius={[2, 2, 0, 0]} isAnimationActive={false}>
              {data.map((d) => (
                <Cell key={d.x0} fill={breaks ? (d.class ? UHVI_COLORS[d.class] : NO_DATA_COLOR) : (color ?? SERIES.lst)} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

// ----------------------------------------------------------------------------- time series
export function TemperatureSeries({ points, selected }: { points: TempPoint[]; selected?: string | null }) {
  const series = new Map<string, { t: number; mean: number; err: [number, number]; p: TempPoint }[]>();
  for (const p of points) {
    if (p.mean_c === null) continue;
    const name = `${p.sensor.startsWith("Landsat") || p.sensor.toLowerCase().startsWith("landsat") ? "Landsat" : p.sensor} ${p.time_of_day}`;
    const list = series.get(name) ?? [];
    list.push({ t: Date.parse(p.date), mean: p.mean_c, p,
      err: [p.mean_c - (p.min_c ?? p.mean_c), (p.max_c ?? p.mean_c) - p.mean_c] });
    series.set(name, list);
  }
  const title = "Surface temperature per satellite scene";
  if (series.size === 0) return <ChartCard title={title}><EmptyChart>No temperature statistics stored yet.</EmptyChart></ChartCard>;
  const all = [...series.values()].flat();
  const night = series.get("MODIS night");
  const day = series.get("Landsat day") ?? series.get("MODIS day");
  return (
    <ChartCard title={title}
      takeaway={day && night
        ? <>Daytime surfaces average {num(Math.max(...day.map((d) => d.mean)))} °C at their warmest scene; MODIS night-time surfaces still reach {num(Math.max(...night.map((d) => d.mean)))} °C.</>
        : "Mean land surface temperature of each scene, with its city-wide minimum–maximum range."}
      footnote="Dots: city mean; whiskers: min–max inside the city. Landsat 30 m (~10:30), MODIS 1 km (day ~10:30, night ~22:30). Surface, not air, temperature."
      table={{ columns: ["Date", "Sensor", "Mean °C", "Min", "Max", "Valid pixels"],
        rows: all.sort((a, b) => a.t - b.t).map(({ p }) => [fmtDate(p.date), `${p.sensor} ${p.time_of_day}`, num(p.mean_c),
          num(p.min_c), num(p.max_c), p.valid_pixel_fraction === null ? NO_DATA : fmtPercent(p.valid_pixel_fraction * 100)]) }}>
      <div className="h-48">
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 6, right: 10, bottom: 0, left: -18 }}>
            {GRID}
            <XAxis dataKey="t" type="number" scale="time" domain={["dataMin - 345600000", "dataMax + 345600000"]}
              tick={AXIS} tickLine={false} tickFormatter={(t: number) => fmtDate(new Date(t).toISOString())} />
            <YAxis dataKey="mean" type="number" unit="°" tick={AXIS} tickLine={false} axisLine={false}
              domain={[(min: number) => Math.floor(Math.min(min, ...all.map((d) => d.mean - d.err[0])) - 1),
                (max: number) => Math.ceil(Math.max(max, ...all.map((d) => d.mean + d.err[1])) + 1)]} />
            <ZAxis range={[60, 60]} />
            {selected && <ReferenceLine x={Date.parse(selected)} stroke="#0f172a" strokeDasharray="4 3" />}
            <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: "0" }}
              content={({ payload }) => {
                const d = payload?.[0]?.payload as { p: TempPoint } | undefined;
                if (!d) return null;
                return (
                  <div style={tooltipStyle} className="bg-white px-2 py-1 text-xs">
                    <b>{d.p.sensor} {d.p.time_of_day}</b> · {fmtDate(d.p.date)}<br />
                    mean {num(d.p.mean_c)} °C (min {num(d.p.min_c)}, max {num(d.p.max_c)})
                  </div>
                );
              }} />
            <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} />
            {[...series.entries()].map(([name, data]) => (
              <Scatter key={name} name={name} data={data} fill={SENSOR_COLORS[name] ?? "#64748b"} isAnimationActive={false}>
                <ErrorBar dataKey="err" width={4} strokeWidth={1.5} stroke={SENSOR_COLORS[name] ?? "#64748b"} direction="y" />
              </Scatter>
            ))}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

export function VegetationSeries({ points, selected }: { points: VegPoint[]; selected?: string | null }) {
  const title = "Vegetation per Sentinel-2 scene";
  const data = points.filter((p) => p.mean_ndvi !== null).map((p) => ({ ...p, t: Date.parse(p.date) }));
  if (data.length === 0) return <ChartCard title={title}><EmptyChart>No NDVI statistics stored yet.</EmptyChart></ChartCard>;
  return (
    <ChartCard title={title}
      takeaway={<>{fmtPercent(data[data.length - 1]!.vegetation_percentage)} of the city's land was vegetated (NDVI ≥ 0.3) on {fmtDate(data[data.length - 1]!.date)}.</>}
      footnote="Mean NDVI of clear land pixels (clouds and water masked). Two dates close together mostly differ by season stage and sun angle."
      table={{ columns: ["Date", "Sensor", "Mean NDVI", "Vegetated %", "Valid pixels"],
        rows: data.map((p) => [fmtDate(p.date), p.sensor ?? NO_DATA, num(p.mean_ndvi, 3), fmtPercent(p.vegetation_percentage),
          p.valid_pixel_fraction === null ? NO_DATA : fmtPercent(p.valid_pixel_fraction * 100)]) }}>
      <div className="h-40">
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 6, right: 10, bottom: 0, left: -18 }}>
            {GRID}
            <XAxis dataKey="t" type="number" scale="time" domain={["dataMin - 345600000", "dataMax + 345600000"]}
              tick={AXIS} tickLine={false} tickFormatter={(t: number) => fmtDate(new Date(t).toISOString())} />
            <YAxis dataKey="mean_ndvi" type="number" domain={[0, 1]} tick={AXIS} tickLine={false} axisLine={false} />
            <ZAxis range={[60, 60]} />
            {selected && <ReferenceLine x={Date.parse(selected)} stroke="#0f172a" strokeDasharray="4 3" />}
            <Tooltip contentStyle={tooltipStyle} formatter={(v, n) => [n === "mean_ndvi" ? fmtNumber(Number(v), 3) : v, n === "mean_ndvi" ? "Mean NDVI" : n]}
              labelFormatter={() => ""} />
            <Scatter name="Mean NDVI" data={data} fill={SERIES.ndvi} isAnimationActive={false} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

// ----------------------------------------------------------------------------- relationships
export function LstNdviScatter({ data }: { data: Dashboard["lst_vs_ndvi"] }) {
  const title = "Greener cells are cooler";
  if (!data || data.points.length === 0)
    return <ChartCard title="Surface temperature vs. vegetation"><EmptyChart>Needs a run with per-cell LST and NDVI.</EmptyChart></ChartCard>;
  const reg = data.regression;
  const xs = data.points.map((p) => p.ndvi);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  const effect = data.lst_change_per_0_1_ndvi;
  return (
    <ChartCard title={reg && reg.slope < 0 ? title : "Surface temperature vs. vegetation"}
      takeaway={reg && effect !== null
        ? <>Across {reg.n.toLocaleString()} cells, +0.1 NDVI goes with <b>{fmtNumber(effect, 1)} °C</b> surface temperature (r = {fmtNumber(reg.r, 2)}, R² = {fmtNumber(reg.r2, 2)}).</>
        : undefined}
      footnote={<>{data.sampled ? `${data.points.length.toLocaleString()} of ${data.total_points.toLocaleString()} cells shown (evenly spread sample); the fit uses all. ` : ""}An association between cells, not a measured cooling effect of planting – shade, water, soil moisture and building materials all co-vary with NDVI.</>}
      table={reg ? { columns: ["Statistic", "Value"], rows: [["Slope (°C per NDVI unit)", fmtNumber(reg.slope, 2)],
        ["Intercept (°C)", fmtNumber(reg.intercept, 2)], ["r", fmtNumber(reg.r, 3)], ["R²", fmtNumber(reg.r2, 3)], ["Cells", reg.n]] } : undefined}>
      <div className="h-56">
        <ResponsiveContainer>
          <ScatterChart margin={{ top: 6, right: 10, bottom: 12, left: -18 }}>
            <CartesianGrid stroke="#e2e8f0" />
            <XAxis dataKey="ndvi" type="number" domain={[Math.floor(x0 * 10) / 10, Math.ceil(x1 * 10) / 10]} tick={AXIS} tickLine={false}
              label={{ value: "NDVI (vegetation)", position: "insideBottom", offset: -6, fontSize: 10, fill: "#64748b" }} />
            <YAxis dataKey="lst" type="number" unit="°" domain={["dataMin - 1", "dataMax + 1"]} tick={AXIS} tickLine={false}
              axisLine={false} tickFormatter={(v: number) => fmtNumber(v, 0)} />
            <ZAxis range={[10, 10]} />
            <Tooltip contentStyle={tooltipStyle} formatter={(v, n) => [fmtNumber(Number(v), n === "ndvi" ? 2 : 1), n === "ndvi" ? "NDVI" : "LST °C"]} />
            <Scatter data={data.points} fill={SERIES.lst} fillOpacity={0.3} isAnimationActive={false} />
            {reg && <ReferenceLine stroke="#1e293b" strokeWidth={2} ifOverflow="hidden"
              segment={[{ x: x0, y: reg.intercept + reg.slope * x0 }, { x: x1, y: reg.intercept + reg.slope * x1 }]} />}
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

export function LstByBuiltup({ bins }: { bins: Dashboard["lst_by_builtup"] }) {
  const title = "Surface temperature by built-up share";
  const data = (bins ?? []).filter((b) => b.n > 0 && b.mean_lst_c !== null)
    .map((b) => ({ ...b, label: `${b.x0}–${b.x1}`, iqr: b.p25_lst_c !== null && b.p75_lst_c !== null ? [b.p25_lst_c, b.p75_lst_c] : null }));
  if (data.length < 2) return <ChartCard title={title}><EmptyChart>Needs a run with per-cell LST and built-up share.</EmptyChart></ChartCard>;
  const lo = data[0]!, hi = data[data.length - 1]!;
  return (
    <ChartCard title={title}
      takeaway={<>Cells that are {hi.label} % built-up average <b>{num(hi.mean_lst_c)} °C</b>, against {num(lo.mean_lst_c)} °C at {lo.label} % – {fmtNumber((hi.mean_lst_c ?? 0) - (lo.mean_lst_c ?? 0), 1)} °C warmer.</>}
      footnote="Line: mean LST per 10 % band of built-up surface (ESA WorldCover). Band: middle 50 % of cells."
      table={{ columns: ["Built-up %", "Cells", "Mean °C", "25th pct", "75th pct"],
        rows: data.map((b) => [b.label, b.n, num(b.mean_lst_c), num(b.p25_lst_c), num(b.p75_lst_c)]) }}>
      <div className="h-48">
        <ResponsiveContainer>
          <ComposedChart data={data} margin={{ top: 6, right: 10, bottom: 12, left: -18 }}>
            {GRID}
            <XAxis dataKey="label" tick={AXIS} tickLine={false} interval={0}
              label={{ value: "built-up share of cell (%)", position: "insideBottom", offset: -6, fontSize: 10, fill: "#64748b" }} />
            <YAxis unit="°" domain={["dataMin - 1", "dataMax + 1"]} tick={AXIS} tickLine={false} axisLine={false}
              tickFormatter={(v: number) => fmtNumber(v, 0)} />
            <Tooltip contentStyle={tooltipStyle}
              formatter={(v, n) => n === "iqr" ? [(v as number[]).map((x) => fmtNumber(x, 1)).join("–") + " °C", "Middle 50 %"] : [`${fmtNumber(Number(v), 1)} °C`, "Mean"]} />
            <Area dataKey="iqr" stroke="none" fill={SERIES.lst} fillOpacity={0.15} isAnimationActive={false} />
            <Line dataKey="mean_lst_c" stroke={SERIES.lst} strokeWidth={2} dot={{ r: 3, fill: SERIES.lst }} isAnimationActive={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

// ----------------------------------------------------------------------------- exposure & composition
export function PopulationByClass({ rows, total }: { rows: ClassRow[] | null; total: number | null }) {
  const title = "Residents by vulnerability class";
  const data = (rows ?? []).filter((r) => r.population !== null);
  if (data.length === 0 || !total) return <ChartCard title={title}><EmptyChart>No population on this run's cells.</EmptyChart></ChartCard>;
  const high = data.filter((r) => r.class === "High" || r.class === "Very High").reduce((a, r) => a + (r.population ?? 0), 0);
  return (
    <ChartCard title={title}
      takeaway={<><b>{fmtCompact(high)}</b> residents ({fmtPercent((high / total) * 100)}) live in High or Very High cells.</>}
      footnote="People per cell from WorldPop, summed by the cell's UHVI class. Classes depend on the run's weights and class breaks."
      table={{ columns: ["Class", "Residents", "Share", "Cells", "Area km²"],
        rows: data.map((r) => [r.class, fmtNumber(r.population), fmtPercent((r.population_share ?? 0) * 100), r.cells, num(r.area_km2)]) }}>
      <div className="h-44">
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 8 }} barCategoryGap={4}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="class" tick={AXIS} tickLine={false} axisLine={false} width={64} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#f1f5f9" }} formatter={(v) => [fmtNumber(Number(v)), "Residents"]} />
            <Bar dataKey="population" radius={[0, 4, 4, 0]} isAnimationActive={false}>
              {data.map((r) => <Cell key={r.class} fill={r.class === "No data" ? NO_DATA_COLOR : UHVI_COLORS[r.class]} />)}
              <LabelList dataKey="population_share" position="right" fontSize={10} fill="#334155"
                formatter={(v: unknown) => fmtPercent(Number(v) * 100)} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

export function ContributionByClass({ rows, weights }: { rows: ClassRow[] | null; weights: Record<string, number> }) {
  const title = "What makes a class high";
  const comps = Object.keys(COMPONENT_NAMES).filter((k) => (weights[k] ?? 0) > 0);
  const data = (rows ?? []).filter((r) => r.contribution).map((r) => ({ class: r.class, ...r.contribution }));
  if (data.length === 0) return <ChartCard title={title}><EmptyChart>No scored cells.</EmptyChart></ChartCard>;
  const vh = data.find((d) => d.class === "Very High") as unknown as Record<string, number | string> | undefined;
  const lead = vh ? comps.reduce((a, k) => ((vh[k] as number) > (vh[a] as number) ? k : a), comps[0]!) : null;
  return (
    <ChartCard title={title}
      takeaway={lead ? <>In Very High cells the largest share of the index comes from <b>{COMPONENT_NAMES[lead]?.toLowerCase()}</b>.</> : undefined}
      footnote="Mean contribution w·score of each component per class; the segments add up to the class's mean UHVI."
      table={{ columns: ["Class", ...comps.map((k) => COMPONENT_NAMES[k]!)],
        rows: data.map((d) => [d.class, ...comps.map((k) => num((d as unknown as Record<string, number | null>)[k], 1))]) }}>
      <div className="h-48">
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 0, right: 10, bottom: 0, left: 8 }} barCategoryGap={4}>
            <XAxis type="number" domain={[0, 100]} tick={AXIS} tickLine={false} />
            <YAxis type="category" dataKey="class" tick={AXIS} tickLine={false} axisLine={false} width={64} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#f1f5f9" }}
              formatter={(v, n) => [fmtNumber(Number(v), 1), COMPONENT_NAMES[String(n)] ?? n]} />
            <Legend iconSize={8} wrapperStyle={{ fontSize: 11 }} formatter={(v) => COMPONENT_NAMES[String(v)] ?? v} />
            {comps.map((k, i) => (
              <Bar key={k} dataKey={k} stackId="u" fill={COMPONENT_COLORS[k]} stroke="#fff" strokeWidth={1}
                radius={i === comps.length - 1 ? [0, 4, 4, 0] : undefined} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

export function DriversChart({ drivers }: { drivers: Dashboard["drivers"] }) {
  const title = "Main driver per cell";
  const data = drivers ?? [];
  const total = data.reduce((a, d) => a + d.cells, 0);
  if (!total) return <ChartCard title={title}><EmptyChart>No scored cells.</EmptyChart></ChartCard>;
  const top = [...data].sort((a, b) => b.cells - a.cells)[0]!;
  return (
    <ChartCard title={title}
      takeaway={<><b>{top.name}</b> contributes most to the index in {fmtPercent((top.cells / total) * 100)} of cells – the response differs by driver (shade and cool materials vs. greening vs. protecting residents).</>}
      footnote="The component with the largest w·score in each cell. Map it with the “Main driver” layer."
      table={{ columns: ["Component", "Cells", "Share"], rows: data.map((d) => [d.name, d.cells, fmtPercent((d.cells / total) * 100)]) }}>
      <div className="h-36">
        <ResponsiveContainer>
          <BarChart data={data} layout="vertical" margin={{ top: 0, right: 48, bottom: 0, left: 8 }} barCategoryGap={4}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="name" tick={AXIS} tickLine={false} axisLine={false} width={110} />
            <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#f1f5f9" }} formatter={(v) => [`${v} cells`, "Main driver"]} />
            <Bar dataKey="cells" radius={[0, 4, 4, 0]} isAnimationActive={false}>
              {data.map((d) => <Cell key={d.component} fill={COMPONENT_COLORS[d.component] ?? NO_DATA_COLOR} />)}
              <LabelList dataKey="cells" position="right" fontSize={10} fill="#334155" />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </ChartCard>
  );
}

// ----------------------------------------------------------------------------- hotspots
export function HotspotTable({ rows, onShow }: { rows: Hotspot[] | null; onShow?: (h: Hotspot) => void }) {
  const title = "Highest-ranked cells";
  if (!rows || rows.length === 0) return <ChartCard title={title}><EmptyChart>No scored cells.</EmptyChart></ChartCard>;
  return (
    <ChartCard title={title} takeaway="The ten 250 m cells with the highest UHVI, with the values behind them."
      footnote="Robustness: share of random weightings that keep the cell's class (after a sensitivity test).">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs tabular-nums">
          <thead className="text-slate-500">
            <tr>
              {["#", "UHVI", "LST °C", "NDVI", "People", "Built-up", "Driver", "Robust", ""].map((h) => (
                <th key={h} className="py-1 pr-2 font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody className="text-slate-800">
            {rows.map((h, i) => (
              <tr key={h.id} className="border-t border-slate-100">
                <td className="py-1 pr-2 text-slate-400">{i + 1}</td>
                <td className="pr-2">
                  <span className="mr-1 inline-block h-2 w-2 rounded-sm align-middle" style={{ background: UHVI_COLORS[h.class] }} aria-hidden />
                  {fmtNumber(h.uhvi, 1)}
                </td>
                <td className="pr-2">{num(h.lst_day_c)}</td>
                <td className="pr-2">{num(h.ndvi, 2)}</td>
                <td className="pr-2">{num(h.population, 0)}</td>
                <td className="pr-2">{h.builtup_pct === null ? NO_DATA : fmtPercent(h.builtup_pct)}</td>
                <td className="pr-2">{h.driver ? COMPONENT_NAMES[h.driver] : NO_DATA}</td>
                <td className="pr-2">{h.class_stability === null ? "–" : fmtPercent(h.class_stability * 100)}</td>
                <td>
                  {onShow && (
                    <button type="button" onClick={() => onShow(h)} title="Show on map" aria-label={`Show cell ${i + 1} on the map`}
                      className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900">
                      <MapPin className="h-3.5 w-3.5" />
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </ChartCard>
  );
}
