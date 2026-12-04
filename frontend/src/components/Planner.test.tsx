import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import zones from "../test/fixtures/zones-dresden.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import Planner from "./Planner";

const ID = 835;

describe("Planner (real Dresden zones)", () => {
  it("lists ranked zones with numbers, drivers and measures", async () => {
    mockFetch({ [`GET /api/cities/${ID}/priority-zones`]: zones });
    renderWithProviders(<Planner cityId={ID} cityName="Dresden" onRequestLogin={() => {}} />);
    expect(await screen.findByRole("heading", { name: /Climate Action Planner · Dresden/ })).toBeInTheDocument();
    const summary = await screen.findByText((_, el) => el?.tagName === "P" && /^34 zones of contiguous cells/.test(el.textContent ?? ""));
    expect(summary).toHaveTextContent(/UHVI ≥ 74\.0 · 116,910 residents on 31\.5 km²/);
    const z1 = screen.getByRole("article", { name: /Zone 1/ });
    expect(within(z1).getByText(/10\.69 km² · 40,497 residents/)).toBeInTheDocument();
    expect(within(z1).getByText(/Driven by/)).toHaveTextContent("heat exposure");
    expect(within(z1).getByText("Cool and reflective surfaces")).toBeInTheDocument();
    expect(screen.getByText(/no cooling effect, cost or feasibility is estimated/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Zones \(GeoJSON\)/ })).toHaveAttribute(
      "href", `/api/cities/${ID}/export?format=geojson&layer=zones`);
  });

  it("changes the share of cells and shows a zone on the map", async () => {
    const { calls } = mockFetch({ [`GET /api/cities/${ID}/priority-zones`]: zones });
    const onShow = vi.fn();
    renderWithProviders(<Planner cityId={ID} onShowOnMap={onShow} onRequestLogin={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show zone 1 on the map" }));
    expect(onShow).toHaveBeenCalledWith(expect.objectContaining({ rank: 1, lat: zones.features[0]!.properties.lat }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: /Share of most vulnerable cells/ }), "5");
    expect(calls.some((c) => c.url.includes("top_percent=5"))).toBe(true);
  });

  it("asks visitors to log in before creating the action plan", async () => {
    mockFetch({ [`GET /api/cities/${ID}/priority-zones`]: zones, "GET /api/auth/me": [401, { error: { code: "x", message: "x" } }] });
    const login = vi.fn();
    renderWithProviders(<Planner cityId={ID} onRequestLogin={login} />);
    await userEvent.click(await screen.findByRole("button", { name: /Action plan \(PDF\)/ }));
    expect(login).toHaveBeenCalled();
  });
});
