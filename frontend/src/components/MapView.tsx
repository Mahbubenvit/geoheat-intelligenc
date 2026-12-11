import "maplibre-gl/dist/maplibre-gl.css";

import {
  type ExpressionSpecification,
  type GeoJSONSource,
  type MapLayerMouseEvent,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
  type StyleSpecification,
} from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef, useState } from "react";

import type { BBox } from "../api/hooks";
import type { ApiFeatureCollection, CityOut } from "../api/types";
import {
  COMPONENT_COLORS, COMPONENT_NAMES, fmtCompact, fmtNumber, HEAT_RAMP, NO_DATA, NO_DATA_COLOR, POP_RAMP, STABILITY_RAMP,
  UHVI_COLORS, VEG_RAMP,
} from "../lib/format";
import type { MapLayerId } from "../lib/layers";

setWorkerUrl(workerUrl);

const BASEMAP_STYLE = import.meta.env.VITE_BASEMAP_STYLE || "https://tiles.openfreemap.org/styles/positron";
const STYLE_TIMEOUT_MS = 8000;

/** Free, key-less cloud-free Sentinel-2 mosaic of one year (10 m), non-commercial licence. */
const SATELLITE_TILES = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2024_3857/default/g/{z}/{y}/{x}.jpg";
const SATELLITE_CREDIT = '<a href="https://s2maps.eu" target="_blank" rel="noreferrer">Sentinel-2 cloudless 2024</a> by EOX '
  + "(contains modified Copernicus Sentinel data 2024), CC BY-NC-SA 4.0";

/** Offline fallback: plain background + graticule, so analysis layers stay usable
 *  when the tile server is unreachable (no internet, corporate proxy, …). */
function graticule(): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (let lon = -180; lon <= 180; lon += 30)
    features.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[lon, -85], [lon, 85]] } });
  for (let lat = -60; lat <= 60; lat += 30)
    features.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[-180, lat], [180, lat]] } });
  return { type: "FeatureCollection", features };
}
const FALLBACK_STYLE: StyleSpecification = {
  version: 8,
  sources: { graticule: { type: "geojson", data: graticule() } },
  layers: [
    { id: "background", type: "background", paint: { "background-color": "#e9eef3" } },
    { id: "graticule", type: "line", source: "graticule", paint: { "line-color": "#cbd5e1", "line-width": 0.6 } },
  ],
};

const EMPTY: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };

// --- paint expressions --------------------------------------------------------
const isNull = (prop: string): ExpressionSpecification => ["==", ["get", prop], null];

const uhviColor: ExpressionSpecification = [
  "match", ["get", "classification"],
  "Very Low", UHVI_COLORS["Very Low"], "Low", UHVI_COLORS.Low, "Moderate", UHVI_COLORS.Moderate,
  "High", UHVI_COLORS.High, "Very High", UHVI_COLORS["Very High"],
  NO_DATA_COLOR,
];
/** 0–100 component score on a sequential ramp; null → grey (never coloured as 0). */
const scoreColor = (prop: string, ramp: [string, string, string]): ExpressionSpecification => [
  "case", isNull(prop), NO_DATA_COLOR,
  ["interpolate", ["linear"], ["get", prop], 0, ramp[0], 50, ramp[1], 100, ramp[2]],
];
/** People per km²: count / cell area, so 250 m and 1 km grids share one scale. */
const popDensity: ExpressionSpecification = [
  "/", ["get", "population_count"],
  ["/", ["*", ["coalesce", ["get", "cell_resolution_m"], 1000], ["coalesce", ["get", "cell_resolution_m"], 1000]], 1e6],
];
const popColor: ExpressionSpecification = [
  "case", isNull("population_count"), NO_DATA_COLOR,
  ["interpolate", ["linear"], popDensity, 0, POP_RAMP[0], 3000, POP_RAMP[1], 10000, POP_RAMP[2]],
];
const driverColor: ExpressionSpecification = [
  "match", ["coalesce", ["get", "dominant_component"], ""],
  ...Object.entries(COMPONENT_COLORS).flat(),
  NO_DATA_COLOR,
] as unknown as ExpressionSpecification;
const stabilityColor: ExpressionSpecification = [
  "case", isNull("class_stability"), NO_DATA_COLOR,
  ["interpolate", ["linear"], ["get", "class_stability"], 0.5, STABILITY_RAMP[0], 0.8, STABILITY_RAMP[1], 1, STABILITY_RAMP[2]],
];

const ANALYSIS_LAYERS: Record<Exclude<MapLayerId, "none" | "population">, ExpressionSpecification> = {
  uhvi: uhviColor,
  driver: driverColor,
  stability: stabilityColor,
  heat: scoreColor("heat_score", HEAT_RAMP),
  vegetation: scoreColor("vegetation_score", VEG_RAMP),
};

interface Props {
  boundary: GeoJSON.Geometry | null | undefined;
  cities: CityOut[];
  selectedCity: Pick<CityOut, "id" | "latitude" | "longitude" | "name"> | null;
  vulnerability: ApiFeatureCollection | undefined;
  population: ApiFeatureCollection | undefined;
  greenSpaces: ApiFeatureCollection | undefined;
  /** Climate Action Planner priority zones, outlined on top of the analysis layer. */
  zones?: ApiFeatureCollection | undefined;
  activeLayer: MapLayerId;
  showGreenSpaces: boolean;
  showCities: boolean;
  showSatellite?: boolean;
  onBoundsChange: (bbox: BBox) => void;
  onSelectCity: (id: number) => void;
  /** Fly to and mark a location (e.g. a hotspot cell from the dashboard); `key` re-triggers. */
  focus?: { lon: number; lat: number; key: number } | null;
}

function clampBBox(b: [number, number, number, number]): BBox {
  let [w, s, e, n] = b;
  if (e - w >= 360 || w < -180 || e > 180) [w, e] = [Math.max(-180, w), Math.min(180, e)];
  if (w >= e) [w, e] = [-180, 180];
  s = Math.max(-90, s);
  n = Math.min(90, n);
  const r = (v: number) => Math.round(v * 100) / 100;
  return [r(w), r(s), r(e), r(n)];
}

function featureBounds(fc: ApiFeatureCollection): [number, number, number, number] | null {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  const visit = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      const [x, y] = c as number[];
      w = Math.min(w, x!); e = Math.max(e, x!); s = Math.min(s, y!); n = Math.max(n, y!);
    } else if (Array.isArray(c)) c.forEach(visit);
  };
  fc.features.forEach((f) => f.geometry && "coordinates" in f.geometry && visit(f.geometry.coordinates));
  return Number.isFinite(w) ? [w, s, e, n] : null;
}

function toCityFC(cities: CityOut[]): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: cities.map((c) => ({
      type: "Feature",
      id: c.id,
      properties: { id: c.id, name: c.name, country: c.country_iso, population: c.population },
      geometry: { type: "Point", coordinates: [c.longitude, c.latitude] },
    })),
  };
}

const asFC = (fc: ApiFeatureCollection | undefined) => (fc ?? EMPTY) as GeoJSON.FeatureCollection;

export default function MapView(props: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const propsRef = useRef(props);
  propsRef.current = props;
  const [styleVersion, setStyleVersion] = useState(0); // bumps after every (re)load of a style
  const [usingFallback, setUsingFallback] = useState(false);
  const flownTo = useRef<string | null>(null); // last camera target, so we zoom once per city

  // --- create the map once --------------------------------------------------
  useEffect(() => {
    if (!container.current) return;
    const map = new MapLibreMap({
      container: container.current,
      style: BASEMAP_STYLE,
      center: [12, 30],
      zoom: 1.6,
      attributionControl: { compact: true },
    });
    mapRef.current = map;
    if (import.meta.env.DEV) (window as unknown as { __geoheatMap?: MapLibreMap }).__geoheatMap = map;
    map.addControl(new NavigationControl({ visualizePitch: false }), "top-right");
    map.addControl(new ScaleControl({ unit: "metric" }), "bottom-right");

    let fellBack = false;
    const fallBack = () => {
      if (fellBack) return;
      fellBack = true;
      setUsingFallback(true);
      map.setStyle(FALLBACK_STYLE, { diff: false });
    };
    const timer = window.setTimeout(() => !map.isStyleLoaded() && fallBack(), STYLE_TIMEOUT_MS);
    map.on("error", (e) => {
      // A failing basemap style (not an individual tile) → switch to the offline style.
      if (!map.isStyleLoaded() && !("sourceId" in e && e.sourceId)) fallBack();
    });

    map.on("style.load", () => {
      addDataLayers(map);
      setStyleVersion((v) => v + 1);
    });

    const emitBounds = () => {
      const b = map.getBounds();
      propsRef.current.onBoundsChange(clampBBox([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]));
    };
    map.on("load", emitBounds);
    map.on("moveend", emitBounds);

    // City points: click selects, hover shows the name.
    const popup = new Popup({ closeButton: false, closeOnClick: false, offset: 10, maxWidth: "280px" });
    map.on("click", "cities", (e: MapLayerMouseEvent) => {
      const id = e.features?.[0]?.properties?.id;
      if (id != null) propsRef.current.onSelectCity(Number(id));
    });
    map.on("mousemove", "cities", (e: MapLayerMouseEvent) => {
      map.getCanvas().style.cursor = "pointer";
      const p = e.features?.[0]?.properties;
      if (!p) return;
      popup.setLngLat(e.lngLat)
        .setHTML(`<strong>${escapeHtml(String(p.name))}</strong> · ${escapeHtml(String(p.country))}<br/>`
          + `<span class="text-slate-500">Population ${p.population == null || p.population === "null" ? NO_DATA : fmtCompact(Number(p.population))}</span>`)
        .addTo(map);
    });
    map.on("mouseleave", "cities", () => {
      map.getCanvas().style.cursor = "";
      popup.remove();
    });

    // Analysis cells: hover shows the values behind the colour.
    map.on("mousemove", "analysis-fill", (e: MapLayerMouseEvent) => {
      const p = e.features?.[0]?.properties;
      if (!p) return;
      popup.setLngLat(e.lngLat).setHTML(cellPopupHtml(p, propsRef.current.activeLayer)).addTo(map);
    });
    map.on("mouseleave", "analysis-fill", () => popup.remove());

    return () => {
      window.clearTimeout(timer);
      popup.remove();
      map.remove();
      mapRef.current = null;
      flownTo.current = null; // a recreated map (e.g. React StrictMode) must zoom again
    };
  }, []);

  // --- push data into sources (after every style load too) -----------------------
  const { boundary, cities, vulnerability, population, greenSpaces, zones, activeLayer, showCities, showGreenSpaces, showSatellite = false, selectedCity } = props;
  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleVersion === 0) return;
    (map.getSource("boundary") as GeoJSONSource | undefined)?.setData(
      boundary ? { type: "Feature", properties: {}, geometry: boundary } : EMPTY);
  }, [boundary, styleVersion]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleVersion === 0) return;
    (map.getSource("cities") as GeoJSONSource | undefined)?.setData(toCityFC(cities));
  }, [cities, styleVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleVersion === 0) return;
    const data = activeLayer === "population" ? population : activeLayer === "none" ? undefined : vulnerability;
    (map.getSource("analysis") as GeoJSONSource | undefined)?.setData(asFC(data));
    (map.getSource("green") as GeoJSONSource | undefined)?.setData(asFC(greenSpaces));
    (map.getSource("zones") as GeoJSONSource | undefined)?.setData(asFC(zones));
    if (activeLayer === "population") map.setPaintProperty("analysis-fill", "fill-color", popColor);
    else if (activeLayer !== "none") map.setPaintProperty("analysis-fill", "fill-color", ANALYSIS_LAYERS[activeLayer]);
    map.setLayoutProperty("analysis-fill", "visibility", activeLayer === "none" ? "none" : "visible");
    map.setLayoutProperty("analysis-line", "visibility", activeLayer === "none" ? "none" : "visible");
    for (const id of ["green-fill", "green-line"])
      map.setLayoutProperty(id, "visibility", showGreenSpaces ? "visible" : "none");
    map.setLayoutProperty("cities", "visibility", showCities ? "visible" : "none");
    // Over imagery the analysis colours are more see-through, so streets and trees show.
    map.setLayoutProperty("satellite", "visibility", showSatellite ? "visible" : "none");
    map.setPaintProperty("analysis-fill", "fill-opacity", showSatellite ? 0.5 : 0.72);
    map.setPaintProperty("analysis-line", "line-opacity", showSatellite ? 0.25 : 0.8);
  }, [vulnerability, population, greenSpaces, zones, activeLayer, showGreenSpaces, showCities, showSatellite, styleVersion]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || styleVersion === 0) return;
    map.setFilter("city-selected", ["==", ["get", "id"], selectedCity?.id ?? -1]);
  }, [selectedCity?.id, styleVersion, cities]);

  // --- camera: zoom to the selected city / its results ----------------------------
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !selectedCity) return;
    const target = boundary
      ? ({ type: "FeatureCollection", features: [{ type: "Feature", geometry: boundary, properties: {} }], metadata: {} } as ApiFeatureCollection)
      : vulnerability;
    const bounds = target && target.features.length ? featureBounds(target) : null;
    const key = `${selectedCity.id}:${bounds ? "data" : "point"}`;
    if (flownTo.current === key) return;
    flownTo.current = key;
    if (bounds) map.fitBounds(bounds, { padding: 60, maxZoom: 13, duration: 1200 });
    else map.flyTo({ center: [selectedCity.longitude, selectedCity.latitude], zoom: 10, duration: 1200 });
  }, [selectedCity, vulnerability, boundary]);

  // --- camera: a focused location (hotspot) ---------------------------------------------
  const focusMarker = useRef<Marker | null>(null);
  const { focus } = props;
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !focus) return;
    focusMarker.current?.remove();
    focusMarker.current = new Marker({ color: "#1e293b" }).setLngLat([focus.lon, focus.lat]).addTo(map);
    map.flyTo({ center: [focus.lon, focus.lat], zoom: 14, duration: 1000 });
  }, [focus?.key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { focusMarker.current?.remove(); }, []);

  return (
    <div className="absolute inset-0">
      {/* maplibre-gl.css forces position:relative on the container, so size it explicitly. */}
      <div ref={container} className="h-full w-full" data-testid="map" aria-label="Interactive map" role="region" />
      {usingFallback && (
        <div className="absolute bottom-8 left-2 rounded bg-white/90 px-2 py-1 text-xs text-slate-600 shadow">
          Base map unavailable (offline?) – showing analysis layers only
        </div>
      )}
    </div>
  );
}

function addDataLayers(map: MapLibreMap) {
  // Called after every style load: (re)create our sources and layers on top of the basemap.
  if (map.getSource("analysis")) return;
  map.addSource("analysis", { type: "geojson", data: EMPTY });
  map.addSource("green", { type: "geojson", data: EMPTY });
  map.addSource("cities", { type: "geojson", data: EMPTY, promoteId: "id" });
  map.addSource("boundary", { type: "geojson", data: EMPTY });
  map.addSource("zones", { type: "geojson", data: EMPTY });
  map.addSource("satellite", { type: "raster", tiles: [SATELLITE_TILES], tileSize: 256, maxzoom: 14,
    attribution: SATELLITE_CREDIT });
  // Above the base map's ground and roads, below its place names.
  const firstLabel = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
  map.addLayer({ id: "satellite", type: "raster", source: "satellite", layout: { visibility: "none" } }, firstLabel);
  map.addLayer({ id: "analysis-fill", type: "fill", source: "analysis",
    paint: { "fill-color": uhviColor, "fill-opacity": 0.72 } });
  map.addLayer({ id: "analysis-line", type: "line", source: "analysis",
    paint: { "line-color": "#ffffff", "line-width": 0.5, "line-opacity": 0.8 } });
  map.addLayer({ id: "green-fill", type: "fill", source: "green",
    paint: { "fill-color": "#15803d", "fill-opacity": 0.45 }, layout: { visibility: "none" } });
  map.addLayer({ id: "green-line", type: "line", source: "green",
    paint: { "line-color": "#166534", "line-width": 1 }, layout: { visibility: "none" } });
  map.addLayer({ id: "zones-fill", type: "fill", source: "zones",
    paint: { "fill-color": "#0f172a", "fill-opacity": 0.08 } });
  map.addLayer({ id: "zones-line", type: "line", source: "zones",
    paint: { "line-color": "#0f172a", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 1.5, 14, 3] } });
  map.addLayer({ id: "boundary-line", type: "line", source: "boundary",
    paint: { "line-color": "#ea580c", "line-width": 2, "line-dasharray": [3, 2] } });
  const radius: ExpressionSpecification = [
    "interpolate", ["linear"], ["zoom"],
    1, ["case", [">=", ["coalesce", ["get", "population"], 0], 5_000_000], 5, [">=", ["coalesce", ["get", "population"], 0], 1_000_000], 3.5, 2.5],
    8, ["case", [">=", ["coalesce", ["get", "population"], 0], 1_000_000], 9, 6],
  ];
  map.addLayer({ id: "cities", type: "circle", source: "cities",
    paint: { "circle-radius": radius, "circle-color": "#0f172a", "circle-opacity": 0.75,
      "circle-stroke-color": "#ffffff", "circle-stroke-width": 1 } });
  map.addLayer({ id: "city-selected", type: "circle", source: "cities", filter: ["==", ["get", "id"], -1],
    paint: { "circle-radius": 11, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#f97316",
      "circle-stroke-width": 3 } });
}

function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);
}

function num(v: unknown): number | null {
  if (v === null || v === undefined || v === "null") return null;
  const n = Number(v);
  return Number.isNaN(n) ? null : n;
}

function cellPopupHtml(p: Record<string, unknown>, layer: MapLayerId): string {
  const row = (label: string, value: string) => `<div class="flex justify-between gap-4"><span>${label}</span><b>${value}</b></div>`;
  const sample = p.is_sample === true || p.is_sample === "true" ? `<div class="mt-1 text-[10px] font-semibold text-amber-700">SAMPLE DATA</div>` : "";
  if (layer === "population") {
    const count = num(p.population_count);
    const res = num(p.cell_resolution_m) ?? 1000;
    const density = count === null ? null : count / ((res * res) / 1e6);
    return `<div class="text-xs">${row("People in cell", fmtNumber(count))}${row("Density", `${fmtNumber(density)} /km²`)}${sample}</div>`;
  }
  const cls = p.classification == null || p.classification === "null" ? NO_DATA : escapeHtml(String(p.classification));
  return `<div class="text-xs min-w-40">
    ${row("UHVI", `${fmtNumber(num(p.final_uhvi), 1)} · ${cls}`)}
    ${row("Heat (H)", fmtNumber(num(p.heat_score), 0))}
    ${row("Population (P)", fmtNumber(num(p.population_score), 0))}
    ${row("Lack of vegetation (G)", fmtNumber(num(p.vegetation_score), 0))}
    ${row("Built-up (B)", fmtNumber(num(p.builtup_score), 0))}
    ${num(p.social_score) !== null ? row("Social (S)", fmtNumber(num(p.social_score), 0)) : ""}
    ${typeof p.dominant_component === "string" && COMPONENT_NAMES[p.dominant_component]
      ? row("Main driver", escapeHtml(COMPONENT_NAMES[p.dominant_component]!)) : ""}
    ${num(p.class_stability) !== null ? row("Class robustness", `${fmtNumber(num(p.class_stability)! * 100, 0)} %`) : ""}${sample}</div>`;
}
