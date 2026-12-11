/** Friendly aliases for the generated OpenAPI types (src/api/schema.ts).
 *  Regenerate the schema after backend changes:  npm run gen:api  */
import type { components } from "./schema";

type S = components["schemas"];
export type CityOut = S["CityOut"];
export type CitySearchHit = S["CitySearchHit"];
export type CityDetail = S["CityDetail"];
export type CityStatistics = S["CityStatistics"];
export type CityComparison = S["CityComparison"];
export type AnalysedCity = S["AnalysedCity"];
export type SocialIndicator = S["SocialIndicatorOut"];
export type SceneList = S["SceneList"];
export type ScenePass = S["ScenePass"];
export type HeatSummary = S["HeatSummary"];
export type TemperatureStat = S["TemperatureStatOut"];
export type VegetationStat = S["VegetationStatOut"];
export type HistoryPass = S["HistoryPass"];
export type LstModelReport = S["LstModelReport"];
export type UserOut = S["UserOut"];
export type JobOut = S["JobOut"];
export type IngestParams = S["IngestParams"];
export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export type UhviClass = "Very Low" | "Low" | "Moderate" | "High" | "Very High";

/** GeoJSON as returned by the API (RFC 7946 + a `metadata` foreign member). */
export interface ApiFeature<P = object> {
  type: "Feature";
  id?: number | string | null;
  geometry: GeoJSON.Geometry | null;
  properties: P;
}
export interface ApiFeatureCollection<P = object> {
  type: "FeatureCollection";
  features: ApiFeature<P>[];
  metadata: { total?: number; is_sample?: boolean; message?: string; [k: string]: unknown };
}

export interface VulnerabilityProps {
  heat_score: number | null;
  population_score: number | null;
  vegetation_score: number | null;
  builtup_score: number | null;
  social_score?: number | null;
  final_uhvi: number | null;
  classification: UhviClass | null;
  dominant_component?: "H" | "P" | "G" | "B" | "S" | null;
  class_stability?: number | null;
  is_sample: boolean;
}

/** `metadata` of /cities/{id}/vulnerability (the run's model). */
export interface UhviRunMeta {
  model_version?: string | null;
  weights?: Record<string, number> | null;
  classification_method?: string | null;
  class_breaks?: number[] | null;
  sensitivity_tested?: boolean;
  is_sample?: boolean;
}
export interface PopulationProps {
  population_count: number | null;
  cell_resolution_m: number | null;
  is_sample: boolean;
}
export interface GreenSpaceProps {
  name: string | null;
  green_space_type: string;
  area_m2: number;
  is_public: boolean | null;
  source: string;
  is_sample: boolean;
}

// ----------------------------------------------------------------------------- dashboard (Stage 8)
export interface HistBin { x0: number; x1: number; count: number; class?: UhviClass | null }
export interface Histogram { step: number; n: number; nodata: number; bins: HistBin[] }
export interface TempPoint {
  date: string; time_of_day: "day" | "night"; sensor: string; resolution_m: number;
  mean_c: number | null; min_c: number | null; max_c: number | null; median_c: number | null;
  baseline_c: number | null; hotspot_area_km2: number | null; valid_pixel_fraction: number | null; is_sample: boolean;
}
export interface VegPoint {
  date: string; sensor: string | null; mean_ndvi: number | null; vegetation_percentage: number | null;
  low_vegetation_area_km2: number | null; valid_pixel_fraction: number | null; is_sample: boolean;
}
export interface ClassRow {
  class: UhviClass | "No data"; cells: number; area_km2: number | null; population: number | null;
  population_share: number | null; mean_lst_c: number | null; mean_ndvi: number | null;
  contribution: Record<string, number | null> | null;
}
export interface Hotspot {
  id: number; lon: number; lat: number; uhvi: number; class: UhviClass; lst_day_c: number | null; ndvi: number | null;
  population: number | null; builtup_pct: number | null; driver: string | null; class_stability: number | null;
}
export interface Dashboard {
  city_id: number;
  run: {
    model_version: string; weights: Record<string, number>; classification_method: string; class_breaks: number[];
    analysis_date: string; analysis_job_id: number | null; units: number; scored_units: number; is_sample: boolean;
    has_inputs: boolean; sensitivity_tested: boolean;
  } | null;
  timeseries: { temperature: TempPoint[]; vegetation: VegPoint[] };
  histograms: { lst_day_c: Histogram | null; ndvi: Histogram | null; uhvi: Histogram | null } | null;
  lst_vs_ndvi: {
    points: { ndvi: number; lst: number; builtup_pct: number | null; class: string }[];
    sampled: boolean; total_points: number;
    regression: { slope: number; intercept: number; r: number; r2: number; n: number } | null;
    lst_change_per_0_1_ndvi: number | null;
  } | null;
  lst_by_builtup: { x0: number; x1: number; n: number; mean_lst_c: number | null; p25_lst_c: number | null; p75_lst_c: number | null }[] | null;
  by_class: ClassRow[] | null;
  population_total: number | null;
  drivers: { component: string; name: string; cells: number }[] | null;
  hotspots: Hotspot[] | null;
  notes: string[];
}
export interface UhviModel {
  components: Record<string, string>;
  default_weights: Record<string, number>;
  presets: Record<string, Record<string, number>>;
  classification_methods: string[];
  classes: string[];
  equal_interval_breaks: number[];
  caveat: string;
}

// ----------------------------------------------------------------------------- planner / reports (Stage 9)
export interface Measure { title: string; detail: string; driver: string; reference: string }
export interface ZoneProps {
  rank: number; cells: number; area_km2: number | null; very_high_cells: number; population: number | null;
  priority_score: number | null; mean_uhvi: number | null; mean_lst_c: number | null; mean_ndvi: number | null;
  mean_builtup_pct: number | null; mean_class_stability: number | null; driver: string | null;
  driver_name: string | null; driver_shares: Record<string, number>; measures: Measure[]; lon: number; lat: number;
}
export interface ZonesMeta {
  zones_total: number; min_cells: number; high_cells: number; isolated_high_cells: number; selection: string;
  uhvi_threshold: number | null; ranking: string; caveat: string; references: Record<string, string>;
  population_in_zones?: number | null; area_in_zones_km2?: number | null;
  run: { model_version: string; classification_method: string; weights: Record<string, number>;
    analysis_date: string; is_sample: boolean } | null;
}
export interface ZoneCollection {
  type: "FeatureCollection";
  features: { type: "Feature"; id: number; geometry: GeoJSON.Geometry; properties: ZoneProps }[];
  metadata: ZonesMeta;
}
export type ReportOut = S["ReportOut"];
