import { useQueryClient } from "@tanstack/react-query";
import { Check, CheckCircle2, Cloud, CloudRain, Loader2, Search, Sun, X, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { api, ApiError } from "../api/client";
import { useScenes } from "../api/hooks";
import type { JobOut, ScenePass } from "../api/types";
import { fmtDate } from "../lib/format";

type Dataset = "landsat" | "sentinel2";
const DATASETS: { id: Dataset; label: string; use: string }[] = [
  { id: "landsat", label: "Landsat 8/9", use: "surface temperature · every ~8 days" },
  { id: "sentinel2", label: "Sentinel-2", use: "vegetation (NDVI) · every ~5 days" },
];

const iso = (d: Date) => d.toISOString().slice(0, 10);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface StepState {
  label: string;
  status: "waiting" | "running" | "done" | "failed";
  detail?: string;
}

/** Run a job and wait for it (2 s polling). Throws with the job's error message on failure. */
async function runJob(cityId: number, jobType: string, parameters: object, onProgress: (line: string) => void,
                      cancelled: () => boolean): Promise<JobOut> {
  const job = await api.post<JobOut>("/api/analysis/run", { city_id: cityId, job_type: jobType, parameters });
  for (;;) {
    if (cancelled()) throw new Error("cancelled");
    await sleep(2000);
    const j = await api.get<JobOut>(`/api/analysis/jobs/${job.id}`);
    const progress = (j.result_summary as { progress?: string[] } | null)?.progress;
    if (progress?.length) onProgress(progress[progress.length - 1]!);
    if (j.status === "succeeded") return j;
    if (j.status === "failed" || j.status === "cancelled") throw new Error(j.error_message ?? `Job ${j.status}`);
  }
}

function PassCard({ p, selected, onToggle, overLimit }: { p: ScenePass; selected: boolean; onToggle: () => void; overLimit: boolean }) {
  const cloud = p.cloud_cover;
  const Icon = cloud === null ? Cloud : cloud < 20 ? Sun : cloud < 60 ? Cloud : CloudRain;
  const disabled = !p.usable;
  return (
    <button type="button" onClick={onToggle} disabled={disabled} aria-pressed={selected}
      title={disabled ? `Covers only ${Math.round(p.coverage * 100)} % of the city – cannot be processed` : p.id}
      className={`flex min-w-0 flex-col items-center gap-1 rounded-lg border px-1 py-2 text-xs transition-colors
        ${selected ? "border-orange-500 bg-orange-50 ring-1 ring-orange-500" : "border-slate-200 bg-white hover:bg-slate-50"}
        ${disabled ? "cursor-not-allowed opacity-40" : ""} ${overLimit && !selected ? "opacity-50" : ""}`}>
      <span className="flex items-center gap-1">
        <Icon className="h-4 w-4 text-slate-500" aria-hidden />
        {selected && <Check className="h-3.5 w-3.5 text-orange-600" aria-hidden />}
      </span>
      <span className="font-medium text-slate-900">{fmtDate(p.date)}</span>
      <span className="h-1.5 w-full max-w-16 overflow-hidden rounded bg-slate-100" aria-hidden>
        <span className="block h-full bg-slate-400" style={{ width: `${cloud ?? 0}%` }} />
      </span>
      <span className="text-[11px] text-slate-600">{cloud === null ? "cloud n/a" : `${Math.round(cloud)} % cloud`}</span>
      <span className="text-[10px] text-slate-400">
        {(p.platform ?? "").replace("landsat-", "L").replace("sentinel-", "S")}
        {p.downloaded ? " · stored" : ""}
        {!p.usable ? " · partial" : ""}
      </span>
    </button>
  );
}

/** Choose satellite dates for a city: list passes, tick days, download missing ones, re-run the analysis on them. */
export default function ScenePicker({ cityId, cityName, onClose }: { cityId: number; cityName: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const qc = useQueryClient();
  const today = new Date();
  const [dataset, setDataset] = useState<Dataset>("landsat");
  const [start, setStart] = useState(iso(new Date(today.getTime() - 365 * 864e5)));
  const [end, setEnd] = useState(iso(today));
  const [query, setQuery] = useState({ start, end });
  const [maxCloud, setMaxCloud] = useState(40);
  const [selected, setSelected] = useState<Record<Dataset, Set<string>>>({ landsat: new Set(), sentinel2: new Set() });
  const [steps, setSteps] = useState<StepState[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const cancelled = useRef(false);
  const scenes = useScenes(cityId, dataset, query.start, query.end, true);
  const busy = steps?.some((s) => s.status === "running") ?? false;

  useEffect(() => {
    const d = ref.current;
    if (d && !d.open) d.showModal?.();
    return () => { cancelled.current = true; };
  }, []);

  // Pre-select what is already downloaded (that is what the current analysis uses).
  useEffect(() => {
    const passes = scenes.data?.passes;
    if (!passes) return;
    setSelected((s) => (s[dataset].size ? s : { ...s, [dataset]: new Set(passes.filter((p) => p.downloaded).map((p) => p.id)) }));
  }, [scenes.data, dataset]);

  const passes = useMemo(() => scenes.data?.passes ?? [], [scenes.data]);
  const visible = useMemo(() => passes.filter((p) => p.cloud_cover === null || p.cloud_cover <= maxCloud || selected[dataset].has(p.id)),
    [passes, maxCloud, selected, dataset]);
  const hidden = passes.length - visible.length;
  const toggle = (id: string) => setSelected((s) => {
    const next = new Set(s[dataset]);
    if (next.has(id)) next.delete(id); else next.add(id);
    return { ...s, [dataset]: next };
  });

  const total = selected.landsat.size + selected.sentinel2.size;
  const toDownload = (ds: Dataset) => [...selected[ds]].filter((id) => {
    const p = ds === dataset ? passes.find((x) => x.id === id) : undefined;
    return !p?.downloaded;
  });

  const go = async () => {
    setError(null);
    const plan: StepState[] = [];
    for (const ds of ["landsat", "sentinel2"] as const)
      if (selected[ds].size) plan.push({ label: `Download ${DATASETS.find((d) => d.id === ds)!.label} scenes`, status: "waiting" });
    plan.push({ label: "Run the heat analysis on the chosen dates", status: "waiting" });
    setSteps(plan);
    const update = (i: number, patch: Partial<StepState>) => setSteps((s) => s && s.map((x, j) => (j === i ? { ...x, ...patch } : x)));
    let i = 0;
    try {
      for (const ds of ["landsat", "sentinel2"] as const) {
        if (!selected[ds].size) continue;
        update(i, { status: "running" });
        // Already stored scenes are skipped by the server; sending all keeps this simple and safe.
        await runJob(cityId, "ingest_satellite", { datasets: [ds], scene_ids: [...selected[ds]] },
          (line) => update(i, { detail: line }), () => cancelled.current);
        update(i, { status: "done" });
        i += 1;
      }
      update(i, { status: "running" });
      const j = await runJob(cityId, "full", { scene_ids: [...selected.landsat, ...selected.sentinel2] },
        (line) => update(i, { detail: line }), () => cancelled.current);
      const u = (j.result_summary as { uhvi?: { scored_units: number; units: number } } | null)?.uhvi;
      update(i, { status: "done", detail: u ? `${u.scored_units.toLocaleString()} of ${u.units.toLocaleString()} cells scored` : undefined });
      for (const key of ["city", "city-statistics", "vulnerability", "dashboard", "population", "scenes"])
        qc.invalidateQueries({ queryKey: [key, cityId] });
    } catch (e) {
      if ((e as Error).message === "cancelled") return;
      update(i, { status: "failed" });
      setError(e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong");
    }
  };

  const done = steps?.every((s) => s.status === "done");
  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby="sp-title"
      className="m-auto w-full max-w-3xl rounded-xl p-0 shadow-xl backdrop:bg-slate-900/50">
      <div className="flex max-h-[85vh] flex-col">
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3">
          <h2 id="sp-title" className="text-base font-semibold text-slate-900">Choose satellite dates · {cityName}</h2>
          <button type="button" onClick={() => ref.current?.close()} aria-label="Close" className="rounded p-1 text-slate-500 hover:bg-slate-100"><X className="h-4 w-4" /></button>
        </div>

        <div className="space-y-3 overflow-y-auto px-5 py-3">
          <div className="flex flex-wrap gap-2" role="tablist" aria-label="Satellite">
            {DATASETS.map((d) => (
              <button key={d.id} type="button" role="tab" aria-selected={dataset === d.id} onClick={() => setDataset(d.id)}
                className={`rounded-lg border px-3 py-1.5 text-left text-sm ${dataset === d.id ? "border-slate-900 bg-slate-900 text-white" : "border-slate-200 text-slate-700 hover:bg-slate-50"}`}>
                <span className="block font-medium">{d.label} {selected[d.id].size ? `(${selected[d.id].size})` : ""}</span>
                <span className={`block text-[11px] ${dataset === d.id ? "text-slate-300" : "text-slate-500"}`}>{d.use}</span>
              </button>
            ))}
          </div>

          <form className="flex flex-wrap items-end gap-3 text-sm" onSubmit={(e) => { e.preventDefault(); setQuery({ start, end }); }}>
            <label className="flex flex-col text-xs text-slate-600">From
              <input type="date" value={start} max={end} onChange={(e) => setStart(e.target.value)} className="rounded border border-slate-200 px-2 py-1 text-sm" />
            </label>
            <label className="flex flex-col text-xs text-slate-600">To
              <input type="date" value={end} min={start} max={iso(today)} onChange={(e) => setEnd(e.target.value)} className="rounded border border-slate-200 px-2 py-1 text-sm" />
            </label>
            <button type="submit" className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-slate-800 hover:bg-slate-50">
              <Search className="h-4 w-4" /> Show passes
            </button>
            <label className="ml-auto flex items-center gap-2 text-xs text-slate-600">Max cloud
              <input type="range" min={0} max={100} step={5} value={maxCloud} onChange={(e) => setMaxCloud(Number(e.target.value))}
                aria-label="Maximum cloud cover" className="accent-orange-500" />
              <span className="w-9 tabular-nums">{maxCloud} %</span>
            </label>
          </form>

          {scenes.isLoading && <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" /> Searching the satellite catalogue…</p>}
          {scenes.error && <p role="alert" className="rounded bg-red-50 p-2 text-sm text-red-800">{scenes.error.message}</p>}
          {scenes.data && (
            <>
              <p className="text-xs text-slate-600">
                {passes.length} passes between {fmtDate(query.start)} and {fmtDate(query.end)}
                {hidden ? ` · ${hidden} cloudier than ${maxCloud} % hidden` : ""}. Click to choose; already stored days are pre-selected.
              </p>
              {visible.length === 0 ? (
                <p className="rounded bg-slate-50 p-3 text-sm text-slate-500">No pass below {maxCloud} % cloud in this period – raise the limit or pick another period (e.g. the dry season).</p>
              ) : (
                <div className="grid grid-cols-[repeat(auto-fill,minmax(84px,1fr))] gap-2">
                  {visible.map((p) => (
                    <PassCard key={p.id} p={p} selected={selected[dataset].has(p.id)} onToggle={() => toggle(p.id)}
                      overLimit={p.cloud_cover !== null && p.cloud_cover > maxCloud} />
                  ))}
                </div>
              )}
              <p className="text-[11px] text-slate-500">{scenes.data.note} With several days chosen, each map cell uses the median.</p>
            </>
          )}

          {steps && (
            <ol className="space-y-1 rounded-lg bg-slate-50 p-3 text-sm" aria-live="polite">
              {steps.map((s) => (
                <li key={s.label} className="flex items-start gap-2">
                  {s.status === "done" ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
                    : s.status === "failed" ? <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                    : s.status === "running" ? <Loader2 className="mt-0.5 h-4 w-4 shrink-0 animate-spin text-slate-500" />
                    : <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-slate-300" />}
                  <span><span className="text-slate-800">{s.label}</span>
                    {s.detail && <span className="block font-mono text-[10px] text-slate-500">{s.detail}</span>}</span>
                </li>
              ))}
            </ol>
          )}
          {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-slate-100 px-5 py-3">
          <span className="text-xs text-slate-600">
            {selected.landsat.size} Landsat · {selected.sentinel2.size} Sentinel-2 day(s) chosen
            {dataset && scenes.data ? ` · ${toDownload(dataset).length} of this satellite to download` : ""}
          </span>
          {done ? (
            <button type="button" onClick={() => ref.current?.close()} className="rounded-lg bg-slate-900 px-3 py-1.5 text-sm text-white">Done – show results</button>
          ) : (
            <button type="button" onClick={go} disabled={busy || total === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-orange-600 px-3 py-1.5 text-sm text-white hover:bg-orange-700 disabled:opacity-50">
              {busy && <Loader2 className="h-4 w-4 animate-spin" />} Download and analyse
            </button>
          )}
        </div>
      </div>
    </dialog>
  );
}
