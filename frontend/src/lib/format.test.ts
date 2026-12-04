import { describe, expect, it } from "vitest";

import { classifyUhvi, fmtArea, fmtCompact, fmtNdvi, fmtNumber, fmtSignedTemp, fmtTemp, NO_DATA } from "./format";

describe("missing values", () => {
  it.each([null, undefined, Number.NaN])("render %s as 'No data', never 0", (v) => {
    for (const f of [fmtNumber, fmtCompact, fmtTemp, fmtArea, fmtNdvi, fmtSignedTemp]) expect(f(v as number)).toBe(NO_DATA);
  });
  it("keeps a real zero", () => {
    expect(fmtNumber(0)).toBe("0");
    expect(fmtTemp(0)).toBe("0.0 °C");
  });
});

describe("formatting", () => {
  it("formats units", () => {
    expect(fmtTemp(35.04)).toBe("35.0 °C");
    expect(fmtSignedTemp(3.04)).toBe("+3.0 °C");
    expect(fmtSignedTemp(-1.26)).toBe("−1.3 °C");
    expect(fmtArea(1)).toBe("1.00 km²");
    expect(fmtNdvi(0.4213)).toBe("0.42");
    expect(fmtCompact(109028)).toBe("109k");
    expect(fmtCompact(5_183_700)).toBe("5.2m");
  });
});

describe("UHVI classes match the backend's equal-interval breaks", () => {
  it.each([
    [0, "Very Low"], [19.99, "Very Low"], [20, "Low"], [39.9, "Low"], [40, "Moderate"],
    [60, "High"], [79.99, "High"], [80, "Very High"], [100, "Very High"], [null, null],
  ])("%s → %s", (v, cls) => expect(classifyUhvi(v as number | null)).toBe(cls));
});
