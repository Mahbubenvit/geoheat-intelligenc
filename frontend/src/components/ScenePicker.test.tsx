import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockFetch, renderWithProviders } from "../test/utils";
import ScenePicker from "./ScenePicker";

const pass = (id: string, date: string, cloud: number | null, extra: object = {}) =>
  ({ id, date, platform: "landsat-9", cloud_cover: cloud, coverage: 1, usable: true, downloaded: false, ...extra });

const scenes = {
  dataset: "landsat", collection: "landsat-c2-l2", start: "2025-12-03", end: "2026-12-03",
  note: "Cloud cover is for the whole scene.",
  passes: [
    pass("LC09_A_20260307", "2026-03-07", 3, { downloaded: true }),
    pass("LC09_B_20260315", "2026-03-15", 62),
    pass("LC09_C_20260323", "2026-03-23", 8),
    pass("LC09_D_20260331", "2026-03-31", 1, { coverage: 0.6, usable: false }),
  ],
};
const routes = (extra: object = {}) => ({ "GET /api/cities/9/scenes": scenes, ...extra });

describe("ScenePicker", () => {
  it("lists passes with cloud cover, pre-selects stored days and hides cloudy ones", async () => {
    mockFetch(routes());
    renderWithProviders(<ScenePicker cityId={9} cityName="Dhaka" onClose={() => {}} />);
    const stored = await screen.findByRole("button", { name: /7 Mar 2026/, hidden: true });
    expect(stored).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", { name: /15 Mar 2026/, hidden: true })).not.toBeInTheDocument();  // 62 % > 40 %
    expect(screen.getByText(/1 cloudier than 40 % hidden/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /31 Mar 2026/, hidden: true })).toBeDisabled();             // partial coverage
  });

  it("downloads the chosen days and analyses only them", async () => {
    const { calls } = mockFetch(routes({
      "POST /api/analysis/run": () => {
        const n = calls.filter((c) => c.method === "POST").length;
        return [202, { id: 100 + n, status: "queued" }];
      },
      "GET /api/analysis/jobs/101": { id: 101, status: "succeeded", result_summary: { progress: ["landsat: 1 downloaded"] } },
      "GET /api/analysis/jobs/102": { id: 102, status: "succeeded", result_summary: { progress: ["Exports written"], uhvi: { scored_units: 4500, units: 4900 } } },
    }));
    renderWithProviders(<ScenePicker cityId={9} cityName="Dhaka" onClose={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /23 Mar 2026/, hidden: true }));
    await userEvent.click(screen.getByRole("button", { name: /Download and analyse/, hidden: true }));
    await waitFor(() => expect(screen.getByText(/4,500 of 4,900 cells scored/)).toBeInTheDocument(), { timeout: 9000 });
    const posts = calls.filter((c) => c.method === "POST").map((c) => JSON.parse(String(c.init!.body)));
    expect(posts[0]).toEqual({ city_id: 9, job_type: "ingest_satellite",
      parameters: { datasets: ["landsat"], scene_ids: ["LC09_A_20260307", "LC09_C_20260323"] } });
    expect(posts[1]).toEqual({ city_id: 9, job_type: "full", parameters: { scene_ids: ["LC09_A_20260307", "LC09_C_20260323"] } });
    expect(screen.getByRole("button", { name: /Done – show results/, hidden: true })).toBeInTheDocument();
  }, 15000);

  it("shows a catalogue error instead of an empty list", async () => {
    mockFetch({ "GET /api/cities/9/scenes": [502, { error: { code: "upstream_unavailable", message: "The satellite catalogue could not be searched" } }] });
    renderWithProviders(<ScenePicker cityId={9} cityName="Dhaka" onClose={() => {}} />);
    expect(await screen.findByText(/could not be searched/)).toBeInTheDocument();
  });
});
