import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { CityDetail } from "../api/types";
import dresden from "../test/fixtures/city-dresden.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import DataSources from "./DataSources";

const city = {
  ...dresden,
  has_boundary: true,
  data_availability: {
    observations: [
      { product_type: "LST", count: 2, first_date: "2025-07-04", last_date: "2025-07-12", sample_only: false },
      { product_type: "POPULATION", count: 1, first_date: "2020-01-01", last_date: "2020-01-01", sample_only: false },
    ],
    green_spaces: 812, population_cells: 0, vulnerability_units: 0, analysis_areas: 1,
  },
} as unknown as CityDetail;

const analyst = { id: 7, name: "Ana", email: "ana@example.org", role: "analyst", is_active: true, created_at: "2026-01-01" };

function login(role: string) {
  sessionStorage.setItem("geoheat.token", "tok");
  return { "GET /api/auth/me": { ...analyst, role } };
}

describe("DataSources", () => {
  it("lists what is stored, with dates and the boundary source", () => {
    mockFetch({});
    renderWithProviders(<DataSources city={city} />);
    expect(screen.getByText("Landsat 8/9 surface temperature")).toBeInTheDocument();
    expect(screen.getByText(/2 × 4 Jul 2025 – 12 Jul 2025/)).toBeInTheDocument();
    expect(screen.getByText("812 polygons")).toBeInTheDocument();
    expect(screen.getByText("OSM")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /fetch open data/i })).not.toBeInTheDocument(); // anonymous
  });

  it("hides the fetch button from viewers", async () => {
    mockFetch(login("viewer"));
    renderWithProviders(<DataSources city={city} />);
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByRole("button", { name: /fetch open data/i })).not.toBeInTheDocument();
    sessionStorage.clear();
  });

  it("lets an analyst start ingestion and follows its progress", async () => {
    let polls = 0;
    const { calls } = mockFetch({
      ...login("analyst"),
      "POST /api/analysis/run": [202, { id: 42, status: "queued", job_type: "ingest_all" }],
      "GET /api/analysis/jobs/42": () => (++polls < 2
        ? { id: 42, status: "running", result_summary: { progress: ["Boundary: Dresden (328 km²)"] } }
        : { id: 42, status: "succeeded", result_summary: { progress: ["Boundary: Dresden (328 km²)", "Population: stored"], failed_steps: [] } }),
    });
    renderWithProviders(<DataSources city={city} />);
    await userEvent.click(await screen.findByRole("button", { name: /fetch open data/i }));
    const post = calls.find((c) => c.method === "POST")!;
    expect(JSON.parse(String(post.init!.body))).toEqual({ city_id: city.id, job_type: "ingest_all" });
    expect(await screen.findByText("Boundary: Dresden (328 km²)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/Job #42: succeeded/)).toBeInTheDocument(), { timeout: 5000 });
    expect(screen.getByText("Population: stored")).toBeInTheDocument();
    sessionStorage.clear();
  });

  it("shows server errors when the job cannot start", async () => {
    mockFetch({ ...login("analyst"),
      "POST /api/analysis/run": [429, { error: { code: "too_many_active_jobs", message: "You already have 5 queued/running jobs" } }] });
    renderWithProviders(<DataSources city={city} />);
    await userEvent.click(await screen.findByRole("button", { name: /fetch open data/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("5 queued/running jobs");
    sessionStorage.clear();
  });

  it("offers the heat analysis only when real data exists, and lists the exports", async () => {
    let polls = 0;
    const { calls } = mockFetch({
      ...login("analyst"),
      "POST /api/analysis/run": [202, { id: 43, status: "queued", job_type: "full" }],
      "GET /api/analysis/jobs/43": () => (++polls < 2
        ? { id: 43, status: "running", result_summary: { progress: ["Landsat LST 2026-08-15: masking clouds"] } }
        : { id: 43, status: "succeeded", result_summary: {
            progress: ["Exports written: 2 files"],
            uhvi: { scored_units: 5248, units: 5297, mean: 41.65 },
            exports: { "uhvi.tif": "file:///x/uhvi.tif", "cells.geojson": "file:///x/cells.geojson" } } }),
    });
    renderWithProviders(<DataSources city={city} />);
    await userEvent.click(await screen.findByRole("button", { name: /run heat analysis/i }));
    expect(JSON.parse(String(calls.find((c) => c.method === "POST")!.init!.body))).toEqual({ city_id: city.id, job_type: "full" });
    await waitFor(() => expect(screen.getByText(/Job #43: succeeded/)).toBeInTheDocument(), { timeout: 5000 });
    expect(screen.getByText(/5,248 of 5,297 cells, city mean 41.6/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /UHVI \(GeoTIFF\)/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /GeoJSON/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /NDVI/ })).not.toBeInTheDocument();
    sessionStorage.clear();
  });

  it("hides the analysis button when only sample data exists", async () => {
    mockFetch(login("analyst"));
    const sampleOnly = { ...city, data_availability: { observations: [
      { product_type: "LST", count: 1, first_date: "2025-07-15", last_date: "2025-07-15", sample_only: true }],
      green_spaces: 0 } } as unknown as CityDetail;
    renderWithProviders(<DataSources city={sampleOnly} />);
    await screen.findByRole("button", { name: /fetch open data/i });
    expect(screen.queryByRole("button", { name: /run heat analysis/i })).not.toBeInTheDocument();
    sessionStorage.clear();
  });

  it("runs the weight sensitivity test once a UHVI run exists and summarises it", async () => {
    let polls = 0;
    const { calls } = mockFetch({
      ...login("analyst"),
      "POST /api/analysis/run": [202, { id: 44, status: "queued", job_type: "sensitivity" }],
      "GET /api/analysis/jobs/44": () => (++polls < 2
        ? { id: 44, status: "running", result_summary: { progress: [] } }
        : { id: 44, status: "succeeded", result_summary: { progress: ["Sensitivity: done"],
            mean_class_stability: 0.93, robust_unit_share: 0.85, high_retained_median: 0.97, most_influential: "P" } }),
    });
    const analysed = { ...city, data_availability: { ...(city.data_availability as object), vulnerability_units: 5297 } } as unknown as CityDetail;
    renderWithProviders(<DataSources city={analysed} />);
    await userEvent.click(await screen.findByRole("button", { name: /test weight sensitivity/i }));
    expect(JSON.parse(String(calls.find((c) => c.method === "POST")!.init!.body)).job_type).toBe("sensitivity");
    await waitFor(() => expect(screen.getByText(/93 % of cells keep their class/)).toBeInTheDocument(), { timeout: 5000 });
    expect(screen.getByText(/97 % of High\/Very High cells stay high/)).toBeInTheDocument();
    expect(screen.getByText(/Most influential weight: Population density/)).toBeInTheDocument();
    sessionStorage.clear();
  });

  it("hides the sensitivity test before any UHVI run", async () => {
    mockFetch(login("analyst"));
    renderWithProviders(<DataSources city={city} />);
    await screen.findByRole("button", { name: /run heat analysis/i });
    expect(screen.queryByRole("button", { name: /test weight sensitivity/i })).not.toBeInTheDocument();
    sessionStorage.clear();
  });
});
