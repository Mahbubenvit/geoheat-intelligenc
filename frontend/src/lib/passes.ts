/** Every satellite date known for a city: analysed passes plus the year-round history. */
import { useCityHeat, useCityHistory, useCityVegetation } from "../api/hooks";
import type { HistoryPass, TemperatureStat, VegetationStat } from "../api/types";

/** Real measurements hide synthetic ones, so the two are never listed together. */
function preferReal<T extends { is_sample: boolean }>(rows: T[]): T[] {
  const real = rows.filter((r) => !r.is_sample);
  return real.length ? real : rows;
}

export type Source = { satellite: string | null; sensor: string | null; spatial_resolution_m: number | null };
type Fields<T, K extends keyof T> = Pick<T, K> & { key: string; provenance: Source };
export type Temperature = Fields<TemperatureStat, "time_of_day" | "observation_date" | "mean_lst_c" | "min_lst_c" | "max_lst_c" | "valid_pixel_fraction" | "is_sample">;
export type Vegetation = Fields<VegetationStat, "observation_date" | "mean_ndvi" | "vegetation_percentage" | "ndvi_vegetation_threshold" | "valid_pixel_fraction" | "is_sample">;

const historySource = (h: HistoryPass): Source => ({ satellite: h.satellite, sensor: h.sensor, spatial_resolution_m: h.resolution_m });

const fromHistoryTemperature = (h: HistoryPass): Temperature => ({
  key: h.scene_id, time_of_day: "day", observation_date: h.date, mean_lst_c: h.mean_lst_c ?? null,
  min_lst_c: h.min_lst_c ?? null, max_lst_c: h.max_lst_c ?? null, valid_pixel_fraction: h.valid_pixel_fraction,
  is_sample: false, provenance: historySource(h),
});

const fromHistoryVegetation = (h: HistoryPass): Vegetation => ({
  key: h.scene_id, observation_date: h.date, mean_ndvi: h.mean_ndvi ?? null,
  vegetation_percentage: h.vegetation_percentage ?? null, ndvi_vegetation_threshold: h.ndvi_threshold ?? 0.3,
  valid_pixel_fraction: h.valid_pixel_fraction, is_sample: false, provenance: historySource(h),
});

/** Analysed passes win over history entries for the same satellite and day. */
function merge<T extends { observation_date: string; provenance: Source }>(analysed: T[], history: T[]): T[] {
  const id = (r: T) => `${r.observation_date} ${r.provenance.satellite?.toLowerCase()}`;
  const have = new Set(analysed.map(id));
  return preferReal([...analysed, ...history.filter((r) => !have.has(id(r)))] as (T & { is_sample: boolean })[]);
}

export function usePasses(cityId: number | null) {
  const heatQuery = useCityHeat(cityId);
  const vegQuery = useCityVegetation(cityId);
  const historyQuery = useCityHistory(cityId);
  const history = historyQuery.data ?? [];
  const heat = merge<Temperature>(
    (heatQuery.data?.items ?? []).map((t) => ({ ...t, key: `${t.id}` })),
    history.filter((h) => h.kind === "temperature").map(fromHistoryTemperature));
  const veg = merge<Vegetation>(
    (vegQuery.data?.items ?? []).map((v) => ({ ...v, key: `${v.id}` })),
    history.filter((h) => h.kind === "vegetation").map(fromHistoryVegetation));
  return {
    heat, veg,
    dates: [...new Set([...heat, ...veg].map((r) => r.observation_date))].sort().reverse(),
    loading: heatQuery.isLoading || vegQuery.isLoading || historyQuery.isLoading,
    failed: heatQuery.isError || vegQuery.isError || historyQuery.isError,
  };
}

export interface SelectedDay {
  date: string;
  /** Daytime temperature, finest sensor first; undefined if none that day. */
  heat: Temperature | undefined;
  veg: Vegetation | undefined;
}

/** The values of the date in the URL, or null when showing the latest analysis. */
export function selectDay(passes: ReturnType<typeof usePasses>, date: string | null): SelectedDay | null {
  if (!date || !passes.dates.includes(date)) return null;
  const finest = <T extends { provenance: Source }>(rows: T[]) =>
    [...rows].sort((a, b) => (a.provenance.spatial_resolution_m ?? 1e9) - (b.provenance.spatial_resolution_m ?? 1e9))[0];
  return {
    date,
    heat: finest(passes.heat.filter((t) => t.observation_date === date && t.time_of_day === "day")),
    veg: finest(passes.veg.filter((v) => v.observation_date === date)),
  };
}
