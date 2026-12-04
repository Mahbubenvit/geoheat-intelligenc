import { useQueryClient } from "@tanstack/react-query";
import { Archive, Download, FileJson, FileText, Loader2, LogIn, Table2, X } from "lucide-react";
import { useState } from "react";

import { api, ApiError } from "../api/client";
import { useReports } from "../api/hooks";
import type { CitySearchHit, ReportOut } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { fmtDate } from "../lib/format";
import CitySearch from "./CitySearch";
import { downloadReport } from "../lib/download";

type ReportType = "city_summary" | "action_plan" | "city_comparison";
const TYPES: { id: ReportType; label: string; help: string }[] = [
  { id: "city_summary", label: "Heat summary", help: "Key findings, UHVI and temperature maps, charts, indicators, satellite scenes used." },
  { id: "action_plan", label: "Action plan", help: "Priority zones ranked by residents affected, with typical measures per zone." },
  { id: "city_comparison", label: "City comparison", help: "Indicator table and charts for this city and up to five others." },
];
const TYPE_LABEL: Record<string, string> = { city_summary: "Heat summary", action_plan: "Action plan", city_comparison: "Comparison" };

const EXPORTS = [
  { format: "bundle", layer: "cells", label: "Complete data bundle (ZIP)", help: "GeoPackage for QGIS, CSV tables, GeoTIFFs, metadata and licences", icon: Archive },
  { format: "gpkg", layer: "cells", label: "UHVI cells (GeoPackage)", help: "One polygon per grid cell with scores and inputs", icon: Download },
  { format: "csv", layer: "cells", label: "UHVI cells (CSV)", help: "Spreadsheet: one row per cell, centre lat/lon", icon: Table2 },
  { format: "geojson", layer: "zones", label: "Priority zones (GeoJSON)", help: "Planner zones with drivers and measures", icon: FileJson },
];

/** Reports and Exports module. */
export default function Reports({ cityId, cityName, onRequestLogin }: { cityId: number | null; cityName?: string; onRequestLogin: () => void }) {
  const { user } = useAuth();
  const qc = useQueryClient();
  const reports = useReports(!!user);
  const [type, setType] = useState<ReportType>("city_summary");
  const [format, setFormat] = useState<"pdf" | "json">("pdf");
  const [others, setOthers] = useState<CitySearchHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const generate = async () => {
    if (!cityId) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<ReportOut>("/api/reports/generate", {
        city_id: cityId, report_type: type, format,
        ...(type === "city_comparison" ? { compare_city_ids: others.map((o) => o.id) } : {}),
      });
      await qc.invalidateQueries({ queryKey: ["reports"] });
      await downloadReport(r);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not create the report");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="h-full overflow-y-auto bg-slate-50 p-3" aria-label="Reports and exports">
      <h2 className="mb-3 text-base font-semibold text-slate-900">Reports and exports{cityName ? ` · ${cityName}` : ""}</h2>
      {cityId === null && <p className="mb-3 rounded-lg bg-white p-3 text-sm text-slate-600">Select a city to create reports and download its data.</p>}

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-3" aria-labelledby="new-report">
          <h3 id="new-report" className="mb-2 text-sm font-semibold text-slate-800">Create a report</h3>
          <fieldset className="space-y-1.5 text-xs" disabled={!user || cityId === null}>
            <legend className="sr-only">Report type</legend>
            {TYPES.map((t) => (
              <label key={t.id} className="flex items-start gap-2">
                <input type="radio" name="rtype" className="mt-0.5 accent-orange-500" checked={type === t.id} onChange={() => setType(t.id)} />
                <span><span className="font-medium text-slate-800">{t.label}</span> <span className="text-slate-500">– {t.help}</span></span>
              </label>
            ))}
          </fieldset>
          {type === "city_comparison" && user && (
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
              {others.map((o) => (
                <span key={o.id} className="inline-flex items-center gap-1 rounded-full border border-slate-200 py-0.5 pl-2 pr-1 text-xs">
                  {o.name}
                  <button type="button" aria-label={`Remove ${o.name}`} onClick={() => setOthers(others.filter((x) => x.id !== o.id))}
                    className="rounded-full p-0.5 text-slate-400 hover:bg-slate-100"><X className="h-3 w-3" /></button>
                </span>
              ))}
              {others.length < 5 && <div className="w-56"><CitySearch shortcut={false} placeholder="Compare with…"
                onSelect={(c) => c.id !== cityId && !others.some((o) => o.id === c.id) && setOthers([...others, c])} /></div>}
            </div>
          )}
          <div className="mt-3 flex flex-wrap items-center gap-3 text-xs">
            <label className="flex items-center gap-1"><input type="radio" name="fmt" checked={format === "pdf"} onChange={() => setFormat("pdf")} className="accent-orange-500" /> PDF</label>
            <label className="flex items-center gap-1"><input type="radio" name="fmt" checked={format === "json"} onChange={() => setFormat("json")} className="accent-orange-500" /> JSON (data only)</label>
            {user ? (
              <button type="button" onClick={generate}
                disabled={busy || cityId === null || (type === "city_comparison" && others.length === 0)}
                className="ml-auto inline-flex items-center gap-1.5 rounded-lg bg-orange-600 px-3 py-1.5 text-sm text-white hover:bg-orange-700 disabled:opacity-50">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileText className="h-4 w-4" />} Create and download
              </button>
            ) : (
              <button type="button" onClick={onRequestLogin}
                className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-800 hover:bg-slate-50">
                <LogIn className="h-4 w-4" /> Log in to create reports
              </button>
            )}
          </div>
          {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
          <p className="mt-2 text-[11px] text-slate-500">Reports state the data's dates, sources and caveats; sample data is marked on every page.</p>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-3" aria-labelledby="exports">
          <h3 id="exports" className="mb-2 text-sm font-semibold text-slate-800">Download data</h3>
          <ul className="space-y-1.5">
            {EXPORTS.map((e) => (
              <li key={e.label}>
                {cityId === null ? (
                  <span className="text-xs text-slate-400">{e.label}</span>
                ) : (
                  <a href={`/api/cities/${cityId}/export?format=${e.format}&layer=${e.layer}`} download
                    className="flex items-start gap-2 rounded-lg px-2 py-1.5 text-xs hover:bg-slate-50">
                    <e.icon className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" aria-hidden />
                    <span><span className="font-medium text-slate-900">{e.label}</span><span className="block text-slate-500">{e.help}</span></span>
                  </a>
                )}
              </li>
            ))}
          </ul>
          <p className="mt-2 text-[11px] text-slate-500">Latest analysis run (real data first). Empty values mean no data, never zero.</p>
        </section>
      </div>

      {user && (
        <section className="mt-3 rounded-xl border border-slate-200 bg-white p-3" aria-labelledby="my-reports">
          <h3 id="my-reports" className="mb-2 text-sm font-semibold text-slate-800">Your reports</h3>
          {reports.isLoading ? <Loader2 className="h-4 w-4 animate-spin text-slate-400" /> :
            (reports.data?.items.length ?? 0) === 0 ? <p className="text-xs text-slate-500">None yet.</p> : (
              <table className="w-full text-left text-xs">
                <thead className="text-slate-500"><tr><th className="py-1 pr-2 font-medium">Title</th><th className="pr-2 font-medium">Type</th><th className="pr-2 font-medium">Created</th><th /></tr></thead>
                <tbody>
                  {reports.data!.items.map((r) => (
                    <tr key={r.id} className="border-t border-slate-100">
                      <td className="py-1 pr-2 text-slate-900">{r.title}</td>
                      <td className="pr-2 text-slate-600">{TYPE_LABEL[r.report_type] ?? r.report_type} · {r.format.toUpperCase()}</td>
                      <td className="pr-2 text-slate-600">{fmtDate(r.created_at)}</td>
                      <td className="text-right">
                        <button type="button" onClick={() => downloadReport(r).catch((e) => setError(e.message))} aria-label={`Download ${r.title}`}
                          className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900"><Download className="h-3.5 w-3.5" /></button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
        </section>
      )}
    </div>
  );
}
