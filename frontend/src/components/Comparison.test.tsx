import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import analysed from "../test/fixtures/analysed-cities.json";
import compare from "../test/fixtures/compare-dresden-berlin.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import Comparison from "./Comparison";

const ids = compare.cities.map((c) => c.city_id);

describe("Comparison", () => {
  it("asks for at least two cities and offers the cities that have results", async () => {
    mockFetch({ "GET /api/cities/analysed": analysed });
    const onChange = vi.fn();
    renderWithProviders(<Comparison ids={[ids[1]!]} onChange={onChange} />);
    expect(screen.getByText(/Add two to 10 cities/)).toBeInTheDocument();
    const quick = await screen.findByRole("button", { name: /Dresden/ });
    await userEvent.click(quick);
    expect(onChange).toHaveBeenCalledWith([ids[1], analysed[0]!.id]);
  });

  it("charts comparable metrics, shows No data, and does not compare the UHVI", async () => {
    mockFetch({ [`GET /api/cities/compare?ids=${ids.join("%2C")}`]: compare, "GET /api/cities/analysed": analysed });
    const onChange = vi.fn();
    renderWithProviders(<Comparison ids={ids} onChange={onChange} />);
    const card = (await screen.findByRole("heading", { name: "Mean daytime land surface temperature" })).closest("section")!;
    await userEvent.click(within(card).getByRole("button", { name: /table/i }));
    expect(within(card).getByText("40.4")).toBeInTheDocument();       // Dresden, real Landsat
    expect(within(card).getAllByText("No data").length).toBeGreaterThan(0);    // Berlin, not processed
    expect(screen.getByText(/UHVI itself is/)).toBeInTheDocument();
    expect(screen.getByText(/no processed\s+results yet/)).toHaveTextContent("Berlin");
    expect(screen.queryByLabelText("Cities with results")).not.toBeInTheDocument(); // Dresden is already compared
    await userEvent.click(screen.getByRole("button", { name: "Remove Berlin" }));
    expect(onChange).toHaveBeenCalledWith([ids[0]]);
  });
});
