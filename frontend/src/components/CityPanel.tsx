import { AlertTriangle, Download, Info, Loader2, MapPin, X } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { api, ApiError } from "../api/client";
import type { CityDetail, CityStatistics, ReportOut } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  classifyUhvi, fmtArea, fmtCompact, fmtDate, fmtNdvi, fmtNumber, fmtPercent, fmtSignedTemp, fmtTemp,
  NO_DATA_COLOR, UHVI_CLASSES, UHVI_COLORS,
} from "../lib/format";
import DataSources from "./DataSources";
import DateBrowser from "./DateBrowser";
import SampleBadge from "./SampleBadge";

interface Props {
  city: CityDetail | undefined;
  stats: CityStatistics | undefined;
  loading: boolean;
  error: Error | null;
  onClose: () => void;
  onRequestLogin: () => void;
}

function Row({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-0.5 text-sm">
      <dt className="text-slate-500" title={hint}>{label}</dt>
      <dd className={`text-right tabular-nums ${value === "No data" ? "text-slate-300" : "font-medium text-slate-900"}`}>{value}</dd>
    </div>
  );
}

function Section({ title, children, sample }: { title: string; children: React.ReactNode; sample?: boolean }) {
  return (
    <section className="border-t border-slate-100 py-3">
      <h3 className="mb-1 flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500">
        {title} {sample && <SampleBadge />}
      </h3>
      {children}
    </section>
  );
}

const fmtDates = (dates: string[]) => (dates.length ? dates.map(fmtDate).join(", ") : "none");

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-slate-400">{children}</p>;
}

export default function CityPanel({ city, stats, loading, error, onClose, onRequestLogin }: Props) {
  const { user } = useAuth();
  const [reportState, setReportState] = useState<"idle" | "busy" | string>("idle");

  const downloadReport = async () => {
    if (!city) return;
    if (!user) return onRequestLogin();
    setReportState("busy");
    try {
      const rep = await api.post<ReportOut>("/api/reports/generate", { city_id: city.id, format: "pdf" });
      const blob = await api.blob(rep.download_url);
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: `geoheat-${city.city_code.toLowerCase()}.pdf` });
      a.click();
      URL.revokeObjectURL(url);
      setReportState("idle");
    } catch (e) {
      setReportState(e instanceof ApiError ? e.message : "Report failed");
    }
  };

  if (error) {
    return (
      <div className="p-4 text-sm text-red-700" role="alert">
        <AlertTriangle className="mb-1 h-5 w-5" /> {error.message}
      </div>
    );
  }
  if (loading || !city) {
    return (
      <div className="flex items-center gap-2 p-4 text-sm text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading city…
      </div>
    );
  }

  const vul = stats?.vulnerability;
  const uhviClass = classifyUhvi(vul?.mean_uhvi);
  const classData = vul
    ? [...UHVI_CLASSES, "No data" as const].map((c) => ({ name: c, n: vul.class_counts[c] ?? 0 })).filter((d) => d.name !== "No data" || d.n > 0)
    : [];

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-start justify-between gap-2 px-4 pb-2 pt-4">
        <div className="min-w-0">
          <h2 className="truncate text-lg font-semibold text-slate-900">{city.name}</h2>
          <p className="flex items-center gap-1 text-sm text-slate-500">
            <MapPin className="h-3.5 w-3.5" aria-hidden />
            {city.admin1_name && city.admin1_name !== city.name ? `${city.admin1_name}, ` : ""}{city.country_name}
          </p>
        </div>
        <button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700" aria-label="Close city panel">
          <X className="h-5 w-5" />
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-4 pb-4">
        {stats?.contains_sample_data && (
          <div className="mb-2 rounded-lg border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
            <SampleBadge className="mb-1" />
            <p>Values marked as sample are <b>synthetic development data</b>, not measurements. Real results arrive with the satellite pipeline (Stages 5–6).</p>
          </div>
        )}

        <dl>
          <Row label="Population" value={fmtCompact(city.population)} hint={city.population_source ?? undefined} />
          <Row label="Coordinates" value={`${city.latitude.toFixed(3)}, ${city.longitude.toFixed(3)}`} />
          <Row label="Boundary" value={city.has_boundary ? fmtArea(city.area_km2) : "Not yet retrieved"} />
        </dl>

        <DateBrowser key={city.id} cityId={city.id} />

        <Section title="Land surface temperature · latest analysis" sample={!!stats?.heat && Object.values(stats.heat).some((h) => h?.is_sample)}>
          {stats?.heat ? (
            <dl>
              {(["day", "night"] as const).map((t) => {
                const h = stats.heat?.[t];
                return h ? (
                  <div key={t} className="mb-1">
                    <Row label={`${t === "day" ? "Day" : "Night"} mean`} value={fmtTemp(h.mean_lst_c)} />
                    <Row label="Range" value={h.min_lst_c == null ? "No data" : `${fmtTemp(h.min_lst_c)} – ${fmtTemp(h.max_lst_c)}`} />
                    <Row label="Anomaly vs. baseline" value={fmtSignedTemp(h.anomaly_c)} />
                    <Row label="Hotspot area" value={fmtArea(h.hotspot_area_km2)} />
                    <p className="text-[11px] text-slate-400">{h.source} · {fmtDate(h.observation_date)} · {fmtNumber(h.spatial_resolution_m)} m</p>
                  </div>
                ) : (
                  <Row key={t} label={`${t === "day" ? "Day" : "Night"} mean`} value="No data" />
                );
              })}
            </dl>
          ) : <Empty>No land surface temperature processed yet.</Empty>}
          <details className="mt-1 text-xs text-slate-500">
            <summary className="flex cursor-pointer items-center gap-1 text-slate-600"><Info className="h-3.5 w-3.5" />LST is not air temperature</summary>
            <p className="mt-1">Land surface temperature is the radiative temperature of roofs, roads and ground measured by thermal
              sensors (Landsat, MODIS). On sunny days it can exceed air temperature by 10–20 °C, but it shows clearly where
              surfaces store heat. Sentinel-2 has no thermal band and is used only for vegetation.</p>
          </details>
        </Section>

        <Section title="Vegetation · latest analysis" sample={stats?.vegetation?.is_sample}>
          {stats?.vegetation ? (
            <dl>
              <Row label="Mean NDVI" value={fmtNdvi(stats.vegetation.mean_ndvi)} />
              <Row label={`Vegetated (NDVI ≥ ${stats.vegetation.ndvi_vegetation_threshold})`} value={fmtPercent(stats.vegetation.vegetation_percentage)} />
              <Row label="Low-vegetation area" value={fmtArea(stats.vegetation.low_vegetation_area_km2)} />
              <p className="text-[11px] text-slate-400">{stats.vegetation.source} · {fmtDate(stats.vegetation.observation_date)}</p>
            </dl>
          ) : <Empty>No NDVI processed yet.</Empty>}
          {stats?.green_space
            ? <Row label="Green spaces" value={`${stats.green_space.count} · ${fmtArea(stats.green_space.total_area_km2)}`} />
            : <p className="mt-1 text-xs text-slate-400">No green-space polygons loaded yet.</p>}
        </Section>

        <Section title="Population exposure" sample={stats?.population?.is_sample}>
          {stats?.population ? (
            <dl>
              <Row label="Population in grid" value={fmtNumber(stats.population.population_in_grid)} />
              <Row label="In High / Very High UHVI" value={fmtNumber(stats.population.population_high_or_very_high_uhvi)} />
              {stats.population.nodata_cells > 0 && <Row label="Cells without data" value={String(stats.population.nodata_cells)} />}
              <p className="text-[11px] text-slate-400">{stats.population.source} · {stats.population.year}</p>
            </dl>
          ) : <Empty>No gridded population processed yet.</Empty>}
        </Section>

        <Section title="Urban Heat Vulnerability Index" sample={vul?.is_sample}>
          {vul ? (
            <>
              <div className="mb-2 flex items-center gap-3">
                <div className="text-3xl font-semibold tabular-nums text-slate-900">{fmtNumber(vul.mean_uhvi, 1)}</div>
                {uhviClass && (
                  <span className="rounded-full px-2 py-0.5 text-xs font-semibold" style={{
                    background: UHVI_COLORS[uhviClass], color: ["High", "Very High"].includes(uhviClass) ? "white" : "#1e293b" }}>
                    {uhviClass}
                  </span>
                )}
              </div>
              <div className="h-28" aria-label="Units per UHVI class">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={classData} margin={{ top: 4, right: 4, bottom: 0, left: -24 }}>
                    <XAxis dataKey="name" tick={{ fontSize: 10 }} interval={0} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 10 }} tickLine={false} axisLine={false} />
                    <Tooltip cursor={{ fill: "#f1f5f9" }} formatter={(v) => [`${v} units`, "Count"]} />
                    <Bar dataKey="n" radius={[3, 3, 0, 0]}>
                      {classData.map((d) => (
                        <Cell key={d.name} fill={d.name === "No data" ? NO_DATA_COLOR : UHVI_COLORS[d.name]} stroke="#94a3b8" strokeWidth={0.5} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="mt-1 text-[11px] text-slate-500">
                UHVI = {Object.entries(vul.weights).filter(([, w]) => w > 0).map(([k, w]) => `${w}·${k}`).join(" + ")} · model {vul.model_version} ·{" "}
                {fmtDate(vul.analysis_date)}. Initial weighting – not a validated model.
              </p>
              <p className="mt-1 text-[11px] text-slate-500">
                {vul.input_dates
                  ? `Built from satellite passes – heat: ${fmtDates(vul.input_dates.heat)}; vegetation: ${fmtDates(vul.input_dates.vegetation)}.`
                  : "The satellite dates behind this index were not recorded."}{" "}
                It does not change with the chosen date.
              </p>
            </>
          ) : <Empty>No vulnerability index computed yet.</Empty>}
        </Section>

        <DataSources city={city} />

        {stats && stats.notes.length > 0 && (
          <Section title="Notes">
            <ul className="list-disc space-y-0.5 pl-4 text-xs text-slate-600">
              {stats.notes.map((n) => <li key={n}>{n}</li>)}
            </ul>
          </Section>
        )}

        <div className="border-t border-slate-100 pt-3">
          <button
            onClick={downloadReport}
            disabled={reportState === "busy"}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60"
          >
            {reportState === "busy" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
            {user ? "Download PDF summary" : "Log in to download PDF summary"}
          </button>
          {reportState !== "idle" && reportState !== "busy" && <p className="mt-1 text-xs text-red-600" role="alert">{reportState}</p>}
        </div>
      </div>
    </div>
  );
}
