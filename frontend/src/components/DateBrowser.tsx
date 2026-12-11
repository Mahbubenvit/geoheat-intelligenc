import { CalendarSearch } from "lucide-react";
import { fmtDate, fmtNdvi, fmtNumber, fmtPercent, fmtTemp } from "../lib/format";
import { type Source, type Temperature, usePasses, type Vegetation } from "../lib/passes";
import { useHashParam } from "../lib/useHashState";
import DateCalendar from "./DateCalendar";
import SampleBadge from "./SampleBadge";

function source(p: Source) {
  return `${p.satellite} ${p.sensor} · ${fmtNumber(p.spatial_resolution_m)} m`;
}

function Values({ title, sample, note, rows }: { title: string; sample: boolean; note: string; rows: [string, string][] }) {
  return (
    <div className="mt-2" data-testid="date-values">
      <p className="flex items-center justify-between text-sm font-medium text-slate-700">{title} {sample && <SampleBadge />}</p>
      <dl>
        {rows.map(([label, value]) => (
          <div key={label} className="flex items-baseline justify-between gap-3 py-0.5 text-sm">
            <dt className="text-slate-500">{label}</dt>
            <dd className={`text-right tabular-nums ${value === "No data" ? "text-slate-300" : "font-medium text-slate-900"}`}>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-[11px] text-slate-400">{note}</p>
    </div>
  );
}

const temperature = (t: Temperature) => (
  <Values
    key={`t${t.key}`}
    title={`${t.time_of_day === "day" ? "Day" : "Night"} surface temperature`}
    sample={t.is_sample}
    note={source(t.provenance)}
    rows={[
      ["Mean", fmtTemp(t.mean_lst_c)],
      ["Range", t.min_lst_c == null ? "No data" : `${fmtTemp(t.min_lst_c)} – ${fmtTemp(t.max_lst_c)}`],
      ["Usable pixels", fmtPercent(t.valid_pixel_fraction == null ? null : t.valid_pixel_fraction * 100)],
    ]}
  />
);

const vegetation = (v: Vegetation) => (
  <Values
    key={`v${v.key}`}
    title="Vegetation"
    sample={v.is_sample}
    note={source(v.provenance)}
    rows={[
      ["Mean NDVI", fmtNdvi(v.mean_ndvi)],
      [`Vegetated (NDVI ≥ ${v.ndvi_vegetation_threshold})`, fmtPercent(v.vegetation_percentage)],
      ["Usable pixels", fmtPercent(v.valid_pixel_fraction == null ? null : v.valid_pixel_fraction * 100)],
    ]}
  />
);

/** The row closest in time to `date` (the earlier one on a tie). */
function nearest<T extends { observation_date: string }>(rows: T[], date: string): T | undefined {
  const gap = (r: T) => Math.abs(Date.parse(r.observation_date) - Date.parse(date));
  return [...rows].sort((a, b) => gap(a) - gap(b) || a.observation_date.localeCompare(b.observation_date))[0];
}

/** Says a value is missing and offers the closest date that has it – never borrows the value. */
function Missing({ what, near, value, onSelect }: { what: string; near: string | undefined; value: string; onSelect: (date: string) => void }) {
  return (
    <div className="mt-2 text-sm">
      <p className="text-slate-400">{what}: no data for this date.</p>
      {near && (
        <p className="text-xs text-slate-600">
          Nearest:{" "}
          <button type="button" onClick={() => onSelect(near)} className="font-medium text-orange-700 underline">{fmtDate(near)}</button>
          {" "}({value})
        </p>
      )}
    </div>
  );
}

/** Pick any satellite date already processed for the city and read that day's values.
 * Read-only and open to everyone: it never downloads or recomputes anything. */
export default function DateBrowser({ cityId }: { cityId: number }) {
  const { heat, veg, dates, loading, failed } = usePasses(cityId);
  const [chosen, setChosen] = useHashParam("date");
  const date = chosen && dates.includes(chosen) ? chosen : null;

  const kinds = (d: string) =>
    [
      heat.some((t) => t.observation_date === d && t.time_of_day === "day") && "day temp.",
      heat.some((t) => t.observation_date === d && t.time_of_day === "night") && "night temp.",
      veg.some((v) => v.observation_date === d) && "vegetation",
    ].filter(Boolean).join(", ");

  const dayHeat = heat.filter((t) => t.observation_date === date);
  const dayVeg = veg.filter((v) => v.observation_date === date);
  const nearHeat = date ? nearest(heat.filter((t) => t.time_of_day === "day" && t.mean_lst_c != null), date) : undefined;
  const nearVeg = date ? nearest(veg.filter((v) => v.mean_ndvi != null), date) : undefined;

  return (
    <section className="border-t border-slate-100 py-3" aria-labelledby="dates-h">
      <h3 id="dates-h" className="mb-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
        <CalendarSearch className="h-3.5 w-3.5" aria-hidden /> Browse by date
      </h3>
      {loading ? <p className="text-sm text-slate-400">Loading dates…</p>
        : failed && dates.length === 0 ? <p className="text-sm text-slate-400">Dates could not be loaded.</p>
        : dates.length === 0 ? <p className="text-sm text-slate-400">No processed satellite dates yet.</p>
        : (
          <>
            <DateCalendar
              days={new Map(dates.map((d) => [d, {
                temperature: heat.some((t) => t.observation_date === d),
                vegetation: veg.some((v) => v.observation_date === d),
                label: kinds(d),
              }]))}
              selected={date}
              onSelect={setChosen}
            />
            {date !== null && (
              <button type="button" onClick={() => setChosen(null)} className="mt-1 text-xs font-medium text-orange-700 underline">
                Show latest analysis
              </button>
            )}
            {date === null ? <p className="mt-2 text-xs text-slate-500">Pick a marked day to update the top cards and mark it on the charts.</p> : (
              <>
                {dayHeat.map(temperature)}
                {dayHeat.length === 0 && (
                  <Missing what="Surface temperature" near={nearHeat?.observation_date} value={fmtTemp(nearHeat?.mean_lst_c)} onSelect={setChosen} />
                )}
                {dayVeg.map(vegetation)}
                {dayVeg.length === 0 && (
                  <Missing what="Vegetation" near={nearVeg?.observation_date} value={`NDVI ${fmtNdvi(nearVeg?.mean_ndvi)}`} onSelect={setChosen} />
                )}
              </>
            )}
            {failed && <p className="mt-1 text-xs text-slate-400">Some values could not be loaded.</p>}
          </>
        )}
    </section>
  );
}
