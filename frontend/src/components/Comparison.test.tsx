import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import compare from "../test/fixtures/compare-dresden-berlin.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import Comparison from "./Comparison";

const ids = compare.cities.map((c) => c.city_id);

describe("Comparison", () => {
  it("asks for at least two cities", () => {
    mockFetch({});
    renderWithProviders(<Comparison ids={[ids[0]!]} onChange={() => {}} />);
    expect(screen.getByText(/Add two to five cities/)).toBeInTheDocument();
  });

  it("charts comparable metrics, shows No data, and does not compare the UHVI", async () => {
    mockFetch({ [`GET /api/cities/compare?ids=${ids.join("%2C")}`]: compare });
    const onChange = vi.fn();
    renderWithProviders(<Comparison ids={ids} onChange={onChange} />);
    const card = (await screen.findByRole("heading", { name: "Mean daytime land surface temperature" })).closest("section")!;
    await userEvent.click(within(card).getByRole("button", { name: /table/i }));
    expect(within(card).getByText("40.4")).toBeInTheDocument();       // Dresden, real Landsat
    expect(within(card).getByText("No data")).toBeInTheDocument();    // Berlin, not processed
    expect(screen.getByText(/UHVI itself is/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove Berlin" }));
    expect(onChange).toHaveBeenCalledWith([ids[0]]);
  });
});
