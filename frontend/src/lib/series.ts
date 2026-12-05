import type { Dashboard, HistoryPass } from "../api/types";

const platform = (s: string | null) => (s ?? "").replace(/^landsat-/i, "Landsat ").replace(/^sentinel-/i, "Sentinel-");
const key = (date: string, sensor: string | null) => `${date} ${platform(sensor).toLowerCase().replace(/[^a-z0-9]/g, "")}`;

/** Add year-round passes to the analysed time series (analysed values win), oldest first. */
export function withHistory(series: Dashboard["timeseries"], history: HistoryPass[]): Dashboard["timeseries"] {
  const have = new Set([...series.temperature, ...series.vegetation].map((p) => key(p.date, p.sensor)));
  const extra = history.filter((h) => !have.has(key(h.date, h.satellite)));
  const temperature: Dashboard["timeseries"]["temperature"] = extra.filter((h) => h.kind === "temperature").map((h) => ({
    date: h.date, time_of_day: "day", sensor: platform(h.satellite), resolution_m: h.resolution_m,
    mean_c: h.mean_lst_c ?? null, min_c: h.min_lst_c ?? null, max_c: h.max_lst_c ?? null, median_c: null,
    baseline_c: null, hotspot_area_km2: null, valid_pixel_fraction: h.valid_pixel_fraction, is_sample: false,
  }));
  const vegetation: Dashboard["timeseries"]["vegetation"] = extra.filter((h) => h.kind === "vegetation").map((h) => ({
    date: h.date, sensor: platform(h.satellite), mean_ndvi: h.mean_ndvi ?? null,
    vegetation_percentage: h.vegetation_percentage ?? null, low_vegetation_area_km2: null,
    valid_pixel_fraction: h.valid_pixel_fraction, is_sample: false,
  }));
  const byDate = (a: { date: string }, b: { date: string }) => a.date.localeCompare(b.date);
  return {
    temperature: [...series.temperature, ...temperature].sort(byDate),
    vegetation: [...series.vegetation, ...vegetation].sort(byDate),
  };
}
