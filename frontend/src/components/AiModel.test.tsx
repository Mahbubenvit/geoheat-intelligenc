import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { mockFetch, renderWithProviders } from "../test/utils";
import AiModel from "./AiModel";

const score = (name: string, r2: number) => ({ name, r2, rmse_c: 1.7, mae_c: 1.2 });
const report = {
  run_date: "2026-12-03T09:00:00Z", trained_at: "2026-12-05T00:00:00Z", outdated: false, cells_used: 4, cells_total: 5,
  block_km: 2, folds: 5, cell_m: 250, lst_mean_c: 40, lst_sd_c: 3.8, chosen_model: "Random forest, with surroundings",
  models: [score("Linear regression, with surroundings", 0.77), score("Random forest, with surroundings", 0.79)],
  importance: [{ feature: "ndvi", label: "Vegetation (NDVI)", r2_drop: 0.66 }, { feature: "population", label: "Population", r2_drop: 0.01 }],
  cells: [[0, 0, 36, 37], [1, 0, 40, 40], [0, 1, 42, 38], [1, 1, 44, 43]],
};

describe("AiModel", () => {
  it("shows accuracy, the comparison, influences, maps and limits", async () => {
    mockFetch({ "GET /api/cities/1/ai-model": report });
    renderWithProviders(<AiModel cityId={1} cityName="Dresden" />);
    expect(await screen.findByText(/random forest explains 0\.79 of the variation, linear regression 0\.77/i)).toBeInTheDocument();
    expect(screen.getByText(/vegetation \(ndvi\) matters most/i)).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: /^map:/i })).toHaveLength(3);
    expect(screen.getByText(/it does not forecast/i)).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("warns when the city was re-analysed after training", async () => {
    mockFetch({ "GET /api/cities/1/ai-model": { ...report, outdated: true } });
    renderWithProviders(<AiModel cityId={1} />);
    expect(await screen.findByRole("status")).toHaveTextContent(/train it again/i);
  });

  it("explains how to train when there is no model", async () => {
    mockFetch({ "GET /api/cities/1/ai-model": () => null });
    renderWithProviders(<AiModel cityId={1} />);
    expect(await screen.findByText(/no model has been trained/i)).toBeInTheDocument();
  });
});
