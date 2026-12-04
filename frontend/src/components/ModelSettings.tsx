import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2, LogIn, RefreshCw, Scale, XCircle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { api, ApiError } from "../api/client";
import { useDashboard, useJob, useSocialIndicator, useUhviModel } from "../api/hooks";
import type { JobOut } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { COMPONENT_COLORS, COMPONENT_NAMES, fmtDate, fmtNumber, METHOD_LABELS } from "../lib/format";
import SampleBadge from "./SampleBadge";

const KEYS = ["H", "P", "G", "B", "S"] as const;
type Weights = Record<(typeof KEYS)[number], number>;

const PRESET_LABELS: Record<string, string> = {
  default: "Default", equal: "Equal", heat_focused: "Heat-focused", with_social: "With social",
};

const round2 = (v: number) => Math.round(v * 100) / 100;

interface Summary {
  class_counts?: Record<string, number>;
  mean_uhvi?: number | null;
  mean_class_stability?: number;
  robust_unit_share?: number;
  spearman_median?: number;
  high_retained_median?: number | null;
  most_influential?: string | null;
  one_at_a_time?: { component: string; name: string; changed_share_plus: number | null; changed_share_minus: number | null }[];
}

/** Settings module: tune the UHVI weights and class breaks, recompute, and test sensitivity. */
export default function ModelSettings({ cityId, cityName, onRequestLogin }: { cityId: number | null; cityName?: string; onRequestLogin: () => void }) {
  const { user } = useAuth();
  const qc = useQueryClient();
  const model = useUhviModel();
  const dash = useDashboard(cityId);
  const social = useSocialIndicator(cityId);
  const run = dash.data?.run ?? null;
  const [weights, setWeights] = useState<Weights>({ H: 0.4, P: 0.3, G: 0.2, B: 0.1, S: 0 });
  const [method, setMethod] = useState("equal_interval");
  const [jobId, setJobId] = useState<number | null>(null);
  const [jobKind, setJobKind] = useState<"vulnerability" | "sensitivity" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const job = useJob(jobId);
  const status = job.data?.status;
  const running = jobId !== null && (status === undefined || status === "queued" || status === "running");
  const canEdit = user && (user.role === "analyst" || user.role === "admin");
  const hasSocial = !!social.data;

  // Start from the run currently shown on the map.
  useEffect(() => {
    if (run) {
      setWeights({ H: 0, P: 0, G: 0, B: 0, S: 0, ...run.weights } as Weights);
      setMethod(run.classification_method);
    }
  }, [run?.analysis_date]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (status === "succeeded")
      for (const key of ["vulnerability", "dashboard", "city-statistics", "city"]) qc.invalidateQueries({ queryKey: [key, cityId] });
  }, [status, cityId, qc]);

  const sum = useMemo(() => KEYS.reduce((a, k) => a + weights[k], 0), [weights]);
  const valid = Math.abs(sum - 1) < 1e-6 && (hasSocial || weights.S === 0);
  const normalise = () => {
    if (sum <= 0) return;
    const w = Object.fromEntries(KEYS.map((k) => [k, round2(weights[k] / sum)])) as Weights;
    const drift = round2(1 - KEYS.reduce((a, k) => a + w[k], 0));
    const biggest = KEYS.reduce((a, k) => (w[k] > w[a] ? k : a), "H" as (typeof KEYS)[number]);
    w[biggest] = round2(w[biggest] + drift);
    setWeights(w);
  };

  const submit = async (kind: "vulnerability" | "sensitivity") => {
    if (!cityId) return;
    setError(null);
    try {
      const parameters = kind === "vulnerability"
        ? { weights, classification_method: method, model_version: "uhvi-0.3-custom" }
        : { draws: 500 };
      const j = await api.post<JobOut>("/api/analysis/run", { city_id: cityId, job_type: kind, parameters });
      setJobKind(kind);
      setJobId(j.id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the job");
    }
  };

  const summary = job.data?.result_summary as Summary | null | undefined;

  if (cityId === null)
    return <div className="p-6 text-sm text-slate-600">Select a city to tune its vulnerability index.</div>;

  return (
    <div className="h-full overflow-y-auto bg-slate-50 p-3" aria-label="UHVI model settings">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold text-slate-900">Vulnerability index settings{cityName ? ` · ${cityName}` : ""}</h2>
        {run?.is_sample && <SampleBadge />}
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-3" aria-labelledby="w-h">
          <h3 id="w-h" className="mb-1 text-sm font-semibold text-slate-800">Weights</h3>
          <p className="mb-2 text-xs text-slate-600">
            UHVI = Σ weight × score. The weights express a judgement, not a measurement – compare a few and test
            their sensitivity before acting on a map.
          </p>
          {model.data && (
            <div className="mb-3 flex flex-wrap gap-1.5" role="group" aria-label="Presets">
              {Object.entries(model.data.presets).map(([name, p]) => {
                const disabled = !canEdit || ((p.S ?? 0) > 0 && !hasSocial);
                return (
                  <button key={name} type="button" disabled={disabled}
                    onClick={() => setWeights({ H: 0, P: 0, G: 0, B: 0, S: 0, ...p } as Weights)}
                    title={(p.S ?? 0) > 0 && !hasSocial ? "Needs a social indicator for this city" : KEYS.map((k) => `${k} ${p[k] ?? 0}`).join(" · ")}
                    className="rounded-full border border-slate-200 px-2.5 py-0.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-40">
                    {PRESET_LABELS[name] ?? name}
                  </button>
                );
              })}
            </div>
          )}
          <div className="space-y-2">
            {KEYS.map((k) => {
              const disabled = !canEdit || (k === "S" && !hasSocial);
              return (
                <label key={k} className={`grid grid-cols-[9rem_1fr_3rem] items-center gap-2 text-xs ${disabled && k === "S" ? "opacity-50" : ""}`}>
                  <span className="flex items-center gap-1.5 text-slate-700">
                    <span className="h-2.5 w-2.5 rounded-sm" style={{ background: COMPONENT_COLORS[k] }} aria-hidden />
                    {k} · {COMPONENT_NAMES[k]}
                  </span>
                  <input type="range" min={0} max={1} step={0.05} value={weights[k]} disabled={disabled}
                    aria-label={`Weight ${COMPONENT_NAMES[k]}`}
                    onChange={(e) => setWeights({ ...weights, [k]: round2(Number(e.target.value)) })}
                    className="accent-orange-500" />
                  <span className="text-right tabular-nums text-slate-900">{weights[k].toFixed(2)}</span>
                </label>
              );
            })}
          </div>
          <div className="mt-2 flex items-center justify-between text-xs">
            <span className={Math.abs(sum - 1) < 1e-6 ? "text-emerald-700" : "text-red-700"} aria-live="polite">
              Sum {sum.toFixed(2)} {Math.abs(sum - 1) < 1e-6 ? "✓" : "– must be 1.00"}
            </span>
            {canEdit && Math.abs(sum - 1) >= 1e-6 && (
              <button type="button" onClick={normalise} className="rounded px-2 py-0.5 text-slate-700 underline hover:bg-slate-100">Scale to 1</button>
            )}
          </div>
          {!hasSocial && (
            <p className="mt-2 text-[11px] text-slate-500">
              S (social sensitivity) needs an imported indicator that varies within the city, such as the share of residents
              aged 65+ from a census grid or district statistics – see docs/methodology.md.
            </p>
          )}
          {social.data && (
            <p className="mt-2 text-[11px] text-slate-600">
              S indicator: <b>{social.data.indicator}</b> · {social.data.source}{social.data.year ? `, ${social.data.year}` : ""}
            </p>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-3" aria-labelledby="m-h">
          <h3 id="m-h" className="mb-1 text-sm font-semibold text-slate-800">Class breaks</h3>
          <fieldset className="space-y-1.5 text-xs" disabled={!canEdit}>
            <legend className="sr-only">Classification method</legend>
            {[
              ["equal_interval", "Fixed 20 / 40 / 60 / 80 – comparable between runs and weightings."],
              ["quantile", "A fifth of the cells in each class – a ranking."],
              ["jenks", "Natural breaks – follows clusters in this run's values."],
            ].map(([m, help]) => (
              <label key={m} className="flex items-start gap-2">
                <input type="radio" name="method" className="mt-0.5 accent-orange-500" checked={method === m} onChange={() => setMethod(m!)} />
                <span><span className="font-medium text-slate-800">{METHOD_LABELS[m!]}</span> <span className="text-slate-500">– {help}</span></span>
              </label>
            ))}
          </fieldset>

          <div className="mt-3 border-t border-slate-100 pt-3 text-xs text-slate-600">
            {run ? (
              <>Shown on the map: {run.model_version}, {Object.entries(run.weights).filter(([, w]) => w > 0).map(([k, w]) => `${k} ${w}`).join(" · ")},{" "}
                {METHOD_LABELS[run.classification_method]}, {fmtDate(run.analysis_date)}{run.sensitivity_tested ? ", sensitivity tested" : ""}.</>
            ) : "No UHVI run for this city yet – run the heat analysis first (city panel)."}
          </div>

          {canEdit ? (
            <div className="mt-3 flex flex-wrap gap-2">
              <button type="button" disabled={!run || !valid || running} onClick={() => submit("vulnerability")}
                className="inline-flex items-center gap-1.5 rounded-lg bg-orange-600 px-3 py-1.5 text-sm text-white hover:bg-orange-700 disabled:opacity-50">
                {running && jobKind === "vulnerability" ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
                Recompute UHVI
              </button>
              <button type="button" disabled={!run || running} onClick={() => submit("sensitivity")}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-800 hover:bg-slate-50 disabled:opacity-50">
                {running && jobKind === "sensitivity" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Scale className="h-4 w-4" />}
                Test sensitivity of the map
              </button>
            </div>
          ) : (
            <button type="button" onClick={onRequestLogin}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-800 hover:bg-slate-50">
              <LogIn className="h-4 w-4" /> Log in as an analyst to change the model
            </button>
          )}
          <p className="mt-2 text-[11px] text-slate-500">
            Recomputing reuses the stored component scores (seconds) and becomes the run shown on the map. Earlier runs stay stored.
          </p>
          {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
        </section>
      </div>

      {jobId !== null && (
        <section className="mt-3 rounded-xl border border-slate-200 bg-white p-3 text-xs" aria-live="polite">
          <p className="mb-1 flex items-center gap-1.5 font-medium text-slate-800">
            {status === "succeeded" ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : status === "failed"
              ? <XCircle className="h-4 w-4 text-red-600" /> : <Loader2 className="h-4 w-4 animate-spin" />}
            {jobKind === "sensitivity" ? "Sensitivity test" : "Recompute"} · job #{jobId}: {status ?? "queued"}
          </p>
          {job.data?.error_message && <p className="text-red-700">{job.data.error_message}</p>}
          {status === "succeeded" && jobKind === "vulnerability" && summary?.class_counts && (
            <p className="text-slate-700">
              New run: mean UHVI {fmtNumber(summary.mean_uhvi ?? null, 1)} ·{" "}
              {Object.entries(summary.class_counts).map(([c, n]) => `${c} ${n}`).join(" · ")}. The map and dashboard now show it.
            </p>
          )}
          {status === "succeeded" && jobKind === "sensitivity" && summary?.mean_class_stability !== undefined && (
            <div className="text-slate-700">
              <p>
                {Math.round(summary.mean_class_stability * 100)} % of cells keep their class under random weightings (±~0.07);{" "}
                {Math.round((summary.robust_unit_share ?? 0) * 100)} % keep it in at least 80 % of draws. Ranking vs. the original:
                Spearman ρ {fmtNumber(summary.spearman_median ?? null, 3)}.
                {summary.high_retained_median != null && ` ${Math.round(summary.high_retained_median * 100)} % of High/Very High cells stay high.`}
              </p>
              {summary.one_at_a_time && (
                <table className="mt-2 text-left tabular-nums">
                  <caption className="mb-1 text-left text-slate-500">Changing one weight by ±0.1 – share of cells that change class</caption>
                  <tbody>
                    {summary.one_at_a_time.map((r) => (
                      <tr key={r.component}>
                        <td className="pr-3">{r.name}</td>
                        <td className="pr-3">+0.1: {Math.round((r.changed_share_plus ?? 0) * 100)} %</td>
                        <td>−0.1: {Math.round((r.changed_share_minus ?? 0) * 100)} %</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <p className="mt-1">Map it with the “Class robustness” layer.</p>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
