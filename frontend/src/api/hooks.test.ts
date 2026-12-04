import { describe, expect, it } from "vitest";

import { mockFetch } from "../test/utils";
import { fetchAllFeatures } from "./hooks";

const feat = (id: number) => ({ type: "Feature", id, geometry: null, properties: {} });

describe("fetchAllFeatures", () => {
  it("follows pages until metadata.total is reached", async () => {
    const { calls } = mockFetch({
      "GET /api/cities/1/vulnerability?limit=5000&offset=0": { type: "FeatureCollection", features: Array.from({ length: 5000 }, (_, i) => feat(i)), metadata: { total: 5297, is_sample: false } },
      "GET /api/cities/1/vulnerability?limit=5000&offset=5000": { type: "FeatureCollection", features: Array.from({ length: 297 }, (_, i) => feat(5000 + i)), metadata: { total: 5297 } },
    });
    const fc = await fetchAllFeatures("/api/cities/1/vulnerability");
    expect(fc.features).toHaveLength(5297);
    expect(fc.metadata.is_sample).toBe(false);
    expect(calls).toHaveLength(2);
  });

  it("makes one request when everything fits", async () => {
    const { calls } = mockFetch({
      "GET /api/cities/1/population": { type: "FeatureCollection", features: [feat(1)], metadata: { total: 1 } },
    });
    expect((await fetchAllFeatures("/api/cities/1/population")).features).toHaveLength(1);
    expect(calls).toHaveLength(1);
  });
});
