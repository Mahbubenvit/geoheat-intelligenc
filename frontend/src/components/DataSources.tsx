import { useQueryClient } from "@tanstack/react-query";
import { CalendarDays, CheckCircle2, CloudDownload, Cpu, Database, Download, Loader2, Scale, XCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { api, ApiError } from "../api/client";
import { useJob } from "../api/hooks";
import type { CityDetail, JobOut } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { COMPONENT_NAMES, fmtDate } from "../lib/format";
import ScenePicker from "./ScenePicker";

const PRODUCT_LABELS: Record<string, string> = {
  LST: "Landsat 8/9 surface temperature",
  LST_DAY: "MODIS daytime LST (1 km)",
  LST_NIGHT: "MODIS night-time LST (1 km)",
  SURFACE_REFLECTANCE: "Sentinel-2 L2A (NDVI bands)",
  NDVI: "NDVI",
  LAND_COVER: "ESA WorldCover land cover",
  POPULATION: "WorldPop population (100 m)",
  BUILT_UP: "Built-up surface",
};

/** Export files of a `full` analysis job, in display order. */
const EXPORT_LABELS: Record<string, string> = {
  "uhvi.tif": "UHVI (GeoTIFF)",
  "cells.geojson": "UHVI cells + inputs (GeoJSON)",
  "lst_day_c.tif": "Surface temperature °C",
  "ndvi.tif": "NDVI",
  "population.tif": "Population per cell",
  "builtup_pct.tif": "Built-up %",
  "score_h.tif": "Score H",
  "score_p.tif": "Score P",
  "score_g.tif": "Score G",
  "score_b.tif": "Score B",
};

interface Observation {
  product_type: string;
  count: number;
  first_date: string;
  last_date: string;
  sample_only: boolean;
}

type JobKind = "ingest_all" | "full" | "sensitivity";

interface Summary {
  progress?: string[];
  failed_steps?: string[];
  exports?: Record<string, string>;
  uhvi?: { scored_units: number; units: number; mean: number | null };
  // sensitivity job
  mean_class_stability?: number;
  robust_unit_share?: number;
  high_retained_median?: number | null;
  most_influential?: string | null;
}

async function download(jobId: number, name: string, cityName: string) {
  const blob = await api.blob(`/api/analysis/jobs/${jobId}/files/${name}`);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${cityName.replace(/[^A-Za-z0-9_-]+/g, "_")}-${name}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** What data exists for the city, with dates – and (for analysts) buttons to fetch
 * open data and to run the GIS analysis on it. */
export default function DataSources({ city }: { city: CityDetail }) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [jobId, setJobId] = useState<number | null>(null);
  const [kind, setKind] = useState<JobKind | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const job = useJob(jobId);
  const status = job.data?.status;
  const running = jobId !== null && (status === undefined || status === "queued" || status === "running");
  const isAnalyst = user && (user.role === "analyst" || user.role === "admin");

  const availability = city.data_availability as { observations: Observation[]; green_spaces: number };
  const observations = availability.observations ?? [];
  const hasRealData = observations.some((o) => !o.sample_only);

  // When the job finishes, reload everything that may have changed for this city.
  useEffect(() => {
    if (status === "succeeded" || status === "failed") {
      for (const key of ["city", "city-statistics", "city-heat", "city-vegetation", "green-spaces", "vulnerability", "population"])
        queryClient.invalidateQueries({ queryKey: [key, city.id] });
    }
  }, [status, city.id, queryClient]);

  const start = async (jobType: JobKind) => {
    setSubmitError(null);
    try {
      const j = await api.post<JobOut>("/api/analysis/run", { city_id: city.id, job_type: jobType });
      setKind(jobType);
      setJobId(j.id);
    } catch (e) {
      setSubmitError(e instanceof ApiError ? e.message : "Could not start the job");
    }
  };

  const summary = job.data?.result_summary as Summary | null | undefined;
  const progress = summary?.progress ?? [];
  const exports = status === "succeeded" && kind === "full" ? Object.keys(summary?.exports ?? {}) : [];
  const btn = "inline-flex w-full items-center justify-center gap-2 rounded-lg border px-3 py-1.5 text-sm disabled:opacity-60";

  return (
    <section className="border-t border-slate-100 py-3" aria-labelledby="data-h">
      <h3 id="data-h" className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <Database className="h-3.5 w-3.5" aria-hidden /> Data & sources
      </h3>
      <ul className="space-y-1 text-sm">
        <li className="flex items-center justify-between gap-2">
          <span className="text-slate-600">Administrative boundary</span>
          {city.has_boundary
            ? <span className="flex items-center gap-1 text-emerald-700"><CheckCircle2 className="h-3.5 w-3.5" />OSM</span>
            : <span className="text-slate-400">Not retrieved</span>}
        </li>
        <li className="flex items-center justify-between gap-2">
          <span className="text-slate-600">Green spaces</span>
          <span className={availability.green_spaces ? "text-slate-900" : "text-slate-400"}>
            {availability.green_spaces ? `${availability.green_spaces} polygons` : "None loaded"}
          </span>
        </li>
        {observations.map((o) => (
          <li key={`${o.product_type}-${o.sample_only}`} className="flex items-start justify-between gap-2">
            <span className="text-slate-600">{PRODUCT_LABELS[o.product_type] ?? o.product_type}
              {o.sample_only && <span className="ml-1 text-[10px] font-semibold uppercase text-amber-700">sample</span>}
            </span>
            <span className="shrink-0 text-right text-xs tabular-nums text-slate-700">
              {o.count} × {o.first_date === o.last_date ? fmtDate(o.first_date) : `${fmtDate(o.first_date)} – ${fmtDate(o.last_date)}`}
            </span>
          </li>
        ))}
        {observations.length === 0 && <li className="text-slate-400">No satellite or population data stored yet.</li>}
      </ul>

      {isAnalyst && (
        <div className="mt-2 space-y-1.5">
          <button onClick={() => start("ingest_all")} disabled={running}
            className={`${btn} border-slate-300 text-slate-800 hover:bg-slate-50`}>
            {running && kind === "ingest_all" ? <Loader2 className="h-4 w-4 animate-spin" /> : <CloudDownload className="h-4 w-4" />}
            {running && kind === "ingest_all" ? "Fetching open data…" : "Fetch open data for this city"}
          </button>
          {hasRealData && (
            <button onClick={() => start("full")} disabled={running}
              className={`${btn} border-orange-300 bg-orange-50 text-orange-900 hover:bg-orange-100`}>
              {running && kind === "full" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Cpu className="h-4 w-4" />}
              {running && kind === "full" ? "Running analysis…" : "Run heat analysis"}
            </button>
          )}
          {city.has_boundary && (
            <button onClick={() => setPickerOpen(true)} disabled={running}
              className={`${btn} border-slate-300 text-slate-800 hover:bg-slate-50`}>
              <CalendarDays className="h-4 w-4" /> Choose satellite dates…
            </button>
          )}
          {hasRealData && (city.data_availability as { vulnerability_units?: number }).vulnerability_units ? (
            <button onClick={() => start("sensitivity")} disabled={running}
              className={`${btn} border-slate-300 text-slate-800 hover:bg-slate-50`}>
              {running && kind === "sensitivity" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Scale className="h-4 w-4" />}
              {running && kind === "sensitivity" ? "Testing weights…" : "Test weight sensitivity"}
            </button>
          ) : null}
          <p className="text-[11px] text-slate-500">
            Fetching clips free open data (OSM, Landsat, Sentinel-2, MODIS, WorldCover, WorldPop) to the city – a few
            minutes. The analysis turns it into surface temperature, NDVI, population and a UHVI on a 250 m grid.
          </p>
        </div>
      )}
      {pickerOpen && <ScenePicker cityId={city.id} cityName={city.name} onClose={() => setPickerOpen(false)} />}
      {submitError && <p role="alert" className="mt-1 text-xs text-red-600">{submitError}</p>}
      {jobId !== null && (
        <div className="mt-2 rounded-lg bg-slate-50 p-2 text-xs" aria-live="polite">
          <p className="mb-1 flex items-center gap-1 font-medium text-slate-700">
            {status === "succeeded" ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              : status === "failed" ? <XCircle className="h-3.5 w-3.5 text-red-600" />
              : <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Job #{jobId}: {status ?? "queued"}
            {summary?.failed_steps && summary.failed_steps.length > 0 && ` (failed: ${summary.failed_steps.join(", ")})`}
          </p>
          {job.data?.error_message && <p className="text-red-700">{job.data.error_message}</p>}
          {summary?.uhvi && status === "succeeded" && (
            <p className="mb-1 text-slate-700">
              UHVI for {summary.uhvi.scored_units.toLocaleString()} of {summary.uhvi.units.toLocaleString()} cells
              {summary.uhvi.mean !== null && `, city mean ${summary.uhvi.mean.toFixed(1)}`}.
            </p>
          )}
          {kind === "sensitivity" && status === "succeeded" && summary?.mean_class_stability !== undefined && (
            <p className="mb-1 text-slate-700">
              {Math.round(summary.mean_class_stability * 100)} % of cells keep their class when the weights vary
              {summary.high_retained_median != null &&
                `; ${Math.round(summary.high_retained_median * 100)} % of High/Very High cells stay high`}.
              {summary.most_influential && ` Most influential weight: ${COMPONENT_NAMES[summary.most_influential] ?? summary.most_influential}.`}
              {" "}See the “Class robustness” layer.
            </p>
          )}
          <ol className="max-h-32 overflow-y-auto font-mono text-[10px] leading-snug text-slate-600">
            {progress.slice(-12).map((line, i) => <li key={i}>{line}</li>)}
          </ol>
          {exports.length > 0 && (
            <div className="mt-2">
              <p className="mb-1 font-medium text-slate-700">Downloads</p>
              <ul className="grid grid-cols-2 gap-1">
                {Object.keys(EXPORT_LABELS).filter((n) => exports.includes(n)).map((name) => (
                  <li key={name}>
                    <button type="button"
                      onClick={() => download(jobId, name, city.name).catch((e) =>
                        setDownloadError(e instanceof ApiError ? e.message : "Download failed"))}
                      className="flex w-full items-center gap-1 rounded border border-slate-200 bg-white px-1.5 py-1 text-left text-[11px] text-slate-700 hover:bg-slate-100">
                      <Download className="h-3 w-3 shrink-0" aria-hidden />{EXPORT_LABELS[name]}
                    </button>
                  </li>
                ))}
              </ul>
              {downloadError && <p role="alert" className="mt-1 text-red-600">{downloadError}</p>}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
