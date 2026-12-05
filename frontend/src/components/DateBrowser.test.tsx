import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockFetch, renderWithProviders } from "../test/utils";
import DateBrowser from "./DateBrowser";

const provenance = { satellite: "Landsat 9", sensor: "OLI/TIRS", spatial_resolution_m: 30 };
const heat = (id: number, date: string, mean: number, sample = false) => ({
  id, time_of_day: "day", observation_date: date, mean_lst_c: mean, min_lst_c: 20, max_lst_c: 50,
  valid_pixel_fraction: 0.9, is_sample: sample, provenance,
});
const veg = {
  id: 9, observation_date: "2026-08-03", mean_ndvi: 0.42, vegetation_percentage: 55, ndvi_vegetation_threshold: 0.3,
  valid_pixel_fraction: 1, is_sample: false, provenance: { satellite: "Sentinel-2A", sensor: "MSI", spatial_resolution_m: 10 },
};
const page = (items: unknown[]) => ({ items, total: items.length, limit: 200, offset: 0 });

describe("DateBrowser", () => {
  it("shows the newest date first and switches values with the chosen date", async () => {
    mockFetch({
      "GET /api/cities/1/heat": page([heat(1, "2026-08-11", 38.2), heat(2, "2026-07-02", 31.5), heat(3, "2025-07-15", 99, true)]),
      "GET /api/cities/1/vegetation": page([veg]),
    });
    renderWithProviders(<DateBrowser cityId={1} />);
    const select = await screen.findByRole("combobox", { name: /satellite date/i });
    const options = screen.getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["11 Aug 2026 · day temp.", "3 Aug 2026 · vegetation", "2 Jul 2026 · day temp."]);
    expect(screen.getByText("38.2 °C")).toBeInTheDocument();
    expect(screen.getByText(/vegetation: no data for this date/i)).toBeInTheDocument();

    await userEvent.selectOptions(select, "2026-08-03");
    expect(screen.getByText("0.42")).toBeInTheDocument();
    expect(screen.getByText(/surface temperature: no data for this date/i)).toBeInTheDocument();
    expect(screen.queryByText("38.2 °C")).not.toBeInTheDocument();
  });

  it("says so when nothing has been processed", async () => {
    mockFetch({ "GET /api/cities/1/heat": page([]), "GET /api/cities/1/vegetation": page([]) });
    renderWithProviders(<DateBrowser cityId={1} />);
    expect(await screen.findByText(/no processed satellite dates yet/i)).toBeInTheDocument();
  });
});
