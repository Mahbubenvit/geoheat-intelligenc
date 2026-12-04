/** Display helpers. Missing values render as "No data" – never as 0. */
import type { UhviClass } from "../api/types";

export const NO_DATA = "No data";

const nf = (digits: number) => new Intl.NumberFormat("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: digits });

type Num = number | null | undefined;
/** One definition of "missing" for every formatter: null, undefined or NaN. */
export const isMissing = (v: Num): v is null | undefined => v === null || v === undefined || Number.isNaN(v);

export const fmtNumber = (v: Num, digits = 0) => (isMissing(v) ? NO_DATA : nf(digits).format(v));
export const fmtCompact = (v: Num) =>
  isMissing(v) ? NO_DATA : new Intl.NumberFormat("en-GB", { notation: "compact", maximumFractionDigits: 1 }).format(v);
export const fmtTemp = (v: Num) => (isMissing(v) ? NO_DATA : `${fmtNumber(v, 1)} °C`);
export const fmtSignedTemp = (v: Num) =>
  isMissing(v) ? NO_DATA : `${v > 0 ? "+" : v < 0 ? "−" : "±"}${fmtNumber(Math.abs(v), 1)} °C`;
export const fmtArea = (v: Num) => (isMissing(v) ? NO_DATA : `${fmtNumber(v, v < 10 ? 2 : 1)} km²`);
export const fmtNdvi = (v: Num) => (isMissing(v) ? NO_DATA : fmtNumber(v, 2));
export const fmtPercent = (v: Num) => (isMissing(v) ? NO_DATA : `${fmtNumber(v, 0)} %`);

export function fmtDate(iso: string | null | undefined): string {
  if (!iso) return NO_DATA;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

// --- UHVI classes (must match backend app/gis/uhvi.py) ----------------------
export const UHVI_CLASSES: UhviClass[] = ["Very Low", "Low", "Moderate", "High", "Very High"];
export const UHVI_BREAKS = [20, 40, 60, 80] as const;
/** ColorBrewer OrRd 5-class: sequential, print- and colour-blind-friendly. */
export const UHVI_COLORS: Record<UhviClass, string> = {
  "Very Low": "#fef0d9",
  Low: "#fdcc8a",
  Moderate: "#fc8d59",
  High: "#e34a33",
  "Very High": "#b30000",
};
export const NO_DATA_COLOR = "#cbd5e1";

/** UHVI components: names and qualitative colours (Okabe–Ito, colour-blind safe). */
export const COMPONENT_NAMES: Record<string, string> = {
  H: "Heat exposure", P: "Population density", G: "Lack of vegetation", B: "Built-up surface", S: "Social sensitivity",
};
export const COMPONENT_COLORS: Record<string, string> = {
  H: "#D55E00", P: "#CC79A7", G: "#009E73", B: "#56B4E9", S: "#E69F00",
};
/** Class robustness from the sensitivity test: unstable (red) → robust (blue). */
export const STABILITY_RAMP: [string, string, string] = ["#d7191c", "#fdae61", "#2c7bb6"];

/** Class ranges for a run's breaks, e.g. ["< 17.7", "17.7–36.0", …, "≥ 69.5"]. */
export function classRanges(breaks: readonly number[]): string[] {
  const f = (v: number) => fmtNumber(v, 1);
  return [`< ${f(breaks[0]!)}`, ...breaks.slice(1).map((b, i) => `${f(breaks[i]!)}–${f(b)}`), `≥ ${f(breaks[breaks.length - 1]!)}`];
}

export const METHOD_LABELS: Record<string, string> = {
  equal_interval: "equal intervals", quantile: "quantiles (20 % each)", jenks: "natural breaks (Jenks)",
};

export function classifyUhvi(v: Num): UhviClass | null {
  if (isMissing(v)) return null;
  const i = UHVI_BREAKS.findIndex((b) => v < b);
  return UHVI_CLASSES[i === -1 ? 4 : i] ?? null;
}

/** Sequential ramps for 0–100 component scores and population (low → high). */
export const HEAT_RAMP: [string, string, string] = ["#ffffb2", "#fd8d3c", "#bd0026"];
export const VEG_RAMP: [string, string, string] = ["#1a9850", "#fee08b", "#a6611a"];
export const POP_RAMP: [string, string, string] = ["#f1eef6", "#9ebcda", "#6e016b"];
