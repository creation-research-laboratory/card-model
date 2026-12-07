/**
 * The fossil chart's geometry, on the bundled datasets through real presets.
 *
 * The rules worth pinning are the ones a reader would be misled by if they
 * broke: which panel an instant on the Flood's end is drawn in, that the
 * colour census agrees with the package's, that a collapsed row hides
 * nothing it claims to hold, and that the expansion cap holds.
 */

import { beforeAll, describe, expect, it } from "vitest";

import {
  buildAxis, describeAge, diversityBars, EXPANSION_STEP, initiallyExpanded,
  layoutRows, padDomain, panelTicks, phaseOf, SPLIT_FLOOR, SPLIT_GAP,
  summarizeGroups, UNASSIGNED, type Phase,
} from "./rangeLayout.js";
import { windowFor } from "../model/ranges.js";
import { bundledDataset, makeSource } from "../model/testData.js";
import type { Calibration, MappedSeries } from "../model/types.js";

const source = makeSource();
const WIDTH = 526;
const mapped = new Map<string, { cal: Calibration; series: MappedSeries }>();

async function at(boundary: string, name: string) {
  const key = `${boundary}:${name}`;
  if (!mapped.has(key)) {
    const cal = await source.calibrate({
      chronology: "masoretic", boundary, iceAge: "default", mode: "flood_only",
    });
    mapped.set(key, { cal, series: await source.intervals(cal, bundledDataset(name)) });
  }
  return mapped.get(key)!;
}

beforeAll(async () => {
  for (const b of ["pt", "kpg", "pe", "nq"]) {
    for (const n of ["proboscidea", "testudines", "ammonoidea"]) await at(b, n);
  }
});

describe("padDomain", () => {
  it("widens a data extent a little, within its limits", () => {
    const [lo, hi] = padDomain([100, 200], "linear", [0, 365.25]);
    expect(lo).toBeCloseTo(97);
    expect(hi).toBeCloseTo(203);
    expect(padDomain([1, 365], "linear", [0, 365.25])).toEqual([0, 365.25]);
  });

  it("never moves a structural side", () => {
    // The Flood's end in a split layout is the break, not an edge of the data.
    expect(padDomain([40, 365.25], "log", [0, 365.25], { hi: true })[1]).toBe(365.25);
    expect(padDomain([0, 4399], "log", [0, 4399], { lo: true })[0]).toBe(0);
  });

  it("gives a single instant a span", () => {
    const [lo, hi] = padDomain([120, 120], "linear", [0, 4399]);
    expect(lo).toBeLessThan(120);
    expect(hi).toBeGreaterThan(120);
    const [a, b] = padDomain([0, 0], "log", [0, 4399]);
    expect(a).toBe(0);
    expect(b).toBeGreaterThan(0);
  });
});

describe("panelTicks", () => {
  const px = (u: number) => Math.log1p(u) * 60;

  it("puts decades first on a log axis and keeps labels apart", () => {
    const ticks = panelTicks([0, 4399], "log", px, 500);
    expect(ticks).toContain(0);
    for (const d of [10, 100, 1000]) expect(ticks).toContain(d);
    for (let i = 1; i < ticks.length; i++) {
      expect(px(ticks[i]) - px(ticks[i - 1])).toBeGreaterThanOrEqual(44);
    }
  });

  it("gives a narrow linear panel at least a few ticks", () => {
    const lin = (u: number) => (u - 30) * (200 / 335);
    expect(panelTicks([30, 365], "linear", lin, 200).length).toBeGreaterThanOrEqual(3);
  });
});

describe("buildAxis", () => {
  it("draws one post-Flood panel for Proboscidea at K/Pg", async () => {
    const { cal, series } = await at("kpg", "proboscidea");
    const axis = buildAxis(series.window, cal.chronology, WIDTH);
    expect(axis.panels.map((p) => p.kind)).toEqual(["post_flood"]);
    expect(axis.gap).toBeNull();
    expect(axis.panels[0].scale).toBe(series.window.postFloodScale);
  });

  it("splits Testudines at K/Pg, widths following the census", async () => {
    const { cal, series } = await at("kpg", "testudines");
    const w = series.window;
    const axis = buildAxis(w, cal.chronology, WIDTH);
    const [flood, post] = axis.panels;
    expect([flood.kind, post.kind]).toEqual(["flood", "post_flood"]);
    expect(axis.gap).toEqual([flood.width, flood.width + SPLIT_GAP]);
    expect(flood.width / (WIDTH - SPLIT_GAP)).toBeCloseTo(w.inFlood / (w.inFlood + w.postFlood));
    // The break: the Flood panel ends on the Flood's last day, the other
    // starts at year 0.
    expect(flood.domain[1]).toBe(365.25);
    expect(post.domain[0]).toBe(0);
  });

  it("gives the three ammonoids past the Flood the floor, not half", async () => {
    const { cal, series } = await at("kpg", "ammonoidea");
    const axis = buildAxis(series.window, cal.chronology, WIDTH);
    expect(axis.panels[1].width / (WIDTH - SPLIT_GAP)).toBeCloseTo(SPLIT_FLOOR);
  });

  it("draws Ammonoidea in the Flood alone from P-E down", async () => {
    for (const b of ["pe", "nq"]) {
      const { cal, series } = await at(b, "ammonoidea");
      expect(buildAxis(series.window, cal.chronology, WIDTH).panels.map((p) => p.kind))
        .toEqual(["flood"]);
    }
  });

  it("follows a scale override for one panel only", async () => {
    const { cal, series } = await at("kpg", "ammonoidea");
    const auto = buildAxis(series.window, cal.chronology, WIDTH);
    const forced = buildAxis(series.window, cal.chronology, WIDTH, "linear", null);
    expect(auto.panels[0].scale).toBe("log");
    expect(forced.panels[0].scale).toBe("linear");
    expect(forced.panels[1].scale).toBe(auto.panels[1].scale);
  });

  it("draws the full timeline as one linear axis, Creation at the left", async () => {
    const { cal, series } = await at("kpg", "testudines");
    const axis = buildAxis(windowFor(series.intervals, cal.chronology, "full"), cal.chronology, WIDTH);
    expect(axis.panels).toHaveLength(1);
    expect(axis.place(cal.chronology.ageOfEarth).px).toBe(0);
    expect(axis.place(0).px).toBe(WIDTH);
  });
});

describe("placing an age", () => {
  it("puts an instant on the Flood's end on the side its range occupies", async () => {
    const { cal, series } = await at("kpg", "testudines");
    const axis = buildAxis(series.window, cal.chronology, WIDTH);
    const end = cal.chronology.ageOfEarth - cal.chronology.floodEndDate;
    const [flood, post] = axis.panels;
    // A FAD there begins the post-Flood era; a LAD there ends an in-Flood range.
    expect(axis.place(end)).toEqual({ px: post.x0, clipped: 0 });
    expect(axis.place(end, "flood")).toEqual({ px: flood.x0 + flood.width, clipped: 0 });
  });

  it("holds ages beyond the axis at its edges, and says which", async () => {
    const { cal, series } = await at("kpg", "proboscidea");
    const axis = buildAxis(series.window, cal.chronology, WIDTH);
    expect(axis.place(cal.chronology.ageOfEarth)).toEqual({ px: 0, clipped: -1 });
    expect(axis.place(-1)).toEqual({ px: WIDTH, clipped: 1 });
  });

  it("runs past to present, left to right, across the break", async () => {
    const { cal, series } = await at("kpg", "testudines");
    const axis = buildAxis(series.window, cal.chronology, WIDTH);
    const ages = series.intervals
      .flatMap((m) => [m.fadTrueAge, m.ladTrueAge])
      .filter((a): a is number => a !== null)
      .sort((a, b) => b - a);
    let last = -Infinity;
    for (const a of ages) {
      const { px } = axis.place(a);
      expect(px).toBeGreaterThanOrEqual(last);
      last = px;
    }
  });
});

describe("phase colour", () => {
  it("agrees with the package's census for every dataset and boundary", async () => {
    for (const b of ["pt", "kpg", "pe", "nq"]) {
      for (const n of ["proboscidea", "testudines", "ammonoidea"]) {
        const { cal, series } = await at(b, n);
        const tally: Record<Phase, number> = {
          out_of_range: 0, pre_flood: 0, flood: 0, post_flood: 0,
        };
        for (const m of series.intervals) tally[phaseOf(m, cal.chronology)]++;
        const w = series.window;
        expect(tally).toEqual({
          out_of_range: w.outOfRange, pre_flood: w.preFlood,
          flood: w.inFlood, post_flood: w.postFlood,
        });
      }
    }
  });
});

describe("rows", () => {
  it("holds every range in exactly one group, oldest first, the ungrouped last", async () => {
    const { cal, series } = await at("kpg", "testudines");
    const groups = summarizeGroups(series.intervals, cal.chronology, "no family");
    expect(groups).toHaveLength(47);
    expect(groups[groups.length - 1]).toMatchObject({ key: UNASSIGNED, label: "no family" });
    const all = groups.flatMap((g) => g.members);
    expect(all).toHaveLength(series.intervals.length);
    expect(new Set(all).size).toBe(series.intervals.length);
    const real = groups.filter((g) => g.key !== UNASSIGNED);
    for (let i = 1; i < real.length; i++) {
      expect(real[i - 1].oldestFad!).toBeGreaterThanOrEqual(real[i].oldestFad!);
    }
    for (const g of groups) {
      const fads = g.members.map((i) => series.intervals[i].fadTrueAge ?? -Infinity);
      for (let i = 1; i < fads.length; i++) expect(fads[i - 1]).toBeGreaterThanOrEqual(fads[i]);
      expect(Object.values(g.counts).reduce((a, b) => a + b, 0)).toBe(g.members.length);
    }
  });

  it("caps an expanded group and lists more on request", async () => {
    const { cal, series } = await at("kpg", "ammonoidea");
    const groups = summarizeGroups(series.intervals, cal.chronology, "no order");
    const big = groups.find((g) => g.label === "Ammonitida")!;
    expect(big.members).toHaveLength(1361);

    expect(layoutRows(groups, new Set())).toHaveLength(groups.length);

    const open = new Set([big.key]);
    const first = layoutRows(groups, open);
    expect(first.filter((r) => r.kind === "member")).toHaveLength(EXPANSION_STEP);
    expect(first.find((r) => r.kind === "more")).toMatchObject({ shown: 100, total: 1361 });

    const all = layoutRows(groups, open, new Map([[big.key, 5000]]));
    expect(all.filter((r) => r.kind === "member")).toHaveLength(1361);
    expect(all.some((r) => r.kind === "more")).toBe(false);
  });

  it("opens small datasets and single groups, and leaves large ones collapsed", async () => {
    const { cal, series } = await at("kpg", "proboscidea");
    const groups = summarizeGroups(series.intervals, cal.chronology, "no family");
    expect(initiallyExpanded(groups, series.intervals.length).size).toBe(0);
    expect(initiallyExpanded(groups, 12).size).toBe(groups.length);
    expect(initiallyExpanded(groups.slice(0, 1), 500).size).toBe(1);
  });
});

describe("diversity band", () => {
  it("places every bin inside the axis, and drops the ones outside it", async () => {
    const { cal, series } = await at("kpg", "testudines");
    const split = buildAxis(series.window, cal.chronology, WIDTH);
    const bars = diversityBars(series.bins, cal.chronology, split);
    for (const b of bars) {
      expect(b.x1).toBeGreaterThanOrEqual(0);
      expect(b.x2).toBeLessThanOrEqual(WIDTH);
      expect(b.x2).toBeGreaterThan(b.x1);
      // Each phase on its own side of the break.
      if (b.bin.phase === "flood") expect(b.x2).toBeLessThanOrEqual(split.gap![0]);
      else expect(b.x1).toBeGreaterThanOrEqual(split.gap![1]);
    }
    const flood = buildAxis(windowFor(series.intervals, cal.chronology, "flood"), cal.chronology, WIDTH);
    expect(diversityBars(series.bins, cal.chronology, flood).every((b) => b.bin.phase === "flood"))
      .toBe(true);
  });
});

describe("describeAge", () => {
  it("says a position the way the axis shows it", async () => {
    const { cal } = await at("kpg", "testudines");
    const c = cal.chronology;
    const start = c.ageOfEarth - c.floodStartDate;
    const end = c.ageOfEarth - c.floodEndDate;
    expect(describeAge(start - 40 / 365.25, c)).toBe("day 40 of the Flood");
    expect(describeAge(end, c)).toBe("the end of the Flood");
    expect(describeAge(end - 100, c)).toBe("100 yr after the Flood (4.299 kyr BP)");
    expect(describeAge(0, c)).toBe("the present");
    expect(describeAge(start + 10, c)).toMatch(/before the Flood$/);
  });
});
