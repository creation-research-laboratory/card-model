/**
 * The post-Flood speciation rate: the arithmetic, the numbers it gives for
 * the bundled clades, the claim the table makes about what moves it, and the
 * table itself.
 *
 * @vitest-environment happy-dom
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PostFloodRates, postFloodRate, type RateRow } from "./PostFloodRates.js";
import { PreferencesProvider, STORAGE_KEY } from "./preferences.js";
import { POLICIES, windowFor } from "../model/ranges.js";
import { bundledDataset, makeSource, precomputedData } from "../model/testData.js";
import type { CalibrationRequest, Chronology, MappedInterval } from "../model/types.js";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const source = makeSource();
const CLADES = ["proboscidea", "testudines", "ammonoidea"] as const;
const datasets = CLADES.map((k) => bundledDataset(k));

async function rates(request: Partial<CalibrationRequest>, policy = "midpoint" as const) {
  const calibration = await source.calibrate({
    chronology: "masoretic", boundary: "kpg", iceAge: "default", mode: "flood_only", ...request,
  });
  return Promise.all(datasets.map(async (d) =>
    postFloodRate((await source.intervals(calibration, d, { policy })).window, calibration.chronology)));
}

describe("the rate", () => {
  it("is the post-Flood census over the years since the Flood ended", async () => {
    const [proboscidea, testudines, ammonoidea] = await rates({});
    expect(proboscidea).toEqual({ originations: 217, total: 217, years: 4399, perYear: 217 / 4399 });
    expect(testudines).toMatchObject({ originations: 709, total: 1055 });
    expect(ammonoidea).toMatchObject({ originations: 0, total: 2836, perYear: 0 });
  });

  it("falls as the boundary moves the record into the Flood", async () => {
    const counts = async (boundary: string) =>
      (await rates({ boundary })).map((r) => r.originations);
    expect(await counts("pt")).toEqual([217, 1055, 2121]);
    expect(await counts("kpg")).toEqual([217, 709, 0]);
    expect(await counts("nq")).toEqual([51, 105, 0]);
  });

  it("takes its years from the chronology", async () => {
    const [proboscidea] = await rates({ chronology: "septuagint" });
    expect(proboscidea.years).toBe(5323);
    expect(proboscidea.originations).toBe(217);
  });

  it("counts a first appearance on the Flood's end as after it", () => {
    const chron: Chronology = {
      ageOfEarth: 6056, floodStartDate: 1656, floodEndDate: 1657, iceAgeEndDate: 3500,
    };
    const at = (age: number): MappedInterval => ({
      label: "x", group: null, id: null, extant: false, occurrences: null,
      fadSecularAge: age * 1e4, ladSecularAge: age * 1e4, inRange: true,
      fadTrueAge: age, ladTrueAge: age, fadBracket: [age, age], ladBracket: [age, age],
      acceleration: null, zeroLength: true,
    } as unknown as MappedInterval);
    const window = windowFor([at(4399), at(4399.5), at(100)], chron);
    expect(postFloodRate(window, chron)).toMatchObject({ originations: 2, total: 3 });
  });

  // The table tells the reader the Ice Age setting does not move the rate.
  // That is a claim about every preset, so it is checked on every preset.
  it("does not move with the Ice Age setting, as the table says", async () => {
    const offsets = Object.keys(precomputedData.ice_age_offsets.options);
    for (const chronology of Object.keys(precomputedData.chronologies)) {
      for (const boundary of Object.keys(precomputedData.boundaries)) {
        for (const policy of POLICIES) {
          const seen = new Set<string>();
          for (const iceAge of offsets) {
            const r = await rates({ chronology, boundary, iceAge }, policy as "midpoint");
            seen.add(r.map((x) => x.originations).join("/"));
          }
          expect([...seen], `${chronology} ${boundary} ${policy}`).toHaveLength(1);
        }
      }
    }
  }, 60_000);
});

describe("the table", () => {
  let container: HTMLDivElement;
  let root: Root;
  beforeEach(() => {
    localStorage.clear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });
  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  const rate = (originations: number, total: number) =>
    ({ originations, total, years: 4399, perYear: originations / 4399 });
  const ROWS: RateRow[] = [
    { key: "proboscidea", label: "Proboscidea", rank: "species", upload: false, shown: true,
      result: rate(217, 217), stale: false },
    { key: "testudines", label: "Testudines", rank: "species", upload: false, shown: false,
      result: rate(709, 1055), stale: true },
    { key: "ammonoidea", label: "Ammonoidea", rank: "genus", upload: false, shown: false,
      result: rate(0, 2836), stale: false },
    { key: "upload:", label: "Mine", rank: null, upload: true, shown: false,
      result: null, stale: false },
  ];

  function render(rows = ROWS, onSelect = vi.fn(), powerUser = false) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ powerUser }));
    act(() => root.unmount());
    root = createRoot(container);
    act(() => {
      root.render(<PreferencesProvider><PostFloodRates rows={rows} onSelect={onSelect} /></PreferencesProvider>);
    });
    return onSelect;
  }
  const cells = () => [...container.querySelectorAll("tbody tr")]
    .map((tr) => [...tr.children].map((c) => c.textContent));

  it("gives each clade its count, rate and interval, in its own rank", () => {
    render();
    expect(cells()).toEqual([
      ["Proboscidea", "217 of 217 species", "0.0493 species", "20.3 yr"],
      ["Testudines", "709 of 1,055 species", "0.161 species", "6.20 yr"],
      ["Ammonoidea", "0 of 2,836 genera", "none", "—"],
      ["Mine your file", "working it out…"],
    ]);
  });

  it("marks the clade on the chart, and charts another on a click", () => {
    const onSelect = render();
    const rows = [...container.querySelectorAll("tbody tr")];
    expect(rows.map((r) => r.getAttribute("aria-current"))).toEqual(["true", null, null, null]);
    expect(rows[0].querySelector("button")).toBeNull();
    act(() => { rows[2].querySelector("button")!.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    expect(onSelect).toHaveBeenCalledWith("ammonoidea");
  });

  it("marks a row still waiting for the new calibration", () => {
    render();
    const rows = [...container.querySelectorAll("tbody tr")];
    expect(rows.map((r) => r.classList.contains("stale"))).toEqual([false, true, false, false]);
    expect(rows[1].getAttribute("aria-busy")).toBe("true");
  });

  it("states what it divides by and that it is not a measured rate", () => {
    render();
    const caveat = container.querySelector(".rate-caveat")!.textContent!;
    expect(caveat).toContain("divided by the 4,399 years since it ended");
    expect(caveat).toContain("not a measured speciation rate");
    expect(caveat).toContain("Ammonoidea counts genera, not species.");
    expect(container.textContent).toContain("The Ice Age setting leaves it unchanged");
  });

  it("drops the caveats for a power user and keeps the table", () => {
    render(ROWS, vi.fn(), true);
    expect(container.querySelector(".rate-caveat")).toBeNull();
    expect(container.textContent).not.toContain("not a measured speciation rate");
    expect(container.textContent).not.toContain("The Ice Age setting leaves it unchanged");
    expect(cells()).toHaveLength(ROWS.length);
  });
});
