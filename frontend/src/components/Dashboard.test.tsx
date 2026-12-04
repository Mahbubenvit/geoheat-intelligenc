import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import dashboard from "../test/fixtures/dashboard-dresden.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import Dashboard from "./Dashboard";

const ID = dashboard.city_id;

describe("Dashboard (real Dresden response)", () => {
  it("heat module states the takeaways in words, with the run's model", async () => {
    mockFetch({ [`GET /api/cities/${ID}/dashboard`]: dashboard });
    renderWithProviders(<Dashboard cityId={ID} cityName="Dresden" module="heat" />);
    expect(await screen.findByRole("heading", { name: /Heat analysis · Dresden/ })).toBeInTheDocument();
    expect(screen.getByText(/natural breaks/)).toBeInTheDocument();
    expect(screen.getByText(/weight sensitivity tested/)).toBeInTheDocument();
    // LST vs. NDVI: −1.7 °C per +0.1 NDVI
    expect(screen.getByText(/\+0\.1 NDVI goes with/)).toHaveTextContent("-1.7 °C");
    // LST by built-up share: 90–100 % cells are hottest
    expect(screen.getByText(/90–100 % built-up average/)).toHaveTextContent("45.5 °C");
    expect(screen.queryByText(/Sample data/i)).not.toBeInTheDocument();
  });

  it("every chart can be read as a table", async () => {
    mockFetch({ [`GET /api/cities/${ID}/dashboard`]: dashboard });
    renderWithProviders(<Dashboard cityId={ID} module="vulnerability" />);
    const card = (await screen.findByRole("heading", { name: "Residents by vulnerability class" })).closest("section")!;
    await userEvent.click(within(card).getByRole("button", { name: /table/i }));
    const table = within(card).getByRole("table");
    expect(within(table).getByText("Very High")).toBeInTheDocument();
    expect(within(table).getAllByRole("row").length).toBe(dashboard.by_class!.length + 1);
  });

  it("population module reports exposure and lets hotspots be shown on the map", async () => {
    mockFetch({ [`GET /api/cities/${ID}/dashboard`]: dashboard });
    const onShow = vi.fn();
    renderWithProviders(<Dashboard cityId={ID} module="population" onShowOnMap={onShow} />);
    expect(await screen.findByText(/live in High or Very High cells/)).toHaveTextContent("67 %");
    await userEvent.click(screen.getByRole("button", { name: "Show cell 1 on the map" }));
    expect(onShow).toHaveBeenCalledWith(expect.objectContaining({ lon: dashboard.hotspots![0]!.lon, lat: dashboard.hotspots![0]!.lat }));
  });

  it("explains a city without results instead of drawing empty charts", async () => {
    mockFetch({ "GET /api/cities/5/dashboard": { city_id: 5, run: null, timeseries: { temperature: [], vegetation: [] },
      notes: ["No vulnerability index computed for this city yet."] } });
    renderWithProviders(<Dashboard cityId={5} module="heat" />);
    expect(await screen.findByText(/No vulnerability index for this city yet/)).toBeInTheDocument();
    expect(screen.getByText(/No temperature statistics stored yet/)).toBeInTheDocument();
  });
});
