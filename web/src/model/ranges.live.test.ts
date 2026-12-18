/**
 * Fossil ranges: the precomputed layer against the live model, and the
 * TypeScript port against `card.ranges`, across every preset and every
 * bundled dataset.
 *
 * Two different questions, kept apart because their failures mean different
 * things:
 *
 * 1. **Logic.** Given the package's own mapped ages, do `windowFor` and
 *    `rateBins` reproduce `card.ranges` exactly? They must: there is no
 *    numerical excuse, so any difference is a rule one side has and the
 *    other lacks.
 * 2. **Interpolation.** How far does the precomputed source's mapping, read
 *    off a preset's grid, stray from the live model's? That is measured --
 *    at the bundled datasets' ages, and at the middle of every grid segment,
 *    which is where an uploaded dataset could land worst -- and asserted
 *    against `PRECOMPUTED_RANGE_ACCURACY`, which is what the UI's "≈" on a
 *    fossil range promises.
 *
 * Opt-in with the rest of the live suite (`npm run test:live`).
 */

import { readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { PrecomputedSource, type PrecomputedData } from "./PrecomputedSource.js";
import { PyodideSource } from "./PyodideSource.js";
import {
  BOUNDARY_RTOL, DAYS_PER_YEAR, PRECOMPUTED_RANGE_ACCURACY, rateBins, windowFor,
} from "./ranges.js";
import { bodyOf, bundledDataset, diskBodyLoader } from "./testData.js";
import {
  ModelError,
  type CalibrationRequest, type IntervalDataset, type MappedSeries,
} from "./types.js";
import { DirectTransport } from "../worker/transport.js";

const WEB = dirname(dirname(dirname(fileURLToPath(import.meta.url))));
const WHEEL = "card_model-0.1.0-py3-none-any.whl";
const data = JSON.parse(
  readFileSync(join(WEB, "public", "precomputed.json"), "utf8"),
) as PrecomputedData;

const DATASETS = ["proboscidea", "testudines", "ammonoidea"] as const;
const HOURS_PER_YEAR = DAYS_PER_YEAR * 24;

let transport: DirectTransport;
let live: PyodideSource;
let precomputed: PrecomputedSource;
const datasets = new Map<string, IntervalDataset>();

beforeAll(async () => {
  transport = new DirectTransport({
    indexURL: join(WEB, "node_modules", "pyodide"),
    wheelName: WHEEL,
    loadWheel: async () => new Uint8Array(await readFile(join(WEB, "public", WHEEL))),
    loadBridge: () => readFile(join(WEB, "src", "worker", "bridge.py"), "utf8"),
  });
  live = new PyodideSource(transport, {
    chronologies: data.chronologies,
    boundaries: data.boundaries,
    calibration: data.calibration,
    iceAgeOffsets: data.ice_age_offsets.options,
    floodDurationYears: data.flood_duration_years,
    geologicUnits: [],
  });
  precomputed = new PrecomputedSource(data, diskBodyLoader);
  for (const name of DATASETS) datasets.set(name, bundledDataset(name));
  await live.boot();
});

afterAll(async () => {
  await live?.dispose();
});

function requestFor(key: string): CalibrationRequest {
  const p = data.presets[key];
  return { chronology: p.chronology, boundary: p.boundary, iceAge: p.ice_age, mode: p.mode };
}

/** Worst cases across the sweep, reported and asserted at the end. */
const worst = {
  floodHours: { value: 0, where: "" },
  probeFloodHours: { value: 0, where: "" },
  probePostFloodPosition: { value: 0, where: "" },
  /** Reported, not asserted: a short range far from the present has no relative bound. */
  postFloodDuration: { value: 0, where: "" },
  postFloodPosition: { value: 0, where: "" },
  layoutsDiffer: [] as string[],
  censusDiffers: [] as string[],
  binCountsOff: { value: 0, where: "" },
  binsOffAnywhere: 0,
  compared: 0,
};

function note(slot: { value: number; where: string }, value: number, where: string) {
  if (value > slot.value) {
    slot.value = value;
    slot.where = where;
  }
}

/** Record how far the precomputed answer is from the live one. */
function compare(exact: MappedSeries, approx: MappedSeries, where: string, floodEndAge: number) {
  worst.compared++;
  exact.intervals.forEach((e, i) => {
    const a = approx.intervals[i];
    expect(a.inRange).toBe(e.inRange);
    for (const end of ["fadTrueAge", "ladTrueAge"] as const) {
      const x = e[end];
      const y = a[end];
      if (x === null || y === null) continue;
      if (x > floodEndAge) {
        note(worst.floodHours, Math.abs(x - y) * HOURS_PER_YEAR, `${where} ${e.label} ${end}`);
      } else if (x > 0) {
        note(worst.postFloodPosition, Math.abs(y / x - 1), `${where} ${e.label} ${end}`);
      }
    }
    if (e.fadTrueAge !== null && e.fadTrueAge <= floodEndAge
        && e.durationTrue && a.durationTrue !== null) {
      note(worst.postFloodDuration, Math.abs(a.durationTrue / e.durationTrue - 1),
        `${where} ${e.label}`);
    }
  });
  if (approx.window.layout !== exact.window.layout) {
    worst.layoutsDiffer.push(`${where}: ${exact.window.layout} vs ${approx.window.layout}`);
  }
  const census = (s: MappedSeries) =>
    [s.window.outOfRange, s.window.preFlood, s.window.inFlood, s.window.postFlood].join("/");
  if (census(approx) !== census(exact)) {
    worst.censusDiffers.push(`${where}: ${census(exact)} vs ${census(approx)}`);
  }
  let off = 0;
  exact.bins.forEach((b, i) => {
    const c = approx.bins[i];
    off += Math.abs(b.originations - c.originations) + Math.abs(b.extinctions - c.extinctions);
  });
  if (off) worst.binsOffAnywhere++;
  note(worst.binCountsOff, off, where);
}

/**
 * One instant at the geometric middle of every grid segment inside the Flood,
 * and of every fourth after it: where interpolation is worst, as a dataset.
 * Zero-length ranges are legal, so `intervals()` maps each as a single age.
 */
function gridProbes(key: string, floodStartAge: number, floodEndAge: number): IntervalDataset {
  const { true_age: ta, secular_age: sa } = bodyOf(key).series;
  const ages: number[] = [];
  for (let j = 0; j + 1 < ta.length; j++) {
    if (!(sa[j] > 0 && sa[j + 1] > sa[j])) continue;
    const inFlood = ta[j] >= floodEndAge && ta[j + 1] <= floodStartAge;
    const after = ta[j + 1] <= floodEndAge && j % 4 === 0;
    if (inFlood || after) ages.push(Math.sqrt(sa[j] * sa[j + 1]));
  }
  return {
    label: `grid probes ${key}`, rank: null, groupRank: null, cladeExtinct: true,
    unit: "yr", source: null,
    intervals: ages.map((s, i) => ({
      label: String(i), group: null, id: null, extant: false, occurrences: null,
      fadEarly: s, fadLate: s, ladEarly: s, ladLate: s,
    })),
  };
}

describe("the TypeScript port reproduces card.ranges exactly", () => {
  it("shares the package's constants", async () => {
    const cal = await live.calibrate(requestFor(Object.keys(data.presets)[0]));
    const raw = JSON.parse(await transport.call("map_intervals", JSON.stringify({
      chronology: cal.chronology, params: cal.params,
      dataset: { intervals: datasets.get("proboscidea")!.intervals.slice(0, 1) },
    })));
    expect(raw.constants.daysPerYear).toBe(DAYS_PER_YEAR);
    expect(raw.constants.boundaryRtol).toBe(BOUNDARY_RTOL);
  });

  for (const name of DATASETS) {
    it(`given the package's ages, windows and bins ${name} identically under all 70 presets`,
      async () => {
        const dataset = datasets.get(name)!;
        for (const key of Object.keys(data.presets)) {
          const request = requestFor(key);
          const liveCal = await live.calibrate(request);
          const exact = await live.intervals(liveCal, dataset);
          // Logic: the port, fed the package's own ages, must match it bit for bit.
          expect(windowFor(exact.intervals, liveCal.chronology)).toEqual(exact.window);
          expect(rateBins(exact.intervals, liveCal.chronology)).toEqual(exact.bins);
          // Interpolation: recorded here, asserted below.
          const approx = await precomputed.intervals(await precomputed.calibrate(request), dataset);
          const floodEndAge = liveCal.chronology.ageOfEarth - liveCal.chronology.floodEndDate;
          compare(exact, approx, `${key} ${name}`, floodEndAge);
        }
      }, 300_000);
  }

  it("agrees under every policy and extent", async () => {
    const request = requestFor("masoretic:kpg:default");
    const liveCal = await live.calibrate(request);
    for (const name of DATASETS) {
      for (const policy of ["midpoint", "maximum", "minimum"] as const) {
        for (const extent of ["data", "full", "flood"] as const) {
          const exact = await live.intervals(liveCal, datasets.get(name)!, { policy, extent });
          expect(exact.policy).toBe(policy);
          expect(windowFor(exact.intervals, liveCal.chronology, extent)).toEqual(exact.window);
          expect(rateBins(exact.intervals, liveCal.chronology)).toEqual(exact.bins);
        }
      }
    }
  }, 300_000);
});

describe("the precomputed mapping is a faithful stand-in", () => {
  it("holds its accuracy between every grid node, not just at the bundled ages", async () => {
    let probes = 0;
    for (const key of Object.keys(data.presets)) {
      const request = requestFor(key);
      const liveCal = await live.calibrate(request);
      const { ageOfEarth, floodStartDate, floodEndDate } = liveCal.chronology;
      const floodStartAge = ageOfEarth - floodStartDate;
      const floodEndAge = ageOfEarth - floodEndDate;
      const dataset = gridProbes(key, floodStartAge, floodEndAge);
      const exact = await live.intervals(liveCal, dataset);
      const approx = await precomputed.intervals(await precomputed.calibrate(request), dataset);
      exact.intervals.forEach((e, i) => {
        const x = e.fadTrueAge;
        const y = approx.intervals[i].fadTrueAge;
        if (x === null || y === null) return;
        const where = `${key} secular ${e.fadSecularAge.toPrecision(7)} true ${x.toFixed(5)}`;
        if (x > floodEndAge && x < floodStartAge) {
          note(worst.probeFloodHours, Math.abs(x - y) * HOURS_PER_YEAR, where);
        } else if (x >= 1 && x <= floodEndAge) {
          note(worst.probePostFloodPosition, Math.abs(y / x - 1), where);
        }
      });
      probes += dataset.intervals.length;
    }
    console.log(`grid probes: ${probes}`, JSON.stringify({
      floodHours: worst.probeFloodHours, postFloodPosition: worst.probePostFloodPosition,
    }, null, 2));
    expect(worst.probeFloodHours.value).toBeLessThanOrEqual(PRECOMPUTED_RANGE_ACCURACY.floodHours);
    expect(worst.probePostFloodPosition.value)
      .toBeLessThanOrEqual(PRECOMPUTED_RANGE_ACCURACY.postFloodPosition);
  }, 300_000);

  it("stays within the accuracy the UI advertises at the bundled ages", () => {
    const summary = {
      presetDatasetPairs: worst.compared,
      floodHours: worst.floodHours,
      postFloodDuration: worst.postFloodDuration,
      postFloodPosition: worst.postFloodPosition,
      layoutsDiffer: worst.layoutsDiffer,
      censusDiffers: worst.censusDiffers,
      binCountsOff: worst.binCountsOff,
      pairsWithAnyBinOff: worst.binsOffAnywhere,
    };
    console.log(JSON.stringify(summary, null, 2));
    expect(worst.compared).toBe(70 * DATASETS.length);
    expect(worst.floodHours.value).toBeLessThanOrEqual(PRECOMPUTED_RANGE_ACCURACY.floodHours);
    expect(worst.postFloodPosition.value)
      .toBeLessThanOrEqual(PRECOMPUTED_RANGE_ACCURACY.postFloodPosition);
    // Positions that close cannot move a range across a window boundary: the
    // layout and the census are the same in both sources everywhere.
    expect(worst.layoutsDiffer).toEqual([]);
    expect(worst.censusDiffers).toEqual([]);
  });
});

describe("the live source", () => {
  it("rejects a malformed interval with the package's own prose", async () => {
    const cal = await live.calibrate(requestFor("masoretic:kpg:default"));
    const bad: IntervalDataset = {
      ...datasets.get("proboscidea")!,
      intervals: [{
        label: "backwards", group: null, id: null, extant: null, occurrences: null,
        fadEarly: 1e6, fadLate: 2e6, ladEarly: 0, ladLate: 0,
      }],
    };
    await expect(live.intervals(cal, bad)).rejects.toThrow(ModelError);
    await expect(live.intervals(cal, bad)).rejects.toThrow(/younger than fad_late/);
  });

  it("answers custom parameters, which the precomputed layer cannot", async () => {
    const request = { ...requestFor("masoretic:kpg:default"), overrides: { lambda_F: 8e9 } };
    expect(precomputed.supports(request)).toBe(false);
    const dataset = datasets.get("ammonoidea")!;
    const result = await live.intervals(await live.calibrate(request), dataset);
    const preset = await live.intervals(
      await live.calibrate(requestFor("masoretic:kpg:default")), dataset);
    expect(result.exact).toBe(true);
    // A different model maps the same rows somewhere else...
    expect(result.intervals.map((m) => m.fadTrueAge))
      .not.toEqual(preset.intervals.map((m) => m.fadTrueAge));
    // ...and still accounts for every one of them.
    const w = result.window;
    expect(w.outOfRange + w.preFlood + w.inFlood + w.postFlood).toBe(dataset.intervals.length);
  });

  it("maps the largest bundled dataset in reasonable time", async () => {
    const cal = await live.calibrate(requestFor("masoretic:kpg:default"));
    const times: Record<string, number[]> = {};
    for (const name of DATASETS) {
      times[name] = [];
      for (let i = 0; i < 3; i++) {
        const t0 = performance.now();
        await live.intervals(cal, datasets.get(name)!);
        times[name].push(performance.now() - t0);
      }
    }
    const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[1];
    console.log("live intervals() ms, median of 3:", JSON.stringify(
      Object.fromEntries(Object.entries(times).map(([k, v]) => [k, Math.round(median(v))]))));
    // A ceiling to catch a pathology, not a benchmark: the measured figure is
    // recorded in fossil_series_plan.md §6.
    expect(median(times.ammonoidea)).toBeLessThan(5000);
  });
});
