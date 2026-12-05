import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";

import { fmtDate } from "../lib/format";

export interface DayData {
  temperature: boolean;
  vegetation: boolean;
  /** Words for screen readers and the tooltip, e.g. "day temp., vegetation". */
  label: string;
}

const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"];
const monthName = (month: string) => new Date(`${month}-15`).toLocaleDateString("en-GB", { month: "long", year: "numeric" });

function shift(month: string, by: number) {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y!, m! - 1 + by, 1)).toISOString().slice(0, 7);
}

/** A month calendar in which only days with satellite data can be chosen.
 * `days` is keyed by ISO date and must not be empty. */
export default function DateCalendar({ days, selected, onSelect }: {
  days: Map<string, DayData>; selected: string | null; onSelect: (date: string) => void;
}) {
  const sorted = [...days.keys()].sort();
  const first = sorted[0]!.slice(0, 7);
  const last = sorted[sorted.length - 1]!.slice(0, 7);
  const [viewed, setViewed] = useState<string | null>(null);
  const month = viewed ?? selected?.slice(0, 7) ?? last;

  const [year, m] = month.split("-").map(Number);
  const length = new Date(Date.UTC(year!, m!, 0)).getUTCDate();
  const blanks = (new Date(Date.UTC(year!, m! - 1, 1)).getUTCDay() + 6) % 7; // weeks start on Monday
  const count = sorted.filter((d) => d.startsWith(month)).length;
  const arrow = "rounded p-1 text-slate-600 hover:bg-slate-100 disabled:text-slate-300 disabled:hover:bg-transparent";

  return (
    <div className="rounded-lg border border-slate-200 p-2" role="group" aria-label="Satellite date">
      <div className="mb-1 flex items-center justify-between">
        <button type="button" className={arrow} aria-label="Previous month" disabled={month <= first} onClick={() => setViewed(shift(month, -1))}>
          <ChevronLeft className="h-4 w-4" />
        </button>
        <span className="text-sm font-medium text-slate-800" aria-live="polite">{monthName(month)}</span>
        <button type="button" className={arrow} aria-label="Next month" disabled={month >= last} onClick={() => setViewed(shift(month, 1))}>
          <ChevronRight className="h-4 w-4" />
        </button>
      </div>
      <div className="grid grid-cols-7 gap-0.5 text-center text-xs tabular-nums">
        {WEEKDAYS.map((d) => <span key={d} className="text-[10px] text-slate-400" aria-hidden>{d}</span>)}
        {Array.from({ length: blanks }, (_, i) => <span key={`b${i}`} />)}
        {Array.from({ length }, (_, i) => {
          const date = `${month}-${String(i + 1).padStart(2, "0")}`;
          const data = days.get(date);
          const on = date === selected;
          return (
            <button key={date} type="button" disabled={!data} aria-pressed={data ? on : undefined}
              aria-label={`${fmtDate(date)} · ${data ? data.label : "no data"}`} title={data?.label}
              onClick={() => { setViewed(null); onSelect(date); }}
              className={`flex h-8 flex-col items-center justify-center rounded ${on ? "bg-slate-900 font-semibold text-white"
                : data ? "bg-slate-100 font-medium text-slate-900 hover:bg-orange-100" : "text-slate-300"}`}>
              <span className="leading-none">{i + 1}</span>
              <span className="mt-0.5 flex h-1.5 gap-0.5" aria-hidden>
                {data?.temperature && <span className="h-1.5 w-1.5 rounded-full bg-orange-500" />}
                {data?.vegetation && <span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />}
              </span>
            </button>
          );
        })}
      </div>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 text-[11px] text-slate-500">
        <span className="flex items-center gap-1"><span className="h-1.5 w-1.5 rounded-full bg-orange-500" />Temperature</span>
        <span className="flex items-center gap-1"><span className="h-1.5 w-1.5 rounded-full bg-emerald-600" />Vegetation</span>
        <span className="ml-auto">{count === 0 ? "No usable pass" : `${count} day${count === 1 ? "" : "s"}`} this month</span>
      </p>
    </div>
  );
}
