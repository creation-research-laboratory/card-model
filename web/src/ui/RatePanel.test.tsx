/**
 * The rate panel: §2.5 and §2.8 reproduced from the bundled datasets, the
 * rules §5.3 sets for stating them, and the download.
 *
 * @vitest-environment happy-dom
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { RatePanel, binLabel, binPlace, peakBin, percent } from "./RatePanel.js";
import { PreferencesProvider, STORAGE_KEY } from "./preferences.js";
import { bundledDataset, makeSource } from "../model/testData.js";
import type { CalibrationRequest, RangePolicy, RangesCsvTable, RateBin } from "../model/types.js";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const source = makeSource();

let container: HTMLDivElement;
let root: Root;
let saved: { name: string }[];

beforeEach(() => {
  localStorage.clear();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  saved = [];
  vi.stubGlobal("URL", { ...URL, createObjectURL: () => "blob:fake", revokeObjectURL: () => {} });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    saved.push({ name: this.download });
  });
});

afterEach(async () => {
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  act(() => root.unmount());
  container.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function show(
  clade: string,
  { boundary = "kpg", policy = "midpoint" as RangePolicy, powerUser = false,
    onDownload = vi.fn(async (_table: RangesCsvTable) => "# file\n") } = {},
) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ powerUser }));
  const request: CalibrationRequest = {
    chronology: "masoretic", boundary, iceAge: "default", mode: "flood_only",
  };
  const calibration = await source.calibrate(request);
  const dataset = bundledDataset(clade);
  const series = await source.intervals(calibration, dataset, { policy });
  act(() => {
    root.render(
      <PreferencesProvider>
        <RatePanel series={series} dataset={dataset} calibration={calibration}
                   onDownload={onDownload} willStartDownload />
      </PreferencesProvider>,
    );
  });
  return { series, onDownload };
}

const text = () => container.textContent!;
const phase = (p: string) => container.querySelector(`.rate-phase[data-phase="${p}"]`)!;
const bars = (p: string, kind: string) => [...phase(p).querySelectorAll(`.rate-bar.${kind}`)];

describe("§2.5 and §2.8, in the browser", () => {
  it("bins Proboscidea at K/Pg after the Flood, peaking at 0.300 a year", async () => {
    await show("proboscidea", { policy: "maximum" });
    expect(container.querySelector(".rate-hero")!.textContent).toBe("0%");
    expect(text()).toContain("0 inside it, 217 after it");
    // Nothing to draw inside the Flood, and it says so rather than an empty chart.
    expect(phase("flood").querySelector("svg")).toBeNull();
    expect(phase("flood").textContent).toContain("No species first or last appears inside the Flood");
    expect(phase("post_flood").querySelector(".rate-peak")!.textContent).toBe(
      "Peak: 0.300 species a year, 100–500 years after the Flood (120 species).");
    // One origination bar per nonzero bin: 10–100, 100–500, 500–1,000, 1,000–2,000.
    expect(bars("post_flood", "origination")).toHaveLength(4);
  });

  it("counts ammonoid genera per day inside the Flood, never per year", async () => {
    await show("ammonoidea");
    expect(container.querySelector(".rate-hero")!.textContent).toBe("100%");
    const flood = phase("flood");
    expect(flood.querySelector("h4")!.textContent).toMatch(/^Inside the Flood, per day/);
    expect(flood.querySelector(".rate-peak")!.textContent).toBe(
      "Peak: 43.8 genera a day, days 30–60 of the Flood (1,313 genera).");
    expect(flood.textContent).not.toMatch(/year/);
    expect(text()).toContain("This counts genera, not species.");
  });

  it("puts 169 proboscideans in the Flood at N/Q, and calls the 35 on its end a tie", async () => {
    await show("proboscidea", { boundary: "nq", policy: "maximum" });
    expect(container.querySelector(".rate-hero")!.textContent).toBe("78%");
    expect(text()).toContain("169 inside it, 48 after it");
    expect(phase("post_flood").querySelector(".rate-peak")!.textContent).toContain(
      "35.0 species a year, 0–1 years after the Flood (35 species)");
    expect(text()).toContain("35 first appearances sit exactly on the Flood’s end");
  });
});

describe("what §5.3 asks of it", () => {
  it("draws no extinction bar where turnover is unresolved, and marks the bin", async () => {
    const { series } = await show("ammonoidea");
    const flood = series.bins.filter((b) => b.phase === "flood");
    const unresolved = flood.filter((b) => !b.turnoverResolved);
    expect(unresolved.length).toBeGreaterThan(0);
    const groups = [...phase("flood").querySelectorAll(".rate-bin")];
    groups.forEach((g, i) => {
      const resolved = flood[i].turnoverResolved;
      expect(g.getAttribute("data-resolved")).toBe(String(resolved));
      if (!resolved) {
        expect(g.querySelector(".rate-bar.extinction")).toBeNull();
        expect(g.querySelector(".rate-unresolved")!.textContent).toBe("≈");
      }
    });
    expect(text()).toContain(`Turnover is unresolved in ${unresolved.length} bins`);
  });

  it("still draws extinctions where turnover is resolved", async () => {
    // Ammonoidea at K/Pg: no originations after the Flood, but Scaphites,
    // Baculites and Libycoceras die out there.
    await show("ammonoidea");
    expect(bars("post_flood", "origination")).toHaveLength(0);
    expect(bars("post_flood", "extinction").length).toBeGreaterThan(0);
  });

  it("never draws a nonzero count as nothing", async () => {
    // Midpoint: one origination in 2,000–4,399 years, 0.0004 a year against a
    // peak of 0.3, which at scale would be a fraction of a pixel.
    const { series } = await show("proboscidea");
    const post = series.bins.filter((b) => b.phase === "post_flood");
    expect(post[post.length - 1].originations).toBe(1);
    const drawn = bars("post_flood", "origination");
    expect(drawn).toHaveLength(post.filter((b) => b.originations > 0).length);
    for (const bar of drawn) {
      const [, base, top] = /^M[\d.-]+,([\d.]+)V[\d.]+Q[\d.-]+,([\d.]+)/.exec(bar.getAttribute("d")!)!;
      expect(Number(base) - Number(top)).toBeGreaterThanOrEqual(1.5);
    }
  });

  it("drops the caveats and notes for a power user, and keeps the numbers", async () => {
    // Each case shows notes to everyone else: Ammonoidea at K/Pg has
    // unresolved bins, Proboscidea at N/Q first appearances on the Flood's
    // end, and both are counted from interpolated positions.
    const cases = [["ammonoidea", "kpg", "midpoint"], ["proboscidea", "nq", "maximum"]] as const;
    for (const [clade, boundary, policy] of cases) {
      await show(clade, { boundary, policy, powerUser: true });
      expect(container.querySelector(".rate-caveat")).toBeNull();
      expect(container.querySelector(".notice")).toBeNull();
      expect(text()).not.toContain("not measured speciation or extinction rates");
      expect(text()).not.toContain("laid side by side between presets");
      expect(container.querySelector(".rate-hero")!.textContent).toMatch(/%$/);
      expect(container.querySelectorAll(".rate-peak").length).toBeGreaterThan(0);
    }
  });

  it("keeps the ≈ marks for a power user, explained on hover", async () => {
    await show("ammonoidea", { powerUser: true });
    const bin = container.querySelector('.rate-bin[data-resolved="false"]')!;
    expect(bin.querySelector(".rate-unresolved")!.textContent).toBe("≈");
    expect(bin.querySelector("title")!.textContent).toContain("turnover is unresolved");
  });

  it("says the counts are interpolated when they are", async () => {
    const { series } = await show("proboscidea");
    expect(series.exact).toBe(false);
    expect(text()).toContain("Counted from interpolated positions");
  });

  it("states a range's length in a unit a reader can picture", async () => {
    // Proboscidea at N/Q, maximum: the ranges originating in days 120–240 run
    // centuries past the Flood. A length is not a rate, so years are honest.
    await show("proboscidea", { boundary: "nq", policy: "maximum" });
    const row = [...container.querySelectorAll("details.table-view tbody tr")]
      .find((r) => r.querySelector("th")!.textContent === "days 120–240 of the Flood")!;
    expect(row.textContent).toMatch(/300 years/);
    const early = [...container.querySelectorAll("details.table-view tbody tr")]
      .find((r) => r.querySelector("th")!.textContent === "days 30–60 of the Flood")!;
    expect(early.textContent).toMatch(/1\.56 days/);
  });

  it("lists every bin in its table", async () => {
    const { series } = await show("testudines");
    const rows = container.querySelectorAll("details.table-view tbody tr");
    expect(rows).toHaveLength(series.bins.length);
    expect(rows[0].querySelector("th")!.textContent).toBe("days 0–1 of the Flood");
  });
});

describe("the download", () => {
  it("asks for the chosen table and names the file for what it holds", async () => {
    const { onDownload } = await show("proboscidea", { boundary: "nq", policy: "maximum" });
    const select = container.querySelector<HTMLSelectElement>(".rate-download select")!;
    act(() => {
      select.value = "ranges";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    const button = container.querySelector<HTMLButtonElement>(".rate-download button")!;
    await act(async () => { button.click(); });
    expect(onDownload).toHaveBeenCalledWith("ranges");
    expect(saved).toEqual([{ name: "card-ranges-proboscidea-masoretic-nq-maximum-ranges.csv" }]);
    expect(text()).toMatch(/5\.8\sMB download/);
  });

  it.each([false, true])("shows the package's error instead of saving (power user: %s)", async (powerUser) => {
    const onDownload = vi.fn(async () => { throw new Error("the model would not boot"); });
    await show("proboscidea", { onDownload, powerUser });
    await act(async () => {
      container.querySelector<HTMLButtonElement>(".rate-download button")!.click();
    });
    expect(container.querySelector("[role=alert]")!.textContent).toContain("the model would not boot");
    expect(saved).toEqual([]);
  });
});

describe("helpers", () => {
  const bin = (phase: "flood" | "post_flood", lo: number, hi: number, o = 0, rate = 0): RateBin => ({
    phase, lo, hi, originations: o, extinctions: 0, originationRate: rate, extinctionRate: 0,
    standingDiversity: 0, medianDuration: null, turnoverResolved: true,
  });

  it("labels bins in their own units", () => {
    expect(binLabel(bin("flood", 240, 365.25))).toBe("240–365");
    expect(binLabel(bin("post_flood", 2000, 4399))).toBe("2,000–4,399");
    expect(binPlace(bin("flood", 30, 60))).toBe("days 30–60 of the Flood");
    expect(binPlace(bin("post_flood", 100, 500))).toBe("100–500 years after the Flood");
  });

  it("never rounds a nonzero share to 0% or 100%", () => {
    expect(percent(0, 217)).toBe("0%");
    expect(percent(1, 217)).toBe("<1%");
    expect(percent(169, 217)).toBe("78%");
    expect(percent(2835, 2836)).toBe(">99%");
    expect(percent(2836, 2836)).toBe("100%");
    expect(percent(0, 0)).toBe("0%");
  });

  it("finds the peak among bins that originate anything", () => {
    expect(peakBin([bin("flood", 0, 1)])).toBeNull();
    const peak = bin("post_flood", 100, 500, 120, 0.3);
    expect(peakBin([bin("post_flood", 10, 100, 12, 0.133), peak, bin("post_flood", 500, 1000, 79, 0.158)]))
      .toBe(peak);
  });
});
