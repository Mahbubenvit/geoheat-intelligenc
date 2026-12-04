import { ArrowRight, Loader2 } from "lucide-react";
import { useState } from "react";

import { api } from "../api/client";
import type { CitySearchHit } from "../api/types";

const EXAMPLES: { q: string; country: string; label: string }[] = [
  { q: "Dresden", country: "DEU", label: "Dresden" },
  { q: "Berlin", country: "DEU", label: "Berlin" },
  { q: "Dhaka", country: "BGD", label: "Dhaka" },
  { q: "London", country: "GBR", label: "London" },
  { q: "New York", country: "USA", label: "New York" },
  { q: "Tokyo", country: "JPN", label: "Tokyo" },
  { q: "Delhi", country: "IND", label: "Delhi" },
  { q: "Singapore", country: "SGP", label: "Singapore" },
];

export default function WelcomePanel({ onSelectCity }: { onSelectCity: (id: number) => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const pick = async (ex: (typeof EXAMPLES)[number]) => {
    setBusy(ex.q);
    setError(null);
    try {
      const hits = await api.get<CitySearchHit[]>("/api/cities/search", { q: ex.q, country: ex.country, limit: 1 });
      if (hits[0]) onSelectCity(hits[0].id);
      else setError(`${ex.label} not found in the city database`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex h-full flex-col overflow-y-auto p-5">
      <h2 className="text-lg font-semibold text-slate-900">Urban heat, worldwide</h2>
      <p className="mt-1 text-sm text-slate-600">
        Search any of ~7,300 cities or click one on the map to see land surface temperature, vegetation, population
        exposure and the Urban Heat Vulnerability Index – with dates, sources and uncertainty for every number.
      </p>
      <h3 className="mt-5 text-xs font-semibold uppercase tracking-wide text-slate-500">Example cities</h3>
      <ul className="mt-2 grid grid-cols-2 gap-1.5">
        {EXAMPLES.map((ex) => (
          <li key={ex.q}>
            <button onClick={() => pick(ex)} disabled={busy !== null}
              className="group flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-left text-sm hover:border-orange-300 hover:bg-orange-50 disabled:opacity-60">
              {ex.label}
              {busy === ex.q ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ArrowRight className="h-3.5 w-3.5 text-slate-300 group-hover:text-orange-500" />}
            </button>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="mt-2 text-sm text-red-600">{error}</p>}
      <div className="mt-5 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
        <p className="font-semibold text-slate-700">Data status</p>
        <p className="mt-1">City locations and populations come from Natural Earth. Satellite-derived results are added per
          city by the processing pipeline (Stages 5–6). Until then, only <b>Dresden</b> has <b>sample (synthetic)</b> analysis
          data for development – clearly labelled wherever it appears.</p>
      </div>
    </div>
  );
}
