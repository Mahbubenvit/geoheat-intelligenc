import { useQuery } from "@tanstack/react-query";
import { BarChart3, ChevronDown, ChevronUp, LogIn, LogOut, Map as MapIcon, Menu, UserCircle2 } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useState } from "react";

import { api } from "./api/client";
import {
  type BBox, MAX_COMPARE, useCitiesInView, useCity, useCityStatistics, useGreenSpaces, usePopulation,
  usePriorityZones, useVulnerability,
} from "./api/hooks";
import type { ApiFeatureCollection, CitySearchHit, UhviRunMeta } from "./api/types";
import { useAuth } from "./auth/AuthContext";
import AiModel from "./components/AiModel";
import CityPanel from "./components/CityPanel";
import CitySearch from "./components/CitySearch";
import Comparison from "./components/Comparison";
import Dashboard from "./components/Dashboard";
import LayerControl from "./components/LayerControl";
import ModelSettings from "./components/ModelSettings";
import Planner from "./components/Planner";
import Reports from "./components/Reports";
import LoginDialog from "./components/LoginDialog";
import ModuleNotice from "./components/ModuleNotice";
import Sidebar from "./components/Sidebar";
import StatCards from "./components/StatCards";
import WelcomePanel from "./components/WelcomePanel";
import { DASHBOARD_MODULES, MODULES, type MapLayerId, type ModuleId } from "./lib/layers";
import { fmtDate } from "./lib/format";
import { selectDay, usePasses } from "./lib/passes";
import { useHashParam } from "./lib/useHashState";
import { useMediaQuery } from "./lib/useMediaQuery";

// MapLibre is large and needs WebGL; load it separately so the shell renders immediately.
const MapView = lazy(() => import("./components/MapView"));

function useApiHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => api.get<{ status: string; database: string }>("/api/health"),
    refetchInterval: 30_000,
    retry: false,
  });
}

export default function App() {
  const { user, logout } = useAuth();
  const [moduleParam, setModuleParam] = useHashParam("module");
  const [cityParam, setCityParam] = useHashParam("city");
  const [viewParam, setViewParam] = useHashParam("view");
  const [compareParam, setCompareParam] = useHashParam("compare");
  const [dateParam, setDateParam] = useHashParam("date");
  const [focus, setFocus] = useState<{ lon: number; lat: number; key: number } | null>(null);
  const module = MODULES.find((m) => m.id === moduleParam) ?? MODULES[0]!;
  const cityId = cityParam && /^\d+$/.test(cityParam) ? Number(cityParam) : null;

  const [activeLayer, setActiveLayer] = useState<MapLayerId>(module.layer ?? "uhvi");
  const [showGreen, setShowGreen] = useState(false);
  const [showCities, setShowCities] = useState(true);
  const [showSatellite, setShowSatellite] = useState(true);
  const [bbox, setBbox] = useState<BBox | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sheetTall, setSheetTall] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false);
  const [noticeFor, setNoticeFor] = useState<ModuleId | null>(module.plannedStage ? module.id : null);

  useEffect(() => {
    if (module.layer) setActiveLayer(module.layer);
    if (module.id === "vegetation") setShowGreen(true);
    setNoticeFor(module.plannedStage ? module.id : null);
  }, [module.id, module.layer, module.plannedStage]);

  const isDesktop = useMediaQuery("(min-width: 1024px)"); // Tailwind's lg breakpoint
  const health = useApiHealth();
  const cities = useCitiesInView(bbox);
  const city = useCity(cityId);
  const stats = useCityStatistics(cityId);
  const day = selectDay(usePasses(cityId), dateParam);
  const vulnerability = useVulnerability(cityId);
  const population = usePopulation(cityId, activeLayer === "population");
  const green = useGreenSpaces(cityId, showGreen);

  const selectCity = (id: number | null) => setCityParam(id === null ? null : String(id));
  const onSearchSelect = (hit: CitySearchHit) => selectCity(hit.id);
  const mapCities = useMemo(() => {
    const list = cities.data?.items ?? [];
    // Make sure the selected city is drawn (and highlighted) even if it is small.
    return city.data && !list.some((c) => c.id === city.data!.id) ? [...list, city.data] : list;
  }, [cities.data, city.data]);

  const noticeModule = MODULES.find((m) => m.id === noticeFor);
  const hasDashboard = DASHBOARD_MODULES.includes(module.id);
  const showDashboard = hasDashboard && viewParam === "dashboard" && cityId !== null;
  const compareIds = (compareParam ?? (cityId !== null ? String(cityId) : ""))
    .split(",").filter((x) => /^\d+$/.test(x)).map(Number).slice(0, MAX_COMPARE);
  const page = module.id === "comparison" ? "comparison" : module.id === "settings" ? "settings"
    : module.id === "reports" ? "reports" : module.id === "ai" ? "ai" : showDashboard ? "dashboard" : null;
  const zones = usePriorityZones(cityId, 10, module.id === "planner");
  const apiDown = health.isError;

  return (
    <div className="flex h-full bg-slate-100 text-slate-900">
      <Sidebar active={module.id} onSelect={(id) => setModuleParam(id)} open={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <main className="relative flex min-w-0 flex-1 flex-col">
        <header className="z-20 flex h-14 shrink-0 items-center gap-2 border-b border-slate-200 bg-white px-3">
          <button className="rounded p-2 text-slate-600 hover:bg-slate-100 lg:hidden" onClick={() => setSidebarOpen(true)} aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <CitySearch onSelect={onSearchSelect} />
          <div className="ml-auto flex items-center gap-2">
            <span className={`hidden items-center gap-1.5 text-xs sm:flex ${apiDown ? "text-red-600" : "text-slate-500"}`}
              title={apiDown ? "Backend not reachable" : "Backend connected"}>
              <span className={`h-2 w-2 rounded-full ${apiDown ? "bg-red-500" : health.data ? "bg-emerald-500" : "bg-slate-300"}`} />
              API
            </span>
            {user ? (
              <div className="flex items-center gap-1">
                <span className="hidden items-center gap-1 text-sm text-slate-700 md:flex">
                  <UserCircle2 className="h-4 w-4" /> {user.name}
                  <span className="rounded bg-slate-100 px-1.5 text-[10px] uppercase text-slate-500">{user.role}</span>
                </span>
                <button onClick={logout} className="rounded p-2 text-slate-500 hover:bg-slate-100" aria-label="Log out" title="Log out">
                  <LogOut className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <button onClick={() => setLoginOpen(true)}
                className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-200 px-2.5 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
                aria-label="Log in">
                <LogIn className="h-4 w-4" /> <span className="hidden sm:inline">Log in</span>
              </button>
            )}
          </div>
        </header>

        {apiDown && (
          <div role="alert" className="z-10 bg-red-50 px-4 py-2 text-sm text-red-800">
            The backend API is not reachable. Start it with <code className="rounded bg-red-100 px-1">uvicorn app.main:app --reload</code> in <code className="rounded bg-red-100 px-1">backend/</code>.
          </div>
        )}

        {cityId !== null && (
          <div className={`z-10 shrink-0 border-b border-slate-200 bg-slate-50 p-2 ${page ? "max-sm:hidden" : ""}`}>
            {day && (
              <p role="status" className="mb-2 flex flex-wrap items-center gap-2 text-xs text-slate-700">
                <span>Showing temperature and vegetation for <b>{fmtDate(day.date)}</b>. Maps and the index stay on the latest analysis.</span>
                <button type="button" onClick={() => setDateParam(null)} className="font-medium text-orange-700 underline">Back to latest</button>
              </p>
            )}
            <StatCards stats={stats.data} loading={stats.isLoading} day={day} />
          </div>
        )}

        <div className="relative min-h-0 flex-1">
          <Suspense fallback={<div className="flex h-full items-center justify-center text-sm text-slate-500">Loading map…</div>}>
            <MapView
              boundary={(city.data?.boundary as GeoJSON.Geometry | null | undefined) ?? null}
              cities={mapCities}
              selectedCity={city.data ?? null}
              vulnerability={vulnerability.data}
              population={population.data}
              greenSpaces={green.data}
              activeLayer={activeLayer}
              showGreenSpaces={showGreen}
              showCities={showCities}
              showSatellite={showSatellite}
              onBoundsChange={setBbox}
              onSelectCity={selectCity}
              focus={focus}
              zones={module.id === "planner" ? (zones.data as ApiFeatureCollection | undefined) : undefined}
            />
          </Suspense>

          {noticeModule && (
            <div className="absolute left-2 top-2 z-10">
              <ModuleNotice module={noticeModule} onClose={() => setNoticeFor(null)} />
            </div>
          )}

          {page && (
            <div className="absolute inset-0 z-20">
              {page === "dashboard" && cityId !== null && module.id === "planner" && (
                <Planner cityId={cityId} cityName={city.data?.name} onRequestLogin={() => setLoginOpen(true)}
                  onShowOnMap={(z) => { setFocus({ lon: z.lon, lat: z.lat, key: Date.now() }); setViewParam("map"); }} />
              )}
              {page === "reports" && (
                <Reports cityId={cityId} cityName={city.data?.name} onRequestLogin={() => setLoginOpen(true)} />
              )}
              {page === "dashboard" && cityId !== null && module.id !== "planner" && (
                <Dashboard cityId={cityId} cityName={city.data?.name} module={module.id}
                  onShowOnMap={(h) => { setFocus({ lon: h.lon, lat: h.lat, key: Date.now() }); setViewParam("map"); }} />
              )}
              {page === "comparison" && (
                <Comparison ids={compareIds} onChange={(ids) => setCompareParam(ids.length ? ids.join(",") : "")} />
              )}
              {page === "ai" && <AiModel key={cityId} cityId={cityId} cityName={city.data?.name} />}
              {page === "settings" && (
                <ModelSettings cityId={cityId} cityName={city.data?.name} onRequestLogin={() => setLoginOpen(true)} />
              )}
            </div>
          )}

          {hasDashboard && cityId !== null && (
            <div className="absolute right-2 top-2 z-30 inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-sm shadow-sm"
              role="group" aria-label="View">
              {(["map", "dashboard"] as const).map((v) => {
                const active = (v === "dashboard") === showDashboard;
                return (
                  <button key={v} type="button" aria-pressed={active} onClick={() => setViewParam(v === "map" ? null : v)}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 ${active ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                    {v === "map" ? <MapIcon className="h-4 w-4" aria-hidden /> : <BarChart3 className="h-4 w-4" aria-hidden />}
                    {v === "map" ? "Map" : module.id === "planner" ? "Zones" : "Dashboard"}
                  </button>
                );
              })}
            </div>
          )}

          {/* Mobile / tablet: city details as a bottom sheet */}
          {cityId !== null && !isDesktop && !page && (
            <div className={`absolute inset-x-0 bottom-0 z-20 flex flex-col overflow-hidden rounded-t-2xl border-t border-slate-200 bg-white shadow-2xl transition-[height] ${sheetTall ? "h-[85%]" : "h-[34%]"}`}>
              <button type="button" onClick={() => setSheetTall((t) => !t)} aria-expanded={sheetTall}
                aria-label={sheetTall ? "Show less" : "Show more"}
                className="flex shrink-0 items-center justify-center gap-1 py-1 text-[11px] text-slate-500 hover:bg-slate-50">
                {sheetTall ? <ChevronDown className="h-4 w-4" aria-hidden /> : <ChevronUp className="h-4 w-4" aria-hidden />}
                {sheetTall ? "Less" : "More details"}
              </button>
              <div className="min-h-0 flex-1"><CityPanel city={city.data} stats={stats.data} loading={city.isLoading} error={city.error}
                onClose={() => selectCity(null)} onRequestLogin={() => setLoginOpen(true)} /></div>
            </div>
          )}
        </div>

        <LayerControl active={activeLayer} onChange={setActiveLayer} showGreenSpaces={showGreen}
          onToggleGreen={setShowGreen} showCities={showCities} onToggleCities={setShowCities} hasCity={cityId !== null}
          showSatellite={showSatellite} onToggleSatellite={setShowSatellite}
          uhviMeta={vulnerability.data?.metadata as UhviRunMeta | undefined} />
      </main>

      {isDesktop && (
        <aside className="w-96 shrink-0 border-l border-slate-200 bg-white" aria-label="City details">
          {cityId !== null ? (
            <CityPanel city={city.data} stats={stats.data} loading={city.isLoading} error={city.error}
              onClose={() => selectCity(null)} onRequestLogin={() => setLoginOpen(true)} />
          ) : (
            <WelcomePanel onSelectCity={selectCity} />
          )}
        </aside>
      )}

      {loginOpen && <LoginDialog onClose={() => setLoginOpen(false)} />}
    </div>
  );
}
