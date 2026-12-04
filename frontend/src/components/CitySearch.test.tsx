import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import hits from "../test/fixtures/search-dresdn.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import CitySearch from "./CitySearch";

describe("CitySearch", () => {
  it("finds cities despite typos and selects with the keyboard", async () => {
    const { calls } = mockFetch({ "GET /api/cities/search": hits });
    const onSelect = vi.fn();
    renderWithProviders(<CitySearch onSelect={onSelect} />);

    const box = screen.getByRole("combobox", { name: /search cities/i });
    await userEvent.type(box, "dresdn");
    const option = await screen.findByRole("option", { name: /Dresden/ });
    expect(option).toHaveTextContent("Germany");
    expect(calls.at(-1)!.url).toContain("q=dresdn");

    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ name: "Dresden", country_iso: "DEU" }));
    expect(box).toHaveValue("Dresden, Germany");
  });

  it("does not query for a single character", async () => {
    const { calls } = mockFetch({});
    renderWithProviders(<CitySearch onSelect={() => {}} />);
    await userEvent.type(screen.getByRole("combobox"), "d");
    await new Promise((r) => setTimeout(r, 350));
    expect(calls.filter((c) => c.url.startsWith("/api/cities/search"))).toHaveLength(0);
  });

  it("says when nothing matches", async () => {
    mockFetch({ "GET /api/cities/search": [] });
    renderWithProviders(<CitySearch onSelect={() => {}} />);
    await userEvent.type(screen.getByRole("combobox"), "zzqx");
    await waitFor(() => expect(screen.getByText(/No cities match/)).toBeInTheDocument());
  });
});
