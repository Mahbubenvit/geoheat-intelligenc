import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import dashboard from "../test/fixtures/dashboard-dresden.json";
import model from "../test/fixtures/uhvi-model.json";
import { mockFetch, renderWithProviders } from "../test/utils";
import ModelSettings from "./ModelSettings";

const ID = dashboard.city_id;
const analyst = { id: 7, name: "Ana", email: "ana@example.org", role: "analyst", is_active: true, created_at: "2026-01-01" };
const routes = {
  "GET /api/auth/me": analyst,
  "GET /api/analysis/uhvi-model": model,
  [`GET /api/cities/${ID}/dashboard`]: dashboard,
  [`GET /api/cities/${ID}/social-indicator`]: null,
};

describe("ModelSettings", () => {
  it("starts from the run on the map and keeps S off without an indicator", async () => {
    sessionStorage.setItem("geoheat.token", "tok");
    mockFetch(routes);
    renderWithProviders(<ModelSettings cityId={ID} onRequestLogin={() => {}} />);
    expect(await screen.findByText(/Shown on the map: uhvi-0.3/)).toBeInTheDocument();
    expect(await screen.findByRole("slider", { name: /Weight Heat exposure/ })).toHaveValue("0.4");
    expect(screen.getByRole("slider", { name: /Weight Social sensitivity/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "With social" })).toBeDisabled();
    expect(screen.getByRole("radio", { name: /natural breaks/ })).toBeChecked();
    sessionStorage.clear();
  });

  it("requires weights summing to 1 and submits a recompute job", async () => {
    sessionStorage.setItem("geoheat.token", "tok");
    const { calls } = mockFetch({ ...routes, "POST /api/analysis/run": [202, { id: 9, status: "queued", job_type: "vulnerability" }],
      "GET /api/analysis/jobs/9": { id: 9, status: "running", result_summary: null } });
    renderWithProviders(<ModelSettings cityId={ID} onRequestLogin={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Equal" }));
    expect(screen.getByText(/Sum 1.00/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: /quantiles/ }));
    await userEvent.click(screen.getByRole("button", { name: /Recompute UHVI/ }));
    const post = calls.find((c) => c.method === "POST")!;
    expect(JSON.parse(String(post.init!.body))).toMatchObject({
      city_id: ID, job_type: "vulnerability",
      parameters: { weights: { H: 0.25, P: 0.25, G: 0.25, B: 0.25, S: 0 }, classification_method: "quantile" },
    });
    sessionStorage.clear();
  });

  it("is read-only for visitors", async () => {
    mockFetch({ ...routes, "GET /api/auth/me": [401, { error: { code: "unauthorized", message: "x" } }] });
    renderWithProviders(<ModelSettings cityId={ID} onRequestLogin={() => {}} />);
    expect(await screen.findByRole("button", { name: /Log in as an analyst/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Recompute UHVI/ })).not.toBeInTheDocument();
  });
});
