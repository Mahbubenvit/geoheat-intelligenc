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
  it("opens on the newest month and shows the values of the chosen day", async () => {
    mockFetch({
      "GET /api/cities/1/heat": page([heat(1, "2026-08-11", 38.2), heat(2, "2026-07-02", 31.5), heat(3, "2025-07-15", 99, true)]),
      "GET /api/cities/1/vegetation": page([veg]),
      "GET /api/cities/1/history": [],
    });
    renderWithProviders(<DateBrowser cityId={1} />);
    expect(await screen.findByText("August 2026")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "4 Aug 2026 · no data" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next month" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: "11 Aug 2026 · day temp." }));
    expect(screen.getByText("38.2 °C")).toBeInTheDocument();
    expect(screen.getByText(/vegetation: no data for this date/i)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "3 Aug 2026 · vegetation" }));
    expect(screen.getByText("0.42")).toBeInTheDocument();
    expect(screen.queryByText("38.2 °C")).not.toBeInTheDocument();

    // a day without temperature offers the closest day that has it, and jumps there
    expect(screen.getByText(/\(38\.2 °C\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "11 Aug 2026" }));
    expect(screen.getByText("38.2 °C")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "3 Aug 2026" }));
    expect(screen.getByText("0.42")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Previous month" }));
    expect(screen.getByRole("button", { name: "2 Jul 2026 · day temp." })).toBeEnabled();
    // the synthetic sample date is hidden, so July 2026 is the first month
    expect(screen.getByRole("button", { name: "Previous month" })).toBeDisabled();
  });

  it("adds year-round history, keeping the analysed value for a day both have", async () => {
    const past = (date: string, mean: number, satellite: string) => ({
      scene_id: date, date, kind: "temperature", satellite, sensor: "OLI/TIRS", resolution_m: 30,
      valid_pixel_fraction: 0.8, mean_lst_c: mean, min_lst_c: -2, max_lst_c: 9,
    });
    mockFetch({
      "GET /api/cities/1/heat": page([heat(1, "2026-08-11", 38.2)]),
      "GET /api/cities/1/vegetation": page([]),
      "GET /api/cities/1/history": [past("2026-08-11", 11, "Landsat 9"), past("2026-07-20", 24.6, "landsat 8")],
    });
    renderWithProviders(<DateBrowser cityId={1} />);
    await userEvent.click(await screen.findByRole("button", { name: "11 Aug 2026 · day temp." }));
    expect(screen.getByText("38.2 °C")).toBeInTheDocument();
    expect(screen.queryByText("11.0 °C")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Previous month" }));
    await userEvent.click(screen.getByRole("button", { name: "20 Jul 2026 · day temp." }));
    expect(screen.getByText("24.6 °C")).toBeInTheDocument();
  });

  it("says so when nothing has been processed", async () => {
    mockFetch({ "GET /api/cities/1/heat": page([]), "GET /api/cities/1/vegetation": page([]), "GET /api/cities/1/history": [] });
    renderWithProviders(<DateBrowser cityId={1} />);
    expect(await screen.findByText(/no processed satellite dates yet/i)).toBeInTheDocument();
  });
});
