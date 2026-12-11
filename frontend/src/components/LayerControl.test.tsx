import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { classRanges } from "../lib/format";
import LayerControl, { Legend } from "./LayerControl";

describe("Legend", () => {
  it("shows equal-interval ranges by default", () => {
    render(<Legend layer="uhvi" />);
    expect(screen.getByText("< 20.0")).toBeInTheDocument();
    expect(screen.getByText("≥ 80.0")).toBeInTheDocument();
    expect(screen.getByText(/equal intervals/)).toBeInTheDocument();
  });

  it("shows the run's own breaks and method (natural breaks)", () => {
    render(<Legend layer="uhvi" meta={{ classification_method: "jenks", class_breaks: [17.66, 35.97, 52.25, 69.52] }} />);
    expect(screen.getByText("< 17.7")).toBeInTheDocument();
    expect(screen.getByText("36.0–52.3")).toBeInTheDocument();
    expect(screen.getByText(/natural breaks/)).toBeInTheDocument();
  });

  it("lists only weighted components as drivers", () => {
    render(<Legend layer="driver" meta={{ weights: { H: 0.4, P: 0.3, G: 0.2, B: 0.1, S: 0 } }} />);
    expect(screen.getByText("Heat exposure")).toBeInTheDocument();
    expect(screen.queryByText("Social sensitivity")).not.toBeInTheDocument();
  });

  it("explains an untested robustness layer", () => {
    render(<Legend layer="stability" meta={{ sensitivity_tested: false }} />);
    expect(screen.getByText(/run a sensitivity analysis/)).toBeInTheDocument();
  });

  it("formats class ranges", () => {
    expect(classRanges([20, 40, 60, 80])).toEqual(["< 20.0", "20.0–40.0", "40.0–60.0", "60.0–80.0", "≥ 80.0"]);
  });
});

describe("LayerControl bar", () => {
  const props = {
    active: "uhvi" as const, onChange: vi.fn(), showGreenSpaces: false, onToggleGreen: vi.fn(), showCities: true,
    onToggleCities: vi.fn(), showSatellite: true, onToggleSatellite: vi.fn(), hasCity: true,
  };

  it("switches the analysis layer and marks the active one", () => {
    render(<LayerControl {...props} />);
    expect(screen.getByRole("radio", { name: /Vulnerability/ })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("radio", { name: /Heat/ }));
    expect(props.onChange).toHaveBeenCalledWith("heat");
  });

  it("toggles overlays", () => {
    render(<LayerControl {...props} />);
    fireEvent.click(screen.getAllByRole("button", { name: /Green spaces/ })[0]!);
    expect(props.onToggleGreen).toHaveBeenCalledWith(true);
  });
});
