import { describe, expect, it } from "vitest";

import errorFixture from "../test/fixtures/error-404.json";
import { mockFetch } from "../test/utils";
import { api, ApiError, buildUrl, configureAuth } from "./client";

describe("buildUrl", () => {
  it("skips empty values and repeats arrays", () => {
    expect(buildUrl("/api/x", { a: 1, b: undefined, c: "", d: ["High", "Very High"] }))
      .toBe("/api/x?a=1&d=High&d=Very+High");
  });
});

describe("request", () => {
  it("parses the API error envelope", async () => {
    mockFetch({ "GET /api/cities/9999999": [404, errorFixture] });
    const err = await api.get("/api/cities/9999999").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 404, code: "not_found", message: "City 9999999 not found" });
  });

  it("reports an unreachable backend clearly", async () => {
    const { fn } = mockFetch({});
    fn.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(api.get("/api/health")).rejects.toMatchObject({ code: "network_error" });
  });

  it("sends the bearer token and signals 401s", async () => {
    let unauthorized = 0;
    configureAuth(() => "tok123", () => unauthorized++);
    const { calls } = mockFetch({ "GET /api/auth/me": [401, { error: { code: "unauthorized", message: "Invalid or expired token" } }] });
    await expect(api.get("/api/auth/me")).rejects.toBeInstanceOf(ApiError);
    expect((calls[0]!.init!.headers as Record<string, string>).Authorization).toBe("Bearer tok123");
    expect(unauthorized).toBe(1);
    configureAuth(() => null, () => {});
  });
});
