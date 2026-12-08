/**
 * The TypeScript half of `card.ranges`: parsing, policies, windows, bins, and
 * the precomputed source's interpolated mapping.
 *
 * Mirrors `tests/test_ranges.py`. The window and bin rules are tested on rows
 * placed by hand exactly on the edges that matter, so a boundary rule is
 * asserted rather than incidentally exercised. Whether this port agrees with
 * the package to the last bit is the live suite's job; this file makes sure
 * the rules hold without Pyodide.
 */

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import {
  BOUNDARY_RTOL, DAYS_PER_YEAR, FLOOD_BINS, SCHEMA,
  csvDocument, daysAfterOnset, mapIntervals, parseCsv, parseDataset,
  parseDatasetFile, rangeFor, rateBins, trueAgeMapper, windowFor, yearsAfterFlood,
} from "./ranges.js";
import { bundledDataset, defaultRequest, makeSource } from "./testData.js";
import {
  DatasetError, UnsupportedRequestError,
  type Chronology, type MappedInterval, type RangeWindow, type TaxonInterval,
} from "./types.js";

const CHRON: Chronology = {
  ageOfEarth: 6056, floodStartDate: 1656, floodEndDate: 1657, iceAgeEndDate: 3500,
};
const START = 4400;   // the Flood's onset, AGE
const END = 4399;     // its end

const day = (d: number) => START - d / DAYS_PER_YEAR;
const year = (y: number) => END - y;

/** A mapped row placed directly in true AGEs; null is out of range. */
function row(fad: number | null, lad: number | null, extant = false): MappedInterval {
  const secular = (age: number | null) => (age === null ? 1e12 : age * 1e3);
  return {
    label: "row", group: null, id: null, extant, occurrences: null,
    fadSecularAge: secular(fad), ladSecularAge: secular(lad),
    inRange: fad !== null, fadTrueAge: fad, ladTrueAge: lad,
    fadBracketTrue: [fad, fad], ladBracketTrue: extant ? null : [lad, lad],
    durationTrue: null, acceleration: null,
    zeroLength: secular(fad) === secular(lad),
  };
}

function interval(
  fe: number, fl: number, le: number, ll: number,
  extra: Partial<TaxonInterval> = {},
): TaxonInterval {
  return {
    label: "taxon", group: null, id: null, extant: null, occurrences: null,
    fadEarly: fe, fadLate: fl, ladEarly: le, ladLate: ll, ...extra,
  };
}

const census = (w: RangeWindow) => [w.outOfRange, w.preFlood, w.inFlood, w.postFlood];

const doc = (rows?: unknown[], top: Record<string, unknown> = {}) => ({
  schema: SCHEMA, label: "Test clade", unit: "Ma",
  intervals: rows ?? [{
    id: "a", label: "A", group: "G", fad_early: 20, fad_late: 16,
    lad_early: 10, lad_late: 4, occurrences: 3, extant: false,
  }],
  ...top,
});

describe("parsing the interchange format", () => {
  it.each([
    ["proboscidea", 217, "species"],
    ["testudines", 1055, "species"],
    ["ammonoidea", 2836, "genus"],
  ])("reads the bundled %s file", (name, count, rank) => {
    const dataset = bundledDataset(name);
    expect(dataset.intervals).toHaveLength(count);
    expect(dataset.rank).toBe(rank);
    expect(dataset.unit).toBe("Ma");
  });

  it("converts to years once, at the loader", () => {
    const p = bundledDataset("proboscidea");
    expect(Math.max(...p.intervals.map((iv) => iv.fadEarly))).toBe(59.24e6);
    for (const [unit, scale] of [["Ma", 1e6], ["ka", 1e3], ["yr", 1]] as const) {
      expect(parseDataset(doc(undefined, { unit })).intervals[0].fadEarly).toBe(20 * scale);
    }
  });

  it("needs only four keys and four bounds from an upload", () => {
    const dataset = parseDataset({
      schema: SCHEMA, label: "Mine", unit: "ka",
      intervals: [{ label: "A", fad_early: 5, fad_late: 4, lad_early: 3, lad_late: 2 }],
    });
    const [iv] = dataset.intervals;
    expect([iv.group, iv.id, iv.extant, iv.occurrences]).toEqual([null, null, null, null]);
    expect(dataset.cladeExtinct).toBe(false);
  });

  it.each([
    [{ lad_lates: 1 }, /intervals\[0\]: unknown key\(s\) lad_lates/],
    [{ fad_early: null }, /intervals\[0\]: fad_early must be a number/],
    [{ fad_early: 1 }, /intervals\[0\]: interval 'A': fadEarly .* is younger than fadLate/],
    [{ lad_early: 30 }, /the first appearance cannot be younger/],
    [{ occurrences: -1 }, /occurrences must be a non-negative integer/],
    [{ extant: "yes" }, /extant must be true, false or null/],
    [{ group: "" }, /group must be a non-empty string or null/],
  ])("names the row with a bad field (%o)", (change, message) => {
    const bad = { ...(doc().intervals[0] as object), ...change };
    expect(() => parseDataset(doc([bad]))).toThrow(message);
  });

  it.each([
    [{ colour: "red" }, /unknown dataset key\(s\): colour/],
    [{ schema: "card.ranges/2" }, /schema must be/],
    [{ unit: "Myr" }, /unit must be one of/],
    [{ intervals: {} }, /intervals must be a list/],
    [{ intervals: [] }, /has no intervals/],
    [{ clade_extinct: "yes" }, /clade_extinct must be true or false/],
  ])("rejects a bad dataset (%o)", (change, message) => {
    expect(() => parseDataset({ ...doc(), ...change })).toThrow(message);
  });

  it("rejects a document that is not an object, and names missing keys", () => {
    expect(() => parseDataset([])).toThrow(DatasetError);
    for (const key of ["schema", "label", "unit", "intervals"]) {
      const incomplete: Record<string, unknown> = doc();
      delete incomplete[key];
      expect(() => parseDataset(incomplete)).toThrow(`missing ${key}`);
    }
  });

  it("insists on unique ids but not unique labels", () => {
    const first = doc().intervals[0] as object;
    expect(parseDataset(doc([first, { ...first, id: "b" }])).intervals).toHaveLength(2);
    expect(() => parseDataset(doc([first, first]))).toThrow(/id 'a' is used twice/);
  });

  it("lets clade_extinct override every row", () => {
    const living = { ...(doc().intervals[0] as object), extant: true };
    expect(parseDataset(doc([living], { clade_extinct: true })).intervals[0].extant).toBe(false);
    expect(parseDataset(doc([living])).intervals[0].extant).toBe(true);
    expect(bundledDataset("ammonoidea").intervals.some((iv) => iv.extant)).toBe(false);
  });

  it("accepts the fetch tool's reports without reading them", () => {
    const extra = { $comment: ["x"], source: { name: "somewhere" },
      filtering: {}, summary: {}, review: {} };
    expect(parseDataset({ ...doc(), ...extra }).source).toEqual({ name: "somewhere" });
  });
});

/** The CSV reader's contract, shared with `card.ranges`; see the file's comment. */
interface CsvCase {
  name: string;
  label: string | null;
  csv: string | string[];
  document?: Record<string, unknown>;
  error?: string;
}
const CSV_CASES = (JSON.parse(readFileSync(
  new URL("../../../tests/data/ranges_csv_cases.json", import.meta.url), "utf8",
)) as { cases: CsvCase[] }).cases;
const csvText = ({ csv }: CsvCase) => (typeof csv === "string" ? csv : `${csv.join("\n")}\n`);

describe("reading a CSV", () => {
  it.each(CSV_CASES.map((c) => [c.name, c] as const))("%s", (_, c) => {
    const text = csvText(c);
    if (c.error !== undefined) {
      expect(() => parseCsv(text, c.label)).toThrow(DatasetError);
      expect(() => parseCsv(text, c.label)).toThrow(
        new RegExp(`^${c.error.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`));
    } else {
      expect(csvDocument(text, c.label)).toEqual(c.document);
      expect(parseCsv(text, c.label)).toEqual(parseDataset(c.document));
    }
  });

  it("is the same dataset as the JSON it stands for", () => {
    const csv = [
      "# label: Hand-written",
      "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma",
      "Too old,700,690,680,670",
      "In the Flood,300,300,300,300",
      "After it,50,49,10,9",
    ].join("\n");
    const json = parseDataset({
      schema: SCHEMA, label: "Hand-written", unit: "Ma",
      intervals: [
        ["Too old", 700, 690, 680, 670], ["In the Flood", 300, 300, 300, 300],
        ["After it", 50, 49, 10, 9],
      ].map(([label, fad_early, fad_late, lad_early, lad_late]) =>
        ({ label, fad_early, fad_late, lad_early, lad_late })),
    });
    expect(parseCsv(csv)).toEqual(json);
  });

  it("names the line, not the index, for a row parseDataset rejects", () => {
    const csv = [
      "# a comment, so line and index differ",
      "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma",
      "Fine,5,4,3,2",
      "",
      "Backwards,4,5,3,2",
    ].join("\n");
    expect(() => parseCsv(csv, "x")).toThrow(/^line 5: interval 'Backwards': fadEarly .* is younger/);
  });
});

describe("reading a file of either kind", () => {
  const csv = "label,fad_early_ka,fad_late_ka,lad_early_ka,lad_late_ka\nA,5,4,3,2\n";
  const json = JSON.stringify({
    schema: SCHEMA, label: "From JSON", unit: "ka",
    intervals: [{ label: "A", fad_early: 5, fad_late: 4, lad_early: 3, lad_late: 2 }],
  });

  it("goes by the extension, and labels a CSV by its file name", () => {
    const fromCsv = parseDatasetFile("My Turtles.CSV", csv);
    expect(fromCsv.label).toBe("My Turtles");
    expect(fromCsv.intervals[0].fadEarly).toBe(5000);
    expect(parseDatasetFile("data/x.json", json).label).toBe("From JSON");
  });

  it("sniffs a file whose name does not say", () => {
    expect(parseDatasetFile("export.txt", csv).label).toBe("export");
    expect(parseDatasetFile("download", `﻿  ${json}`).label).toBe("From JSON");
  });

  it("says when JSON does not parse", () => {
    expect(() => parseDatasetFile("broken.json", "{\"schema\": ")).toThrow(
      /^not valid JSON \(.+\)\.$/);
  });

  it("takes the bundled files by the same path", () => {
    const text = readFileSync(new URL("../../data/proboscidea-pbdb.json", import.meta.url), "utf8");
    expect(parseDatasetFile("proboscidea-pbdb.json", text)).toEqual(bundledDataset("proboscidea"));
  });
});

describe("range policies", () => {
  it("reads the brackets three ways", () => {
    const iv = interval(20, 16, 10, 4);
    expect(rangeFor(iv, "maximum")).toEqual([20, 4]);
    expect(rangeFor(iv, "minimum")).toEqual([16, 10]);
    expect(rangeFor(iv, "midpoint")).toEqual([18, 7]);
    expect(rangeFor(iv)).toEqual([18, 7]);
  });

  it("turns an inverted minimum range into a point mid-overlap", () => {
    const [fad, lad] = rangeFor(interval(23.03, 5.333, 11.63, 2.58), "minimum");
    expect(fad).toBe(lad);
    expect(fad).toBeCloseTo((5.333 + 11.63) / 2, 12);
  });

  it.each(["maximum", "minimum", "midpoint"] as const)(
    "brings a living taxon to the present under %s", (policy) => {
      expect(rangeFor(interval(5, 4, 0.0117, 0, { extant: true }), policy)[1]).toBe(0);
    });

  it("rejects an unknown policy", () => {
    expect(() => rangeFor(interval(2, 1, 1, 0), "median" as never)).toThrow(/policy must be/);
  });
});

describe("the true-age map", () => {
  it("snaps to an anchor within BOUNDARY_RTOL and no further", () => {
    const map = trueAgeMapper({
      inverse: (s) => s / 1e4, maxSecularAge: 1e9, anchors: [[66e6, END]],
    });
    expect(map(66e6 * (1 + BOUNDARY_RTOL / 2))).toBe(END);
    expect(map(66e6 * (1 + 1e-9))).not.toBe(END);
  });

  it("is null past the calibration, and zero at the present", () => {
    const map = trueAgeMapper({ inverse: (s) => s, maxSecularAge: 100, anchors: [] });
    expect(map(101)).toBeNull();
    expect(map(0)).toBe(0);
  });

  it("inverts each distinct secular age once", () => {
    let calls = 0;
    const map = trueAgeMapper({
      inverse: (s) => { calls++; return s; }, maxSecularAge: 100, anchors: [],
    });
    mapIntervals([interval(50, 40, 30, 20), interval(50, 40, 30, 20)], "maximum", map);
    expect(calls).toBe(4);
  });

  it("keeps the LAD of a range that starts past the calibration", () => {
    const map = trueAgeMapper({ inverse: (s) => s, maxSecularAge: 100, anchors: [] });
    const [m] = mapIntervals([interval(200, 150, 50, 40)], "midpoint", map);
    expect(m.inRange).toBe(false);
    expect(m.fadTrueAge).toBeNull();
    expect(m.ladTrueAge).toBe(45);
    expect(m.durationTrue).toBeNull();
  });

  it("gives a living taxon no LAD whisker and a zero-length range no acceleration", () => {
    const map = trueAgeMapper({ inverse: (s) => s, maxSecularAge: 100, anchors: [] });
    const [living, point] = mapIntervals([
      interval(50, 40, 1, 0, { extant: true }), interval(30, 20, 30, 20),
    ], "midpoint", map);
    expect(living.ladTrueAge).toBe(0);
    expect(living.ladBracketTrue).toBeNull();
    expect(point.zeroLength).toBe(true);
    expect(point.durationTrue).toBe(0);
    expect(point.acceleration).toBeNull();
  });
});

describe("windows", () => {
  it("lays out data after the Flood", () => {
    const w = windowFor([row(year(20), year(300)), row(year(100), 0)], CHRON);
    expect(w.layout).toBe("post_flood");
    expect(w.floodDays).toBeNull();
    expect(w.postFloodYears).toEqual([20, END]);
    expect(census(w)).toEqual([0, 0, 0, 2]);
  });

  it("lays out data inside the Flood", () => {
    const w = windowFor([row(day(10), day(50)), row(day(20), day(30))], CHRON);
    expect(w.layout).toBe("flood");
    expect(w.floodDays![0]).toBeCloseTo(10, 9);
    expect(w.floodDays![1]).toBeCloseTo(50, 9);
  });

  it("splits data on both sides, each panel running to the break", () => {
    const w = windowFor([row(day(30), day(60)), row(year(5), year(900))], CHRON);
    expect(w.layout).toBe("split");
    expect(w.floodDays![1]).toBe(365.25);
    expect(w.postFloodYears).toEqual([0, 900]);
  });

  it("keeps a LAD on the Flood's end inside it, and starts a FAD there after it", () => {
    expect(windowFor([row(day(100), END), row(day(20), day(40))], CHRON).layout).toBe("flood");
    const after = windowFor([row(END, year(50))], CHRON);
    expect(after.layout).toBe("post_flood");
    expect(census(after)).toEqual([0, 0, 0, 1]);
    expect(census(windowFor([row(END, END)], CHRON))).toEqual([0, 0, 0, 1]);
  });

  it("counts a FAD on the onset inside the Flood, and clips one before it", () => {
    expect(census(windowFor([row(START, day(5))], CHRON))).toEqual([0, 0, 1, 0]);
    const w = windowFor([row(4500, day(100)), row(day(50), day(60))], CHRON);
    expect(w.floodDays![0]).toBe(0);
    expect(census(w)).toEqual([0, 1, 1, 0]);
    expect(w.clippedOld).toBe(1);
  });

  it("reports out-of-range rows rather than dropping them", () => {
    const w = windowFor([row(null, day(100)), row(null, null), row(day(50), day(60))], CHRON);
    expect(census(w)).toEqual([2, 0, 1, 0]);
    expect(w.clippedOld).toBe(2);
    expect(w.visible).toBe(2);
  });

  it("refuses a data extent with nothing in it", () => {
    const rows = [row(null, null), row(5000, 4800)];
    expect(() => windowFor(rows, CHRON)).toThrow(/no interval reaches the Flood/);
    expect(census(windowFor(rows, CHRON, "full"))).toEqual([1, 1, 0, 0]);
  });

  it("shows the whole year for the flood extent and clips what follows", () => {
    const w = windowFor([row(day(30), day(40)), row(day(300), year(5)),
      row(year(10), year(20))], CHRON, "flood");
    expect(w.floodDays).toEqual([0, 365.25]);
    expect(w.trueAgeSpan).toEqual([START, END]);
    expect(w.clippedYoung).toBe(2);
    expect(w.visible).toBe(2);
  });

  it("shows Creation to the present for the full extent", () => {
    const w = windowFor([row(day(30), year(5))], CHRON, "full");
    expect(w.layout).toBe("full");
    expect(w.trueAgeSpan).toEqual([6056, 0]);
    expect([w.floodScale, w.postFloodScale]).toEqual(["linear", "linear"]);
  });

  it.each(["data", "full", "flood"] as const)(
    "accounts for every row in the census under the %s extent", (extent) => {
      const rows = [row(null, null), row(null, day(3)), row(4450, day(9)),
        row(day(30), day(40)), row(day(300), year(5)), row(END, END),
        row(year(10), 0, true)];
      expect(census(windowFor(rows, CHRON, extent)).reduce((a, b) => a + b)).toBe(rows.length);
    });

  it("suggests log when most FADs crowd the end nearest the Flood", () => {
    const crowded = [1, 2, 3, 4, 5, 6, 1000, 2000, 3000, 4000].map((y) => row(year(y), 0));
    expect(windowFor(crowded, CHRON).postFloodScale).toBe("log");
    const spread = [1, 800, 1600, 2400, 3200, 4000].map((y) => row(year(y), 0));
    expect(windowFor(spread, CHRON).postFloodScale).toBe("linear");
  });
});

describe("rate bins", () => {
  const at = (bins: ReturnType<typeof rateBins>, phase: string, lo: number) =>
    bins.find((b) => b.phase === phase && b.lo === lo)!;

  it("runs through the Flood in days, then after it in years to the present", () => {
    const bins = rateBins([row(day(5), day(6))], CHRON);
    expect(bins.filter((b) => b.phase === "flood").map((b) => b.lo)).toEqual(FLOOD_BINS.slice(0, -1));
    expect(bins.at(-1)).toMatchObject({ phase: "post_flood", lo: 2000, hi: END });
  });

  it("counts per day inside the Flood, never per year", () => {
    const b = at(rateBins([31, 40, 55].map((d) => row(day(d), day(d + 0.5))), CHRON), "flood", 30);
    expect(b.originations).toBe(3);
    expect(b.originationRate).toBeCloseTo(3 / 30, 12);
  });

  it("puts a FAD on an edge in the later bin and a LAD in the earlier", () => {
    const starts = rateBins([row(year(10), year(50))], CHRON);
    expect(at(starts, "post_flood", 10).originations).toBe(1);
    const ends = rateBins([row(year(5), year(10))], CHRON);
    expect(at(ends, "post_flood", 1).extinctions).toBe(1);
    expect(at(ends, "post_flood", 10).standingDiversity).toBe(0);
  });

  it("counts a zero-length range once each way, in the bin holding it", () => {
    const b = at(rateBins([row(year(10), year(10))], CHRON), "post_flood", 10);
    expect([b.originations, b.extinctions, b.standingDiversity]).toEqual([1, 1, 1]);
  });

  it("treats the Flood's end as an edge like any other", () => {
    const bins = rateBins([row(END, year(3)), row(day(100), END)], CHRON);
    expect(at(bins, "post_flood", 0).originations).toBe(1);
    expect(at(bins, "flood", 240).extinctions).toBe(1);
  });

  it("never counts a living taxon's LAD, but does count an extinct one at 0 BP", () => {
    expect(rateBins([row(year(3000), 0, true)], CHRON).at(-1)!.extinctions).toBe(0);
    expect(rateBins([row(year(3000), 0, false)], CHRON).at(-1)!.extinctions).toBe(1);
  });

  it("counts an out-of-range row as standing, never as originating", () => {
    const bins = rateBins([row(null, day(20))], CHRON);
    expect(bins.reduce((n, b) => n + b.originations, 0)).toBe(0);
    expect(bins.filter((b) => b.phase === "flood").map((b) => b.standingDiversity))
      .toEqual([1, 1, 1, 1, 1, 0, 0, 0, 0]);
  });

  it("flags turnover as unresolved when ranges are shorter than the bin", () => {
    const short = at(rateBins([31, 35, 40].map((d) => row(day(d), day(d + 2))), CHRON), "flood", 30);
    expect(short.medianDuration).toBeCloseTo(2, 9);
    expect(short.turnoverResolved).toBe(false);
    const long = at(rateBins([31, 35, 40].map((d) => row(day(d), day(d + 100))), CHRON), "flood", 30);
    expect(long.turnoverResolved).toBe(true);
  });

  it("converts between ages and Flood time", () => {
    expect(daysAfterOnset(day(40), CHRON)).toBeCloseTo(40, 9);
    expect(yearsAfterFlood(year(12), CHRON)).toBe(12);
  });
});

describe("the precomputed source maps by interpolation", () => {
  const source = makeSource();
  const request = (boundary: string) => ({ ...defaultRequest, boundary });

  // The layouts phase D has to draw (fossil_series_plan.md §6), and the ones
  // card.ranges pins in tests/test_characterization.py.
  it.each([
    ["proboscidea", "pt", "post_flood"], ["proboscidea", "kpg", "post_flood"],
    ["testudines", "pt", "post_flood"], ["testudines", "kpg", "split"],
    ["testudines", "nq", "split"],
    ["ammonoidea", "pt", "split"], ["ammonoidea", "kpg", "split"],
    ["ammonoidea", "pe", "flood"], ["ammonoidea", "nq", "flood"],
  ])("lays %s out at %s as %s", async (name, boundary, layout) => {
    const cal = await source.calibrate(request(boundary));
    const result = await source.intervals(cal, bundledDataset(name));
    expect(result.window.layout).toBe(layout);
    expect(result.exact).toBe(false);
  });

  it("keeps the rows in order, with their names", async () => {
    const dataset = bundledDataset("testudines");
    const result = await source.intervals(await source.calibrate(defaultRequest), dataset);
    expect(result.intervals.map((m) => m.id)).toEqual(dataset.intervals.map((iv) => iv.id));
    expect(result.policy).toBe("midpoint");
  });

  it("maps a calibration anchor exactly, as the package does", async () => {
    const cal = await source.calibrate(defaultRequest);
    const dataset = parseDataset({
      schema: SCHEMA, label: "on the boundary", unit: "Ma",
      intervals: [{ label: "K/Pg", fad_early: 66, fad_late: 66, lad_early: 66, lad_late: 66 }],
    });
    const [m] = (await source.intervals(cal, dataset)).intervals;
    expect(m.fadTrueAge).toBe(END);
  });

  it("answers an upload through the same path as a bundled file", async () => {
    const cal = await source.calibrate(defaultRequest);
    const upload = parseDataset({
      schema: SCHEMA, label: "Three rows", unit: "Ma",
      intervals: [
        { label: "A", fad_early: 300, fad_late: 290, lad_early: 260, lad_late: 252 },
        { label: "B", fad_early: 72.1, fad_late: 66, lad_early: 61.6, lad_late: 59.2 },
        { label: "C", fad_early: 5.333, fad_late: 3.6, lad_early: 0.0117, lad_late: 0, extant: true },
      ],
    });
    const result = await source.intervals(cal, upload, { policy: "maximum", extent: "full" });
    expect(result.window.layout).toBe("full");
    expect(result.policy).toBe("maximum");
    // Under `maximum`, B starts at 72.1 Ma: Maastrichtian, inside the Flood.
    expect(census(result.window)).toEqual([0, 0, 2, 1]);
  });

  it("refuses a calibration it did not produce", async () => {
    const cal = await source.calibrate(defaultRequest);
    await expect(source.intervals({ ...cal, presetKey: "nowhere" }, bundledDataset("proboscidea")))
      .rejects.toThrow(UnsupportedRequestError);
  });
});
