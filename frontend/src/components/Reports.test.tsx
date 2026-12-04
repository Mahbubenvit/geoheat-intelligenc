import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockFetch, renderWithProviders } from "../test/utils";
import Reports from "./Reports";

const analyst = { id: 7, name: "Ana", email: "ana@example.org", role: "analyst", is_active: true, created_at: "2026-01-01" };
const report = { id: 3, user_id: 7, city_id: 9, title: "Heat action plan – Dhaka", report_type: "action_plan", format: "pdf",
  download_url: "/api/reports/3/download", created_at: "2026-12-04T02:00:00Z" };

describe("Reports", () => {
  it("offers public data downloads and asks visitors to log in for reports", async () => {
    mockFetch({ "GET /api/auth/me": [401, { error: { code: "x", message: "x" } }] });
    renderWithProviders(<Reports cityId={9} cityName="Dhaka" onRequestLogin={() => {}} />);
    expect(screen.getByRole("link", { name: /Complete data bundle/ })).toHaveAttribute("href", "/api/cities/9/export?format=bundle&layer=cells");
    expect(screen.getByRole("link", { name: /UHVI cells \(CSV\)/ })).toHaveAttribute("href", "/api/cities/9/export?format=csv&layer=cells");
    expect(await screen.findByRole("button", { name: /Log in to create reports/ })).toBeInTheDocument();
  });

  it("creates a report and lists earlier ones", async () => {
    sessionStorage.setItem("geoheat.token", "tok");
    const { calls } = mockFetch({
      "GET /api/auth/me": analyst,
      "GET /api/reports": { items: [report], total: 1, limit: 50, offset: 0 },
      "POST /api/reports/generate": [201, report],
      "GET /api/reports/3/download": new Blob(["%PDF-"]),
    });
    globalThis.URL.createObjectURL = () => "blob:x";
    globalThis.URL.revokeObjectURL = () => {};
    renderWithProviders(<Reports cityId={9} cityName="Dhaka" onRequestLogin={() => {}} />);
    expect(await screen.findByText("Heat action plan – Dhaka")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /Action plan/ }));
    await userEvent.click(screen.getByRole("button", { name: /Create and download/ }));
    const post = calls.find((c) => c.method === "POST")!;
    expect(JSON.parse(String(post.init!.body))).toEqual({ city_id: 9, report_type: "action_plan", format: "pdf" });
    sessionStorage.clear();
  });

  it("needs another city for a comparison", async () => {
    sessionStorage.setItem("geoheat.token", "tok");
    mockFetch({ "GET /api/auth/me": analyst, "GET /api/reports": { items: [], total: 0, limit: 50, offset: 0 } });
    renderWithProviders(<Reports cityId={9} onRequestLogin={() => {}} />);
    await userEvent.click(await screen.findByRole("radio", { name: /City comparison/ }));
    expect(screen.getByRole("button", { name: /Create and download/ })).toBeDisabled();
    expect(screen.getByPlaceholderText("Compare with…")).toBeInTheDocument();
    sessionStorage.clear();
  });
});
