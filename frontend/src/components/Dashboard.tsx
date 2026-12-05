import { AlertTriangle, Info, Loader2 } from "lucide-react";

import { useCityHistory, useDashboard } from "../api/hooks";
import type { Hotspot } from "../api/types";
import { COMPONENT_NAMES, fmtDate, fmtNumber, METHOD_LABELS } from "../lib/format";
import type { ModuleId } from "../lib/layers";
import { withHistory } from "../lib/series";
import { useHashParam } from "../lib/useHashState";
import {
  ContributionByClass, DriversChart, HistogramChart, HotspotTable, LstByBuiltup, LstNdviScatter, PopulationByClass,
  TemperatureSeries, VegetationSeries,
} from "./charts/CityCharts";
import { SERIES } from "../lib/chartColors";
import SampleBadge from "./SampleBadge";

interface Props {
  cityId: number;
  cityName?: string;
  module: ModuleId;
  onShowOnMap?: (h: Hotspot) => void;
}

const HEADINGS: Partial<Record<ModuleId, string>> = {
  explorer: "Overview", heat: "Heat analysis", vegetation: "Vegetation analysis",
  population: "Population exposure", vulnerability: "Vulnerability index",
};

/** Module-specific chart dashboard for one city. */
export default function Dashboard({ cityId, cityName, module, onShowOnMap }: Props) {
  const q = useDashboard(cityId);
  const history = useCityHistory(cityId);
  const [date] = useHashParam("date");
  if (q.isLoading) return <div className="flex h-full items-center justify-center text-sm text-slate-500"><Loader2 className="mr-2 h-4 w-4 animate-spin" />Loading charts…</div>;
  if (q.error || !q.data) return <div role="alert" className="m-4 rounded-lg bg-red-50 p-3 text-sm text-red-800">Could not load the dashboard: {q.error?.message}</div>;
  const d = q.data;
  const series = withHistory(d.timeseries, history.data ?? []);
  const run = d.run;
  const h = d.histograms;
  const weights = run?.weights ?? {};
  const formula = Object.entries(weights).filter(([, w]) => w > 0).map(([k, w]) => `${w}·${k}`).join(" + ");

  const heat = (
    <>
      <TemperatureSeries points={series.temperature} selected={date} />
      <HistogramChart hist={h?.lst_day_c} title="Distribution of surface temperature" unit="°C" digits={0} color={SERIES.lst}
        takeaway={h?.lst_day_c ? <>Per 250 m cell, median of the Landsat scenes.</> : undefined} />
      <LstByBuiltup bins={d.lst_by_builtup} />
      <LstNdviScatter data={d.lst_vs_ndvi} />
    </>
  );
  const vegetation = (
    <>
      <LstNdviScatter data={d.lst_vs_ndvi} />
      <HistogramChart hist={h?.ndvi} title="Distribution of NDVI" unit="NDVI" digits={2} color={SERIES.ndvi}
        takeaway="Per 250 m cell (land only). Below 0.3 ≈ sparse or no vegetation; above 0.6 ≈ dense canopy or meadow." />
      <VegetationSeries points={series.vegetation} selected={date} />
      <LstByBuiltup bins={d.lst_by_builtup} />
    </>
  );
  const population = (
    <>
      <PopulationByClass rows={d.by_class} total={d.population_total} />
      <DriversChart drivers={d.drivers} />
      <HotspotTable rows={d.hotspots} onShow={onShowOnMap} />
    </>
  );
  const vulnerability = (
    <>
      <HistogramChart hist={h?.uhvi} title="Distribution of the UHVI" unit="UHVI" digits={1} breaks={run?.class_breaks}
        takeaway={run ? <>Vertical lines: class breaks ({METHOD_LABELS[run.classification_method] ?? run.classification_method}).</> : undefined} />
      <ContributionByClass rows={d.by_class} weights={weights} />
      <DriversChart drivers={d.drivers} />
      <PopulationByClass rows={d.by_class} total={d.population_total} />
      <HotspotTable rows={d.hotspots} onShow={onShowOnMap} />
    </>
  );
  const overview = (
    <>
      <PopulationByClass rows={d.by_class} total={d.population_total} />
      <LstNdviScatter data={d.lst_vs_ndvi} />
      <LstByBuiltup bins={d.lst_by_builtup} />
      <HistogramChart hist={h?.uhvi} title="Distribution of the UHVI" unit="UHVI" digits={1} breaks={run?.class_breaks} />
      <HotspotTable rows={d.hotspots} onShow={onShowOnMap} />
    </>
  );
  const body = { heat, vegetation, population, vulnerability }[module as "heat"] ?? overview;

  return (
    <div className="h-full overflow-y-auto bg-slate-50 p-3" aria-label="Dashboard">
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 className="text-base font-semibold text-slate-900">{HEADINGS[module] ?? "Overview"}{cityName ? ` · ${cityName}` : ""}</h2>
        {run?.is_sample && <SampleBadge />}
        {run && (
          <span className="text-xs text-slate-500">
            UHVI {run.model_version} = {formula} · {METHOD_LABELS[run.classification_method] ?? run.classification_method} ·{" "}
            {run.scored_units.toLocaleString()} of {run.units.toLocaleString()} cells scored · {fmtDate(run.analysis_date)}
            {run.sensitivity_tested ? " · weight sensitivity tested" : ""}
          </span>
        )}
      </div>
      {!run && (
        <p className="mb-3 flex items-center gap-2 rounded-lg bg-white p-3 text-sm text-slate-600">
          <Info className="h-4 w-4 shrink-0 text-slate-400" /> No vulnerability index for this city yet. Fetch open data and run the heat
          analysis from the city panel (analyst account), or use <code className="rounded bg-slate-100 px-1">python -m scripts.analyze</code>.
        </p>
      )}
      {run && !run.has_inputs && (
        <p className="mb-3 flex items-center gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
          <AlertTriangle className="h-4 w-4 shrink-0" /> This run stores scores only – re-run the analysis to get temperature, NDVI and population charts.
        </p>
      )}
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        {run ? body : <TemperatureSeries points={series.temperature} selected={date} />}
      </div>
      <ul className="mt-3 space-y-0.5 text-[11px] text-slate-500">
        {d.notes.filter((n) => !n.startsWith("SAMPLE")).map((n) => <li key={n}>• {n}</li>)}
        {run && <li>• Weights are an initial, unvalidated model{weights.S ? "" : "; social sensitivity (S) is not included"}. Components: {Object.entries(COMPONENT_NAMES).map(([k, v]) => `${k} = ${v.toLowerCase()}`).join(", ")}.</li>}
        {run?.scored_units !== undefined && run.units > run.scored_units && (
          <li>• {fmtNumber(run.units - run.scored_units)} cells have no index (cloud in every scene or mostly water) – they are shown as “No data”, not as low.</li>
        )}
      </ul>
    </div>
  );
}
