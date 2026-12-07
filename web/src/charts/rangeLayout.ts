/**
 * Geometry for the fossil range chart: panels, positions, rows, the
 * diversity band.
 *
 * Kept out of the component so the rules can be tested without a DOM, and
 * because this is where the chart's honesty lives: which side of the Flood's
 * end a mark lands on, what a collapsed row hides, and what a range cut off
 * by the frame says about itself.
 *
 * Every panel runs past-to-present, left to right, like the geologic column.
 * What changes between panels is the unit: days after the Flood began, years
 * after it ended, or (for the full timeline) years before present. Those are
 * never converted into each other -- `card.ranges` keeps the Flood in days
 * and the era after it in years, and so does the axis.
 */

import { scaleLinear, scaleSymlog } from "d3-scale";

import { linearTicks } from "./axes.js";
import { formatAge, formatDuration, trim } from "./format.js";
import { DAYS_PER_YEAR, daysAfterOnset, yearsAfterFlood } from "../model/ranges.js";
import type {
  AxisScale, Chronology, MappedInterval, RangeWindow, RateBin,
} from "../model/types.js";

export type PanelKind = "flood" | "post_flood" | "full";

/** Where a range's first appearance falls. Colour encodes this, and only this. */
export type Phase = "out_of_range" | "pre_flood" | "flood" | "post_flood";

export interface Panel {
  readonly kind: PanelKind;
  /** Left edge and width, in plot pixels. */
  readonly x0: number;
  readonly width: number;
  /**
   * In the panel's own unit: days after the Flood began, years after it
   * ended, or -- for `full` -- true AGE, oldest first.
   */
  readonly domain: readonly [number, number];
  readonly scale: AxisScale;
  readonly ticks: readonly number[];
  /** Panel unit to pixels. */
  readonly toPx: (u: number) => number;
  /** True AGE to the panel's unit. */
  readonly unitOf: (trueAge: number) => number;
}

/**
 * A position on the axis. `clipped` is -1 if the age is older than the axis
 * reaches and was held at its left edge, 1 if younger and held at its right.
 */
export interface Placement {
  readonly px: number;
  readonly clipped: -1 | 0 | 1;
}

/**
 * Which panel an age exactly on the Flood's end belongs to.
 *
 * The package's rule: an instant on a boundary belongs to the side the range
 * occupies. A FAD on the Flood's end is post-Flood, so it is drawn at the
 * start of the post-Flood panel; a LAD there ends an in-Flood range, so it is
 * drawn at the end of the Flood panel instead of reaching across the break.
 */
export type Tie = "flood" | "post_flood";

export interface Axis {
  readonly panels: readonly Panel[];
  readonly width: number;
  /** The pixels between the two panels of a split layout. */
  readonly gap: readonly [number, number] | null;
  readonly place: (trueAge: number, tie?: Tie) => Placement;
}

/** Pixels between the panels of a split layout, where the break is drawn. */
export const SPLIT_GAP = 18;
/** No panel of a split layout gets less than this share of the width. */
export const SPLIT_FLOOR = 0.2;
/** Fraction of a data extent added at an edge, so a mark is not on the frame. */
const PAD = 0.03;
/** Closest two tick labels may sit. */
const MIN_TICK_PX = 44;

// d3's symlog with constant 1: linear near zero, logarithmic far from it, so
// the Flood's end (year 0) and its start (day 0) stay on the axis.
const symlog = (u: number) => Math.sign(u) * Math.log1p(Math.abs(u));
const unsymlog = (t: number) => Math.sign(t) * Math.expm1(Math.abs(t));

/**
 * Widen a data extent a little, never past `limits`, and never on a side
 * that is structural -- the Flood's end in a split layout is the break, not
 * an edge of the data.
 */
export function padDomain(
  [lo, hi]: readonly [number, number],
  scale: AxisScale,
  limits: readonly [number, number],
  keep: { lo?: boolean; hi?: boolean } = {},
): [number, number] {
  const f = scale === "log" ? symlog : (u: number) => u;
  const g = scale === "log" ? unsymlog : (t: number) => t;
  const a = f(lo);
  const b = f(hi);
  // A single instant has no span to take a fraction of.
  const pad = b > a ? (b - a) * PAD : scale === "log" ? 0.05 : 0.5;
  let left = keep.lo ? lo : Math.max(limits[0], g(a - pad));
  let right = keep.hi ? hi : Math.min(limits[1], g(b + pad));
  if (!(right > left)) {
    // Pinned against a limit on both sides; open whichever side can move.
    if (!keep.hi && right < limits[1]) right = Math.min(limits[1], left + 1);
    else if (!keep.lo) left = Math.max(limits[0], right - 1);
  }
  return [left, right];
}

/**
 * Tick values for a panel, thinned so labels do not collide.
 *
 * On a log axis the decades go in first and 2s and 5s only where there is
 * room, so a thinning pass never trades "100" for "200".
 */
export function panelTicks(
  domain: readonly [number, number],
  scale: AxisScale,
  toPx: (u: number) => number,
  width: number,
): number[] {
  const lo = Math.min(domain[0], domain[1]);
  const hi = Math.max(domain[0], domain[1]);
  const chosen: number[] = [];
  const fits = (v: number) =>
    chosen.every((c) => Math.abs(toPx(c) - toPx(v)) >= MIN_TICK_PX);
  if (scale === "log") {
    const decades: number[] = lo <= 0 && hi >= 0 ? [0] : [];
    const between: number[] = [];
    const first = Math.floor(Math.log10(Math.max(lo, 0.1)));
    for (let e = first; 10 ** e <= hi; e++) {
      for (const m of [1, 2, 5]) {
        const v = Number((m * 10 ** e).toPrecision(12));
        if (v < lo || v > hi) continue;
        (m === 1 ? decades : between).push(v);
      }
    }
    for (const v of [...decades, ...between]) if (fits(v)) chosen.push(v);
    return chosen.sort((a, b) => a - b);
  }
  for (const v of linearTicks(lo, hi, Math.max(4, Math.floor(width / 55)))) {
    if (v >= lo && v <= hi && fits(v)) chosen.push(v);
  }
  return chosen;
}

function makePanel(
  kind: PanelKind,
  x0: number,
  width: number,
  domain: readonly [number, number],
  scale: AxisScale,
  unitOf: (trueAge: number) => number,
): Panel {
  const s = scale === "log"
    ? scaleSymlog().constant(1).domain([...domain]).range([x0, x0 + width])
    : scaleLinear().domain([...domain]).range([x0, x0 + width]);
  const toPx = (u: number) => s(u);
  return {
    kind, x0, width, domain, scale, unitOf, toPx,
    ticks: panelTicks(domain, scale, toPx, width),
  };
}

/**
 * The axis a window asks for, `width` pixels wide.
 *
 * `floodScale` and `postFloodScale` override the window's suggestions; null
 * keeps them.
 */
export function buildAxis(
  window: RangeWindow,
  chronology: Chronology,
  width: number,
  floodScale: AxisScale | null = null,
  postFloodScale: AxisScale | null = null,
): Axis {
  const floodLength = (chronology.floodEndDate - chronology.floodStartDate) * DAYS_PER_YEAR;
  const toPresent = chronology.ageOfEarth - chronology.floodEndDate;
  const floodEndAge = toPresent;
  const days = (age: number) => daysAfterOnset(age, chronology);
  const years = (age: number) => yearsAfterFlood(age, chronology);
  const fScale = floodScale ?? window.floodScale;
  const pScale = postFloodScale ?? window.postFloodScale;
  const isData = window.extent === "data";

  let panels: Panel[];
  let gap: [number, number] | null = null;

  switch (window.layout) {
    case "full":
      panels = [makePanel("full", 0, width, [chronology.ageOfEarth, 0], "linear", (a) => a)];
      break;
    case "flood": {
      const domain = isData
        ? padDomain(window.floodDays!, fScale, [0, floodLength])
        : window.floodDays!;
      panels = [makePanel("flood", 0, width, domain, fScale, days)];
      break;
    }
    case "post_flood":
      panels = [makePanel("post_flood", 0, width,
        padDomain(window.postFloodYears!, pScale, [0, toPresent]), pScale, years)];
      break;
    case "split": {
      // Widths follow where the first appearances are, with a floor: at K/Pg
      // three ammonoid genera of 2,836 reach past the Flood, and an even
      // split would hand them half the chart.
      const total = window.inFlood + window.postFlood;
      const share = Math.min(1 - SPLIT_FLOOR, Math.max(SPLIT_FLOOR,
        total ? window.inFlood / total : 0.5));
      const usable = width - SPLIT_GAP;
      const floodWidth = usable * share;
      gap = [floodWidth, floodWidth + SPLIT_GAP];
      panels = [
        makePanel("flood", 0, floodWidth,
          padDomain(window.floodDays!, fScale, [0, floodLength], { hi: true }),
          fScale, days),
        makePanel("post_flood", gap[1], usable - floodWidth,
          padDomain(window.postFloodYears!, pScale, [0, toPresent], { lo: true }),
          pScale, years),
      ];
      break;
    }
  }

  const place = (trueAge: number, tie: Tie = "post_flood"): Placement => {
    let panel = panels[0];
    if (panels.length === 2) {
      const flood = trueAge > floodEndAge || (trueAge === floodEndAge && tie === "flood");
      panel = flood ? panels[0] : panels[1];
    }
    const px = panel.toPx(panel.unitOf(trueAge));
    const left = panel.x0;
    const right = panel.x0 + panel.width;
    if (px < left) return { px: left, clipped: -1 };
    if (px > right) return { px: right, clipped: 1 };
    return { px, clipped: 0 };
  };

  return { panels, width, gap, place };
}

// ---------------------------------------------------------------------- rows

export function phaseOf(m: MappedInterval, chronology: Chronology): Phase {
  if (m.fadTrueAge === null) return "out_of_range";
  const startAge = chronology.ageOfEarth - chronology.floodStartDate;
  const endAge = chronology.ageOfEarth - chronology.floodEndDate;
  // As the package's census: a FAD on the Flood's end is post-Flood.
  if (m.fadTrueAge > startAge) return "pre_flood";
  if (m.fadTrueAge > endAge) return "flood";
  return "post_flood";
}

export interface GroupSummary {
  /** Stable key; distinct from every real group name. */
  readonly key: string;
  readonly label: string;
  /** Indices into the intervals, oldest first appearance first. */
  readonly members: readonly number[];
  /** True AGE of the oldest first appearance the calibration reaches. */
  readonly oldestFad: number | null;
  /** True AGE of the youngest last appearance. */
  readonly youngestLad: number | null;
  readonly counts: Readonly<Record<Phase, number>>;
}

/** The key of the rows with no group. A NUL cannot occur in a parsed label. */
export const UNASSIGNED = "\u0000unassigned";

/** Oldest first; a range the calibration cannot reach sorts last. */
function byFad(a: MappedInterval, b: MappedInterval): number {
  const fa = a.fadTrueAge ?? -Infinity;
  const fb = b.fadTrueAge ?? -Infinity;
  if (fa !== fb) return fb - fa;
  const la = a.ladTrueAge ?? -Infinity;
  const lb = b.ladTrueAge ?? -Infinity;
  if (la !== lb) return lb - la;
  return a.label < b.label ? -1 : a.label > b.label ? 1 : 0;
}

/**
 * One summary per group, ordered by first appearance.
 *
 * A group whose every range is beyond the calibration sorts last: it draws
 * nothing, and the out-of-range notice already accounts for it. The rows
 * with no group come after every real group, wherever their ranges fall:
 * they are a remainder, not a family, and in the middle of the list they
 * read as one.
 */
export function summarizeGroups(
  intervals: readonly MappedInterval[],
  chronology: Chronology,
  unassignedLabel: string,
): GroupSummary[] {
  const byGroup = new Map<string, number[]>();
  intervals.forEach((m, i) => {
    const key = m.group ?? UNASSIGNED;
    const list = byGroup.get(key);
    if (list) list.push(i);
    else byGroup.set(key, [i]);
  });

  const groups: GroupSummary[] = [];
  for (const [key, members] of byGroup) {
    members.sort((i, j) => byFad(intervals[i], intervals[j]));
    const counts: Record<Phase, number> = {
      out_of_range: 0, pre_flood: 0, flood: 0, post_flood: 0,
    };
    let oldestFad: number | null = null;
    let youngestLad: number | null = null;
    for (const i of members) {
      const m = intervals[i];
      counts[phaseOf(m, chronology)]++;
      if (m.fadTrueAge !== null && (oldestFad === null || m.fadTrueAge > oldestFad)) {
        oldestFad = m.fadTrueAge;
      }
      if (m.fadTrueAge !== null && m.ladTrueAge !== null &&
          (youngestLad === null || m.ladTrueAge < youngestLad)) {
        youngestLad = m.ladTrueAge;
      }
    }
    groups.push({
      key, members, oldestFad, youngestLad, counts,
      label: key === UNASSIGNED ? unassignedLabel : key,
    });
  }
  return groups.sort((a, b) => {
    if ((a.key === UNASSIGNED) !== (b.key === UNASSIGNED)) return a.key === UNASSIGNED ? 1 : -1;
    const fa = a.oldestFad ?? -Infinity;
    const fb = b.oldestFad ?? -Infinity;
    if (fa !== fb) return fb - fa;
    return a.label < b.label ? -1 : a.label > b.label ? 1 : 0;
  });
}

export type Row =
  | { readonly kind: "group"; readonly group: GroupSummary; readonly expanded: boolean }
  | { readonly kind: "member"; readonly index: number; readonly groupKey: string }
  | { readonly kind: "more"; readonly groupKey: string; readonly shown: number; readonly total: number };

/** How many members an expanded group lists before asking. */
export const EXPANSION_STEP = 100;

/**
 * The rows to draw: every group, and the members of the expanded ones.
 *
 * Expansion is capped, because one ammonoid order, Ammonitida, holds 1,361
 * genera; "show more" lists the next `EXPANSION_STEP`.
 */
export function layoutRows(
  groups: readonly GroupSummary[],
  expanded: ReadonlySet<string>,
  shown: ReadonlyMap<string, number> = new Map(),
): Row[] {
  const rows: Row[] = [];
  for (const group of groups) {
    const open = expanded.has(group.key);
    rows.push({ kind: "group", group, expanded: open });
    if (!open) continue;
    const limit = Math.min(group.members.length, shown.get(group.key) ?? EXPANSION_STEP);
    for (let i = 0; i < limit; i++) {
      rows.push({ kind: "member", index: group.members[i], groupKey: group.key });
    }
    if (limit < group.members.length) {
      rows.push({ kind: "more", groupKey: group.key, shown: limit, total: group.members.length });
    }
  }
  return rows;
}

/**
 * Which groups start expanded. A small dataset is a list to read, not a
 * summary to drill into -- and a file with one group (or none) would
 * otherwise open as a single opaque row.
 */
export function initiallyExpanded(
  groups: readonly GroupSummary[],
  rangeCount: number,
): Set<string> {
  return groups.length === 1 || rangeCount <= 40
    ? new Set(groups.map((g) => g.key))
    : new Set();
}

// ----------------------------------------------------------------- diversity

export interface DiversityBar {
  readonly x1: number;
  readonly x2: number;
  readonly bin: RateBin;
}

/**
 * The rate bins' standing diversity, placed on the axis. A bin wholly
 * outside the axis is dropped; one straddling an edge is cut at it.
 */
export function diversityBars(
  bins: readonly RateBin[],
  chronology: Chronology,
  axis: Axis,
): DiversityBar[] {
  const startAge = chronology.ageOfEarth - chronology.floodStartDate;
  const endAge = chronology.ageOfEarth - chronology.floodEndDate;
  const bars: DiversityBar[] = [];
  for (const bin of bins) {
    const flood = bin.phase === "flood";
    const older = flood ? startAge - bin.lo / DAYS_PER_YEAR : endAge - bin.lo;
    const younger = flood ? startAge - bin.hi / DAYS_PER_YEAR : endAge - bin.hi;
    const a = axis.place(older, bin.phase);
    const b = axis.place(younger, bin.phase);
    if (a.clipped === 1 || b.clipped === -1) continue;
    if (b.px - a.px < 0.5) continue;
    bars.push({ x1: a.px, x2: b.px, bin });
  }
  return bars;
}

// --------------------------------------------------------------------- words

/**
 * A true age, said the way the axis shows it: a day of the Flood, or a span
 * after it. `digits` follows the source -- an interpolated position quoted
 * to six figures would be inventing three.
 */
export function describeAge(trueAge: number, chronology: Chronology, digits = 4): string {
  const startAge = chronology.ageOfEarth - chronology.floodStartDate;
  const endAge = chronology.ageOfEarth - chronology.floodEndDate;
  if (trueAge > startAge) return `${formatAge(trueAge, digits + 2)} BP, before the Flood`;
  if (trueAge > endAge) return `day ${trim(daysAfterOnset(trueAge, chronology), digits)} of the Flood`;
  const after = yearsAfterFlood(trueAge, chronology);
  if (after === 0) return "the end of the Flood";
  if (trueAge === 0) return "the present";
  return `${formatDuration(after)} after the Flood (${formatAge(trueAge, digits)} BP)`;
}

/** A tick label in the panel's unit. */
export function tickLabel(panel: Panel, value: number): string {
  if (panel.kind === "full") return value === 0 ? "0" : formatAge(value, 3);
  return trim(value, 4);
}
