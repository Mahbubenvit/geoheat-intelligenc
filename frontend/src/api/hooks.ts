/** React Query hooks – one per API resource. Cached per key; refetch on change. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type {
  AnalysedCity,
  ApiFeatureCollection,
  CityComparison,
  CityDetail,
  CityOut,
  CitySearchHit,
  CityStatistics,
  Dashboard,
  GreenSpaceProps,
  HistoryPass,
  JobOut,
  LstModelReport,
  Page,
  PopulationProps,
  ReportOut,
  SceneList,
  SocialIndicator,
  TemperatureStat,
  UhviModel,
  VegetationStat,
  VulnerabilityProps,
  ZoneCollection,
} from "./types";

export type BBox = [number, number, number, number];

export function useCitySearch(q: string) {
  const term = q.trim();
  return useQuery({
    queryKey: ["city-search", term.toLowerCase()],
    queryFn: ({ signal }) => api.get<CitySearchHit[]>("/api/cities/search", { q: term, limit: 8 }, signal),
    enabled: term.length >= 2,
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
  });
}

/** Largest cities inside the current map view (progressively more as you zoom in). */
export function useCitiesInView(bbox: BBox | null) {
  return useQuery({
    queryKey: ["cities-in-view", bbox],
    queryFn: ({ signal }) =>
      api.get<Page<CityOut>>("/api/cities", { bbox: bbox!.join(","), limit: 200, sort: "population" }, signal),
    enabled: bbox !== null,
    staleTime: 10 * 60_000,
    placeholderData: keepPreviousData,
  });
}

export function useCity(id: number | null) {
  return useQuery({
    queryKey: ["city", id],
    queryFn: ({ signal }) => api.get<CityDetail>(`/api/cities/${id}`, undefined, signal),
    enabled: id !== null,
  });
}

export function useCityStatistics(id: number | null) {
  return useQuery({
    queryKey: ["city-statistics", id],
    queryFn: ({ signal }) => api.get<CityStatistics>(`/api/cities/${id}/statistics`, undefined, signal),
    enabled: id !== null,
  });
}

/** Largest page the statistics endpoints allow; results are newest first. */
const STATS_LIMIT = 200;

/** Temperature statistics for every stored satellite pass. */
export function useCityHeat(id: number | null) {
  return useQuery({
    queryKey: ["city-heat", id],
    queryFn: ({ signal }) => api.get<Page<TemperatureStat>>(`/api/cities/${id}/heat`, { limit: STATS_LIMIT }, signal),
    enabled: id !== null,
  });
}

/** Vegetation (NDVI) statistics for every stored satellite pass. */
export function useCityVegetation(id: number | null) {
  return useQuery({
    queryKey: ["city-vegetation", id],
    queryFn: ({ signal }) => api.get<Page<VegetationStat>>(`/api/cities/${id}/vegetation`, { limit: STATS_LIMIT }, signal),
    enabled: id !== null,
  });
}

/** Year-round passes (numbers only), filled in by `python -m scripts.backfill`. */
export function useCityHistory(id: number | null) {
  return useQuery({
    queryKey: ["city-history", id],
    queryFn: ({ signal }) => api.get<HistoryPass[]>(`/api/cities/${id}/history`, undefined, signal),
    enabled: id !== null,
  });
}

const FEATURE_LIMIT = 5000;
/** Safety cap: beyond this a city needs vector tiles (Stage 10), not GeoJSON. */
const MAX_FEATURES = 30_000;

/** Fetch every page of a GeoJSON endpoint (the API returns at most 5000 per page;
 * a 250 m UHVI grid for a large city has more cells than that). */
export async function fetchAllFeatures<P>(path: string, signal?: AbortSignal): Promise<ApiFeatureCollection<P>> {
  const first = await api.get<ApiFeatureCollection<P>>(path, { limit: FEATURE_LIMIT, offset: 0 }, signal);
  const total = Math.min(Number(first.metadata?.total ?? first.features.length), MAX_FEATURES);
  const features = [...first.features];
  while (features.length < total && first.features.length > 0) {
    const page = await api.get<ApiFeatureCollection<P>>(path, { limit: FEATURE_LIMIT, offset: features.length }, signal);
    if (page.features.length === 0) break;
    features.push(...page.features);
  }
  return { ...first, features, metadata: { ...first.metadata, fetched: features.length } };
}

export function useVulnerability(id: number | null) {
  return useQuery({
    queryKey: ["vulnerability", id],
    queryFn: ({ signal }) =>
      fetchAllFeatures<VulnerabilityProps>(`/api/cities/${id}/vulnerability`, signal),
    enabled: id !== null,
  });
}

export function usePopulation(id: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ["population", id],
    queryFn: ({ signal }) =>
      fetchAllFeatures<PopulationProps>(`/api/cities/${id}/population`, signal),
    enabled: id !== null && enabled,
  });
}

export function useGreenSpaces(id: number | null, enabled: boolean) {
  return useQuery({
    queryKey: ["green-spaces", id],
    queryFn: ({ signal }) =>
      api.get<ApiFeatureCollection<GreenSpaceProps>>(`/api/cities/${id}/green-spaces`, { limit: FEATURE_LIMIT }, signal),
    enabled: id !== null && enabled,
  });
}

/** Poll a background job every 2 s until it finishes. */
export function useJob(id: number | null) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: ({ signal }) => api.get<JobOut>(`/api/analysis/jobs/${id}`, undefined, signal),
    enabled: id !== null,
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed", "cancelled"].includes(q.state.data.status) ? false : 2000),
  });
}

export function useDashboard(id: number | null, enabled = true) {
  return useQuery({
    queryKey: ["dashboard", id],
    queryFn: ({ signal }) => api.get<Dashboard>(`/api/cities/${id}/dashboard`, undefined, signal),
    enabled: id !== null && enabled,
  });
}

/** Most cities the comparison page shows at once (matches the API). */
export const MAX_COMPARE = 10;

/** Cities that have processed results, for quick picking in the comparison. */
export function useAnalysedCities() {
  return useQuery({
    queryKey: ["analysed-cities"],
    queryFn: ({ signal }) => api.get<AnalysedCity[]>("/api/cities/analysed", undefined, signal),
    staleTime: 60_000,
  });
}

export function useCompare(ids: number[]) {
  const key = [...ids].sort((a, b) => a - b).join(",");
  return useQuery({
    queryKey: ["compare", key],
    queryFn: ({ signal }) => api.get<CityComparison>("/api/cities/compare", { ids: ids.join(",") }, signal),
    enabled: ids.length >= 2 && ids.length <= MAX_COMPARE,
    placeholderData: keepPreviousData,
  });
}

export function useAiModel(id: number | null) {
  return useQuery({
    queryKey: ["ai-model", id],
    queryFn: ({ signal }) => api.get<LstModelReport | null>(`/api/cities/${id}/ai-model`, undefined, signal),
    enabled: id !== null,
  });
}

export function useUhviModel() {
  return useQuery({
    queryKey: ["uhvi-model"],
    queryFn: ({ signal }) => api.get<UhviModel>("/api/analysis/uhvi-model", undefined, signal),
    staleTime: Infinity,
  });
}

export function useSocialIndicator(id: number | null) {
  return useQuery({
    queryKey: ["social-indicator", id],
    queryFn: ({ signal }) => api.get<SocialIndicator | null>(`/api/cities/${id}/social-indicator`, undefined, signal),
    enabled: id !== null,
  });
}

export function useScenes(cityId: number | null, dataset: string, start: string, end: string, enabled: boolean) {
  return useQuery({
    queryKey: ["scenes", cityId, dataset, start, end],
    queryFn: ({ signal }) => api.get<SceneList>(`/api/cities/${cityId}/scenes`, { dataset, start, end }, signal),
    enabled: cityId !== null && enabled,
    staleTime: 10 * 60_000,
    retry: false,
  });
}

export function usePriorityZones(cityId: number | null, topPercent: number, enabled = true) {
  return useQuery({
    queryKey: ["priority-zones", cityId, topPercent],
    queryFn: ({ signal }) => api.get<ZoneCollection>(`/api/cities/${cityId}/priority-zones`, { top_percent: topPercent }, signal),
    enabled: cityId !== null && enabled,
    placeholderData: keepPreviousData,
  });
}

export function useReports(enabled: boolean) {
  return useQuery({
    queryKey: ["reports"],
    queryFn: ({ signal }) => api.get<Page<ReportOut>>("/api/reports", { limit: 50 }, signal),
    enabled,
  });
}
