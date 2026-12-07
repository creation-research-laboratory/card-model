/**
 * Fossil ranges in young-earth time: the TypeScript half.
 *
 * `card.ranges` is the implementation. This file is a port of the parts the
 * precomputed layer needs to answer without Pyodide -- parsing the
 * interchange format, the range policies, the window and the rate bins --
 * and nothing it does is meant to differ from the package. The live suite
 * feeds the package's own mapped ages through `windowFor` and `rateBins` and
 * requires identical output, for every preset and every bundled dataset, so
 * a change to either side that the other lacks fails there.
 *
 * What the precomputed layer cannot match is the mapping itself, which it
 * interpolates on a preset's grid. That error is measured by the same suite
 * and stated in `PRECOMPUTED_RANGE_ACCURACY`.
 *
 * Conventions are the package's. Every `*Age` is an AGE; the Flood's
 * position comes from the chronology, not the model; a day is a Julian day;
 * an instant on a boundary belongs to the side the range occupies; and a
 * secular age within `BOUNDARY_RTOL` of the Flood's onset or end maps to it
 * exactly. `card/ranges.py` explains each.
 */

import {
  type AxisScale,
  type Chronology,
  DatasetError,
  type IntervalDataset,
  type MappedInterval,
  type RangePolicy,
  type RangeWindow,
  type RateBin,
  type RatePhase,
  type TaxonInterval,
  type WindowExtent,
  type WindowLayout,
} from "./types.js";

/** The interchange format: what `fetch_pbdb.py` writes and uploads must be. */
export const SCHEMA = "card.ranges/1";

/** Units a dataset may declare, in years. */
export const UNITS = { Ma: 1e6, ka: 1e3, yr: 1 } as const;

/** The first is the default. */
export const POLICIES: readonly RangePolicy[] = ["midpoint", "maximum", "minimum"];
export const EXTENTS: readonly WindowExtent[] = ["data", "full", "flood"];

/**
 * Julian year. The one constant both halves must share: `card.ranges` bins in
 * it, `charts/breakpoints.ts` re-exports it for the Flood-account markers,
 * and the live suite checks it against the package.
 */
export const DAYS_PER_YEAR = 365.25;

/** Bin edges inside the Flood, days after onset. As `card.ranges.FLOOD_BINS`. */
export const FLOOD_BINS: readonly number[] = [
  0, 1, 3, 7, 14, 30, 60, 120, 240, 365.25,
];

/** Bins after the Flood, years after its end; `null` runs to the present. */
export const POST_FLOOD_BINS: ReadonlyArray<readonly [number, number | null]> = [
  [0, 1], [1, 10], [10, 100], [100, 500], [500, 1000], [1000, 2000], [2000, null],
];

/** As `card.ranges.BOUNDARY_RTOL`: absorbs solver noise at the anchors, nothing more. */
export const BOUNDARY_RTOL = 1e-12;

const LOG_SHARE = 0.5;
const LOG_FRACTION = 0.1;

/**
 * How far the precomputed source's mapping may stray from the live model.
 *
 * Two numbers because one would mislead: after the Flood a position is good
 * to a small fraction of its age, but inside the Flood year an ammonoid genus
 * with any length to it lasts a median 54 hours (K/Pg, midpoint policy), and
 * only an absolute bound in hours says anything useful about that.
 *
 * Both are asserted by the live suite, at the middle of every grid segment
 * inside the Flood of all 70 presets and at the bundled datasets' own ages,
 * so they hold wherever an uploaded dataset's ages fall, not just where the
 * bundled ones happen to sit. Measured worst cases: 17.4 hours, nine days
 * before the end of an N/Q Flood, in a grid segment twelve days wide where
 * the curve bends hardest; and 0.047% after the Flood. The claim leaves
 * headroom so that regenerating the grid does not turn a promise into a
 * near miss.
 *
 * Rate bins inherit the first number: a range within it of a Flood bin's edge
 * can land in the neighbouring bin. Over the 210 preset × dataset pairs that
 * moved one to five ranges between adjacent bins in seven pairs, and never
 * changed a layout or a census.
 */
export const PRECOMPUTED_RANGE_ACCURACY = {
  /** Worst error in an in-Flood true age, in hours. */
  floodHours: 24,
  /** Worst relative error in a post-Flood true age. */
  postFloodPosition: 1e-3,
} as const;

// --------------------------------------------------------------------- parse

const BOUNDS = ["fadEarly", "fadLate", "ladEarly", "ladLate"] as const;
const FILE_BOUNDS = ["fad_early", "fad_late", "lad_early", "lad_late"] as const;
const ROW_KEYS = new Set([
  "id", "label", "group", "occurrences", "extant", ...FILE_BOUNDS,
]);
const REQUIRED_ROW_KEYS = ["label", ...FILE_BOUNDS];
const DATASET_KEYS = new Set([
  "$comment", "schema", "label", "rank", "group_rank", "clade_extinct",
  "unit", "source", "filtering", "summary", "review", "intervals",
]);
const REQUIRED_DATASET_KEYS = ["schema", "label", "unit", "intervals"];

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function kind(value: unknown): string {
  return value === null ? "null" : Array.isArray(value) ? "list" : typeof value;
}

function finite(value: unknown, what: string): number {
  if (typeof value !== "number") {
    throw new DatasetError(`${what} must be a number, got ${JSON.stringify(value)}`);
  }
  if (!Number.isFinite(value)) {
    throw new DatasetError(`${what} must be finite, got ${value}`);
  }
  return value;
}

function optionalText(value: unknown, what: string): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== "string" || value === "") {
    throw new DatasetError(
      `${what} must be a non-empty string or null, got ${JSON.stringify(value)}`);
  }
  return value;
}

/**
 * Check one interval the way `card.ranges.Interval` does.
 *
 * Exported so an upload path that builds intervals some other way (a CSV)
 * gets the same rules.
 */
export function checkInterval(interval: TaxonInterval): TaxonInterval {
  const { label } = interval;
  if (typeof label !== "string" || label === "") {
    throw new DatasetError(`label must be a non-empty string, got ${JSON.stringify(label)}`);
  }
  const name = `interval '${label}'`;
  for (const key of BOUNDS) {
    const value = finite(interval[key], `${name}: ${key}`);
    if (value < 0) {
      throw new DatasetError(
        `${name}: ${key} must be >= 0 -- it is an AGE, in secular years ` +
        `before present -- got ${value}`);
    }
  }
  const { fadEarly: fe, fadLate: fl, ladEarly: le, ladLate: ll } = interval;
  if (fe < fl) {
    throw new DatasetError(`${name}: fadEarly (${fe}) is younger than fadLate ` +
      `(${fl}).  The early bound is the older one.`);
  }
  if (le < ll) {
    throw new DatasetError(`${name}: ladEarly (${le}) is younger than ladLate ` +
      `(${ll}).  The early bound is the older one.`);
  }
  if (fe < le || fl < ll) {
    throw new DatasetError(`${name}: the first appearance cannot be younger ` +
      "than the last.");
  }
  optionalText(interval.group, `${name}: group`);
  optionalText(interval.id, `${name}: id`);
  const occ = interval.occurrences;
  if (occ !== null && !(Number.isInteger(occ) && occ >= 0)) {
    throw new DatasetError(`${name}: occurrences must be a non-negative integer ` +
      `or null, got ${JSON.stringify(occ)}`);
  }
  if (interval.extant !== null && typeof interval.extant !== "boolean") {
    throw new DatasetError(`${name}: extant must be true, false or null, got ` +
      `${JSON.stringify(interval.extant)}`);
  }
  return interval;
}

/**
 * Validate a `card.ranges/1` document and convert it to years.
 *
 * The same rules as `card.ranges.parse_dataset`: unknown keys are rejected at
 * both levels, the four bounds are required and must nest, `clade_extinct`
 * overrides every row, and ids are unique. Runs in the browser with no
 * network and no Pyodide, because an upload must not cost a 5.8 MB boot.
 */
export function parseDataset(doc: unknown): IntervalDataset {
  if (!isObject(doc)) {
    throw new DatasetError(`a dataset must be a JSON object, got ${kind(doc)}`);
  }
  const unknown = Object.keys(doc).filter((k) => !DATASET_KEYS.has(k)).sort();
  if (unknown.length) {
    throw new DatasetError(`unknown dataset key(s): ${unknown.join(", ")}.  ` +
      `Allowed: ${[...DATASET_KEYS].sort().join(", ")}.`);
  }
  const missing = REQUIRED_DATASET_KEYS.filter((k) => !(k in doc));
  if (missing.length) {
    throw new DatasetError(`dataset is missing ${missing.join(", ")}.`);
  }
  if (doc.schema !== SCHEMA) {
    throw new DatasetError(`schema must be '${SCHEMA}', got ${JSON.stringify(doc.schema)}.`);
  }
  const unit = doc.unit;
  if (typeof unit !== "string" || !(unit in UNITS)) {
    throw new DatasetError(`unit must be one of 'Ma', 'ka', 'yr'; got ${JSON.stringify(unit)}`);
  }
  const scale = UNITS[unit as keyof typeof UNITS];
  const label = optionalText(doc.label, "label");
  if (label === null) throw new DatasetError("label must be a non-empty string, got null");
  const cladeExtinct = doc.clade_extinct ?? false;
  if (typeof cladeExtinct !== "boolean") {
    throw new DatasetError(`clade_extinct must be true or false, got ${JSON.stringify(cladeExtinct)}`);
  }
  const source = doc.source ?? null;
  if (source !== null && !isObject(source)) {
    throw new DatasetError(`source must be an object or null, got ${kind(source)}`);
  }
  if (!Array.isArray(doc.intervals)) {
    throw new DatasetError(`intervals must be a list, got ${kind(doc.intervals)}`);
  }

  const intervals: TaxonInterval[] = doc.intervals.map((row: unknown, i: number) => {
    const where = `intervals[${i}]`;
    if (!isObject(row)) throw new DatasetError(`${where} must be an object, got ${kind(row)}`);
    const bad = Object.keys(row).filter((k) => !ROW_KEYS.has(k)).sort();
    if (bad.length) {
      throw new DatasetError(`${where}: unknown key(s) ${bad.join(", ")}.  ` +
        `Allowed: ${[...ROW_KEYS].sort().join(", ")}.`);
    }
    const absent = REQUIRED_ROW_KEYS.filter((k) => !(k in row));
    if (absent.length) throw new DatasetError(`${where} is missing ${absent.join(", ")}.`);
    try {
      const [fe, fl, le, ll] = FILE_BOUNDS.map((k) => finite(row[k], k) * scale);
      const extant = row.extant ?? null;
      return checkInterval({
        label: row.label as string,
        group: (row.group ?? null) as string | null,
        id: (row.id ?? null) as string | null,
        extant: (cladeExtinct && extant === true ? false : extant) as boolean | null,
        occurrences: (row.occurrences ?? null) as number | null,
        fadEarly: fe, fadLate: fl, ladEarly: le, ladLate: ll,
      });
    } catch (err) {
      if (err instanceof DatasetError) throw new DatasetError(`${where}: ${err.message}`);
      throw err;
    }
  });
  if (!intervals.length) throw new DatasetError(`dataset '${label}' has no intervals.`);

  const seen = new Map<string, string>();
  for (const iv of intervals) {
    if (iv.id === null) continue;
    const first = seen.get(iv.id);
    if (first !== undefined) {
      throw new DatasetError(`id '${iv.id}' is used twice ('${first}' and ` +
        `'${iv.label}'); ids must be unique.`);
    }
    seen.set(iv.id, iv.label);
  }

  return {
    label,
    rank: optionalText(doc.rank, "rank"),
    groupRank: optionalText(doc.group_rank, "group_rank"),
    cladeExtinct,
    unit: unit as IntervalDataset["unit"],
    source: source as IntervalDataset["source"],
    intervals,
  };
}

// ------------------------------------------------------------------- mapping

/**
 * The (FAD, LAD) an interval stands for under a policy, secular years.
 *
 * `maximum` is the longest defensible range, `minimum` the shortest (a point
 * mid-overlap when the brackets overlap), `midpoint` the bracket midpoints.
 * A living taxon's LAD is the present under every policy.
 */
export function rangeFor(
  interval: TaxonInterval, policy: RangePolicy = "midpoint",
): [number, number] {
  let fad: number;
  let lad: number;
  if (policy === "maximum") {
    [fad, lad] = [interval.fadEarly, interval.ladLate];
  } else if (policy === "minimum") {
    [fad, lad] = [interval.fadLate, interval.ladEarly];
    if (fad < lad) fad = lad = (interval.fadLate + interval.ladEarly) / 2;
  } else if (policy === "midpoint") {
    fad = (interval.fadEarly + interval.fadLate) / 2;
    lad = (interval.ladEarly + interval.ladLate) / 2;
  } else {
    throw new DatasetError(`policy must be one of 'midpoint', 'maximum', ` +
      `'minimum'; got ${JSON.stringify(policy)}`);
  }
  if (interval.extant === true) lad = 0;
  return [fad, lad];
}

/** Python's `math.isclose` with no absolute tolerance. */
function isClose(a: number, b: number, rel: number): boolean {
  return Math.abs(a - b) <= rel * Math.max(Math.abs(a), Math.abs(b));
}

/**
 * Secular AGE -> true AGE, cached, with the boundary snap.
 *
 * `inverse` is whatever the source has: the precomputed layer passes a table
 * lookup. `anchors` are (secular, true) pairs for the Flood's onset and end.
 */
export function trueAgeMapper({ inverse, maxSecularAge, anchors }: {
  inverse: (secularAge: number) => number;
  maxSecularAge: number;
  anchors: ReadonlyArray<readonly [number, number]>;
}): (secularAge: number) => number | null {
  const cache = new Map<number, number>([[0, 0]]);
  return (secularAge) => {
    if (secularAge > maxSecularAge) return null;
    let trueAge = cache.get(secularAge);
    if (trueAge === undefined) {
      const anchor = anchors.find(([s]) => isClose(secularAge, s, BOUNDARY_RTOL));
      trueAge = anchor ? anchor[1] : inverse(secularAge);
      cache.set(secularAge, trueAge);
    }
    return trueAge;
  };
}

/** As `card.ranges.map_intervals`, given a way to invert the model. */
export function mapIntervals(
  intervals: readonly TaxonInterval[],
  policy: RangePolicy,
  trueAge: (secularAge: number) => number | null,
): MappedInterval[] {
  return intervals.map((iv) => {
    const [fadSecular, ladSecular] = rangeFor(iv, policy);
    const fadTrue = trueAge(fadSecular);
    const ladTrue = trueAge(ladSecular);
    let duration: number | null = null;
    let acceleration: number | null = null;
    if (fadTrue !== null && ladTrue !== null) {
      duration = Math.max(0, fadTrue - ladTrue);
      if (duration > 0) acceleration = (fadSecular - ladSecular) / duration;
    }
    return {
      label: iv.label,
      group: iv.group,
      id: iv.id,
      extant: iv.extant,
      occurrences: iv.occurrences,
      fadSecularAge: fadSecular,
      ladSecularAge: ladSecular,
      inRange: fadTrue !== null,
      fadTrueAge: fadTrue,
      ladTrueAge: ladTrue,
      fadBracketTrue: [trueAge(iv.fadEarly), trueAge(iv.fadLate)],
      ladBracketTrue: iv.extant === true ? null
        : [trueAge(iv.ladEarly), trueAge(iv.ladLate)],
      durationTrue: duration,
      acceleration,
      zeroLength: fadSecular === ladSecular,
    };
  });
}

/** Days since the Flood's onset at a true AGE; negative before it. */
export function daysAfterOnset(trueAge: number, chronology: Chronology): number {
  return (chronology.ageOfEarth - chronology.floodStartDate - trueAge) * DAYS_PER_YEAR;
}

/** Years since the Flood's end at a true AGE; negative before it. */
export function yearsAfterFlood(trueAge: number, chronology: Chronology): number {
  return chronology.ageOfEarth - chronology.floodEndDate - trueAge;
}

// -------------------------------------------------------------------- window

/** A mapped interval as DATEs. `-Infinity` is older than the calibration. */
interface Span {
  fad: number;
  lad: number;
  point: boolean;
  extant: boolean;
}

function spans(mapped: readonly MappedInterval[], chronology: Chronology): Span[] {
  if (!mapped.length) throw new DatasetError("there are no intervals to place.");
  const toDate = (age: number | null) =>
    age === null ? -Infinity : chronology.ageOfEarth - age;
  return mapped.map((m) => ({
    fad: toDate(m.fadTrueAge),
    lad: toDate(m.ladTrueAge),
    point: m.fadSecularAge === m.ladSecularAge,
    extant: m.extant === true,
  }));
}

function inFlood(s: Span, start: number, end: number): boolean {
  return s.point ? start <= s.fad && s.fad < end : s.fad < end && s.lad > start;
}

function afterFlood(s: Span, end: number): boolean {
  return s.point ? s.fad >= end : s.lad > end;
}

function visibleIn(s: Span, old: number, young: number): boolean {
  return s.point ? old <= s.fad && s.fad <= young : s.fad < young && s.lad > old;
}

function scaleFor(
  all: readonly Span[], lo: number, hi: number, phase: RatePhase,
  start: number, end: number,
): AxisScale {
  const fads = all.map((s) => s.fad).filter((f) => lo <= f && f <= hi &&
    (phase === "flood" ? start <= f && f < end : f >= end));
  if (!fads.length || hi <= lo) return "linear";
  const edge = lo + LOG_FRACTION * (hi - lo);
  const crowded = fads.filter((f) => f <= edge).length;
  return crowded > LOG_SHARE * fads.length ? "log" : "linear";
}

function least(values: readonly number[]): number {
  let result = Infinity;
  for (const v of values) if (v < result) result = v;
  return result;
}

/** As `card.ranges.window_for`. */
export function windowFor(
  mapped: readonly MappedInterval[],
  chronology: Chronology,
  extent: WindowExtent = "data",
): RangeWindow {
  if (!EXTENTS.includes(extent)) {
    throw new DatasetError(`extent must be one of 'data', 'full', 'flood'; ` +
      `got ${JSON.stringify(extent)}`);
  }
  const all = spans(mapped, chronology);
  const start = chronology.floodStartDate;
  const end = chronology.floodEndDate;
  const present = chronology.ageOfEarth;
  const day = (date: number) => (date - start) * DAYS_PER_YEAR;

  let layout: WindowLayout;
  let old: number;
  let young: number;
  let floodDays: [number, number] | null = null;
  let postFloodYears: [number, number] | null = null;

  if (extent === "full") {
    [layout, old, young] = ["full", 0, present];
  } else if (extent === "flood") {
    if (end <= start) {
      throw new DatasetError("an instantaneous Flood has no year to show; " +
        "use the 'data' or 'full' extent.");
    }
    [layout, old, young] = ["flood", start, end];
    floodDays = [0, day(end)];
  } else {
    const inside = all.filter((s) => inFlood(s, start, end));
    const after = all.filter((s) => afterFlood(s, end));
    if (!inside.length && !after.length) {
      throw new DatasetError(
        "no interval reaches the Flood or anything after it, so there is no " +
        "data extent to show: every range is older than the calibration " +
        "reaches, or ends before the Flood.");
    }
    // Loops rather than Math.min(...spread): an upload can be large enough
    // to overflow the argument limit.
    old = inside.length
      ? least(inside.map((s) => Math.max(s.fad, start)))
      : least(after.map((s) => s.fad));
    young = after.length
      ? -least(after.map((s) => -s.lad))
      : -least(inside.map((s) => -Math.min(s.lad, end)));
    if (inside.length && after.length) {
      layout = "split";
      floodDays = [day(old), day(end)];
      postFloodYears = [0, young - end];
    } else if (inside.length) {
      layout = "flood";
      floodDays = [day(old), day(young)];
    } else {
      layout = "post_flood";
      postFloodYears = [old - end, young - end];
    }
  }

  const floodScale = floodDays === null ? "linear"
    : scaleFor(all, Math.max(old, start), Math.min(young, end), "flood", start, end);
  const postFloodScale = postFloodYears === null ? "linear"
    : scaleFor(all, Math.max(old, end), young, "post_flood", start, end);

  let outOfRange = 0, preFlood = 0, inFloodCount = 0, postFlood = 0;
  for (const s of all) {
    if (s.fad === -Infinity) outOfRange++;
    else if (s.fad < start) preFlood++;
    else if (s.fad < end) inFloodCount++;
    else postFlood++;
  }

  return {
    extent,
    layout,
    trueAgeSpan: [present - old, present - young],
    floodDays,
    postFloodYears,
    floodScale,
    postFloodScale,
    visible: all.filter((s) => visibleIn(s, old, young)).length,
    clippedOld: all.filter((s) => s.fad < old).length,
    clippedYoung: all.filter((s) => s.lad > young).length,
    outOfRange,
    preFlood,
    inFlood: inFloodCount,
    postFlood,
  };
}

/** Python's `statistics.median`. */
function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** As `card.ranges.rate_bins`, with the default bins. */
export function rateBins(
  mapped: readonly MappedInterval[],
  chronology: Chronology,
): RateBin[] {
  const all = spans(mapped, chronology);
  const start = chronology.floodStartDate;
  const end = chronology.floodEndDate;
  const present = chronology.ageOfEarth;

  // An instantaneous Flood has no days to bin; the bridge asks the package
  // for the same thing by passing `flood_bins=()`.
  const layout: Array<[RatePhase, number, number, number, number, boolean]> = [];
  if (end > start) {
    const length = (end - start) * DAYS_PER_YEAR;
    const last = FLOOD_BINS[FLOOD_BINS.length - 1];
    if (Math.abs(last - length) > 1e-9 * Math.max(last, length)) {
      throw new DatasetError(`the default Flood bins run to day ${last}, but ` +
        `this chronology's Flood lasts ${length} days.`);
    }
    for (let i = 0; i + 1 < FLOOD_BINS.length; i++) {
      const lo = FLOOD_BINS[i];
      const hi = FLOOD_BINS[i + 1];
      const isLast = i === FLOOD_BINS.length - 2;
      layout.push(["flood", lo, hi, start + lo / DAYS_PER_YEAR,
        isLast ? end : start + hi / DAYS_PER_YEAR, false]);
    }
  }
  const toPresent = present - end;
  for (const [lo, hi] of POST_FLOOD_BINS) {
    if (lo >= toPresent) break;
    if (hi === null || hi >= toPresent) {
      layout.push(["post_flood", lo, toPresent, end + lo, present, true]);
      break;
    }
    layout.push(["post_flood", lo, hi, end + lo, end + hi, false]);
  }

  return layout.map(([phase, lo, hi, first, last, closed]) => {
    const holds = (date: number) =>
      (first <= date && date < last) || (closed && date === last);
    const unit = phase === "flood" ? DAYS_PER_YEAR : 1;
    const born = all.filter((s) => holds(s.fad));
    const died = all.filter((s) => !s.extant &&
      (s.point ? holds(s.lad) : first < s.lad && s.lad <= last)).length;
    const standing = all.filter((s) =>
      s.point ? holds(s.fad) : s.fad < last && s.lad > first).length;
    const width = hi - lo;
    const mid = born.length ? median(born.map((s) => (s.lad - s.fad) * unit)) : null;
    return {
      phase,
      lo,
      hi,
      originations: born.length,
      extinctions: died,
      originationRate: born.length / width,
      extinctionRate: died / width,
      standingDiversity: standing,
      medianDuration: mid,
      turnoverResolved: mid === null || mid >= width,
    };
  });
}
