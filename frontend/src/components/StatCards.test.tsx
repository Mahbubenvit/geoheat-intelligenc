import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { CityStatistics } from "../api/types";
import berlin from "../test/fixtures/statistics-berlin.json";
import dresden from "../test/fixtures/statistics-dresden.json";
import StatCards from "./StatCards";

const LABELS = ["Avg. land surface temp.", "High heat exposure area", "Population exposed", "Average NDVI", "Heat vulnerability (UHVI)"];

describe("StatCards", () => {
  it("shows the five dashboard cards from the spec", () => {
    render(<StatCards stats={dresden as CityStatistics} loading={false} />);
    const cards = screen.getAllByTestId("stat-card");
    expect(cards.map((c) => c.textContent)).toEqual(LABELS.map((l) => expect.stringContaining(l)));
  });

  it("formats real values with dates", () => {
    render(<StatCards stats={dresden as CityStatistics} loading={false} />);
    const lst = screen.getAllByTestId("stat-card")[0]!;
    expect(within(lst).getByText("35.0 °C")).toBeInTheDocument();
    expect(lst).toHaveTextContent("15 Jul 2025");
  });

  it("shows 'No data' (never 0) for a city without results", () => {
    render(<StatCards stats={berlin as CityStatistics} loading={false} />);
    const values = screen.getAllByTestId("stat-card").map((c) => c.querySelector("div.text-xl")!.textContent);
    expect(values).toEqual(["No data", "No data", "No data", "No data", "No data"]);
    expect(screen.queryByText(/^0/)).not.toBeInTheDocument();
  });
});
