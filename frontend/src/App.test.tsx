import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import berlin from "./test/fixtures/city-berlin.json";
import dresden from "./test/fixtures/city-dresden.json";
import statsBerlin from "./test/fixtures/statistics-berlin.json";
import statsDresden from "./test/fixtures/statistics-dresden.json";
import vulnerability from "./test/fixtures/vulnerability-dresden.json";
import { mockFetch, renderWithProviders, type Routes } from "./test/utils";

// WebGL is not available in jsdom: replace the map with a stub that exposes its props.
vi.mock("./components/MapView", () => ({
  default: (p: { activeLayer: string; vulnerability?: { features: unknown[] } }) => (
    <div data-testid="map" data-layer={p.activeLayer} data-features={p.vulnerability?.features.length ?? 0} />
  ),
}));

const empty = { type: "FeatureCollection", features: [], metadata: { total: 0 } };
const base: Routes = {
  "GET /api/health": { status: "ok", database: "ok" },
  "GET /api/cities": { items: [], total: 0, limit: 200, offset: 0 },
  [`GET /api/cities/${dresden.id}`]: dresden,
  [`GET /api/cities/${dresden.id}/statistics`]: statsDresden,
  [`GET /api/cities/${dresden.id}/vulnerability`]: vulnerability,
  [`GET /api/cities/${berlin.id}`]: berlin,
  [`GET /api/cities/${berlin.id}/statistics`]: statsBerlin,
  [`GET /api/cities/${berlin.id}/vulnerability`]: empty,
};

describe("App", () => {
  beforeEach(() => {
    window.location.hash = "";
  });

  it("starts with the welcome panel and the spec's sidebar modules", async () => {
    mockFetch(base);
    renderWithProviders(<App />);
    expect(screen.getByRole("heading", { name: /urban heat, worldwide/i })).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: /modules/i });
    for (const m of ["Global Explorer", "Heat Analysis", "Population Exposure", "Vegetation Analysis",
      "Vulnerability Index", "Climate Action Planner", "City Comparison", "Reports", "Settings"])
      expect(within(nav).getByRole("button", { name: new RegExp(m) })).toBeInTheDocument();
    expect(await screen.findByTestId("map")).toBeInTheDocument();
  });

  it("opens a city from the URL, labels sample data and passes layers to the map", async () => {
    window.location.hash = `#city=${dresden.id}`;
    mockFetch(base);
    renderWithProviders(<App />);
    const panel = screen.getByRole("complementary", { name: /city details/i });
    expect(await within(panel).findByRole("heading", { name: "Dresden" })).toBeInTheDocument();
    expect(within(panel).getAllByText(/sample data/i).length).toBeGreaterThan(0);
    expect(await screen.findAllByTestId("stat-card")).toHaveLength(5);
    await waitFor(() => expect(screen.getByTestId("map")).toHaveAttribute("data-features", "3"));
    expect(within(panel).getByText(/LST is not air temperature/)).toBeInTheDocument();
  });

  it("is honest about cities without processed data", async () => {
    window.location.hash = `#city=${berlin.id}`;
    mockFetch(base);
    renderWithProviders(<App />);
    const panel = screen.getByRole("complementary", { name: /city details/i });
    expect(await within(panel).findByText("No vulnerability index computed yet.")).toBeInTheDocument();
    expect(within(panel).queryByText(/sample data/i)).not.toBeInTheDocument();
  });

  it("switches the map layer when a module is chosen and opens module pages", async () => {
    mockFetch(base);
    renderWithProviders(<App />);
    await screen.findByTestId("map");
    await userEvent.click(screen.getByRole("button", { name: /Heat Analysis/ }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-layer", "heat");
    await userEvent.click(screen.getByRole("button", { name: /Climate Action Planner/ }));
    expect(screen.getByTestId("map")).toHaveAttribute("data-layer", "uhvi");
    expect(screen.queryByText(/Planned for Stage/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Reports and Exports/ }));
    expect(await screen.findByRole("heading", { name: /Reports and exports/ })).toBeInTheDocument();
  });

  it("switches between map and dashboard and keeps the view in the URL", async () => {
    window.location.hash = `#city=${dresden.id}&module=heat`;
    mockFetch({ ...base, [`GET /api/cities/${dresden.id}/dashboard`]: { city_id: dresden.id, run: null,
      timeseries: { temperature: [], vegetation: [] }, notes: [] } });
    renderWithProviders(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Dashboard" }));
    expect(await screen.findByRole("heading", { name: /Heat analysis/ })).toBeInTheDocument();
    expect(window.location.hash).toContain("view=dashboard");
    await userEvent.click(screen.getByRole("button", { name: "Map" }));
    await waitFor(() => expect(screen.queryByRole("heading", { name: /Heat analysis/ })).not.toBeInTheDocument());
  });

  it("opens the comparison module with the selected city", async () => {
    window.location.hash = `#city=${dresden.id}`;
    mockFetch(base);
    renderWithProviders(<App />);
    await userEvent.click(screen.getByRole("button", { name: /City Comparison/ }));
    expect(await screen.findByRole("heading", { name: "City comparison" })).toBeInTheDocument();
    expect(screen.getByText(/Add two to 10 cities/)).toBeInTheDocument();
  });

  it("warns when the backend is down", async () => {
    mockFetch({ ...base, "GET /api/health": [503, { error: { code: "database_error", message: "Database error" } }] });
    renderWithProviders(<App />);
    expect(await screen.findByText(/backend API is not reachable/i)).toBeInTheDocument();
  });

  it("asks anonymous users to log in before downloading a report", async () => {
    window.location.hash = `#city=${dresden.id}`;
    mockFetch(base);
    renderWithProviders(<App />);
    const panel = screen.getByRole("complementary", { name: /city details/i });
    await userEvent.click(await within(panel).findByRole("button", { name: /log in to download/i }));
    expect(await screen.findByRole("heading", { name: /log in to geoheat/i, hidden: true })).toBeInTheDocument();
  });

  it("updates the top cards when a date is chosen, and can go back", async () => {
    window.location.hash = `#city=${dresden.id}`;
    mockFetch({ ...base, [`GET /api/cities/${dresden.id}/history`]: [{
      scene_id: "x", date: "2026-01-20", kind: "temperature", satellite: "landsat-8", sensor: "OLI/TIRS", resolution_m: 30,
      valid_pixel_fraction: 0.8, mean_lst_c: 1.4, min_lst_c: -2, max_lst_c: 9,
    }] });
    renderWithProviders(<App />);
    await userEvent.click((await screen.findAllByRole("button", { name: "20 Jan 2026 · day temp." }))[0]!);
    const cards = screen.getAllByTestId("stat-card");
    expect(cards[0]).toHaveTextContent("1.4 °C");
    expect(cards[3]).toHaveTextContent("No vegetation on 20 Jan 2026");
    await userEvent.click(screen.getByRole("button", { name: /back to latest/i }));
    expect(screen.getAllByTestId("stat-card")[0]).not.toHaveTextContent("1.4 °C");
  });
});
