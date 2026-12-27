/**
 * Shared vocabulary for the model layer.
 *
 * These types mirror the `card` package deliberately closely — the naming rule
 * in particular. A quantity ending in `Age` is an AGE (years before present);
 * one ending in `Date` is a DATE (years after Day 1 of Creation). The two run
 * in opposite directions and a matching pair sums to `ageOfEarth`. Getting this
 * wrong caused a real fitting error in the package's history, which is why the
 * convention is carried into the type names rather than left to comments.
 */

/** Keys into `presets.json`. Strings rather than unions: presets are data. */
export type ChronologyKey = string;
export type BoundaryKey = string;
export type ModeKey = string;

/** A young-earth chronology. All DATEs except `ageOfEarth`, which is an AGE. */
export interface Chronology {
  readonly ageOfEarth: number;
  readonly floodStartDate: number;
  readonly floodEndDate: number;
  readonly iceAgeEndDate: number;
}

/** The nine parameters of `card.models.GeneralModelParams`, in linear units. */
export interface GeneralParams {
  readonly lambda_c: number;
  readonly lambda_F: number;
  readonly lambda_bg: number;
  readonly k_c: number;
  /** Relaxation *during* the Flood, `t_F < t <= t_F2`. Zero is a flat Flood. */
  readonly k_F: number;
  /** Relaxation *after* the Flood, `t > t_F2`. This is what pre-2026-08-09
   * builds called `k_F`, so a value read from an old payload means the wrong
   * phase here. */
  readonly k_PF: number;
  readonly t_c: number;
  readonly t_F: number;
  readonly t_F2: number;
}

/** One matched date pair: an event dated both ways. */
export interface Constraint {
  readonly label: string;
  /** AGE (years before present) at which the event happened. */
  readonly trueAge: number;
  /** The secular age rock formed at that event should appear to have. */
  readonly secularAge: number;
  readonly uncertainty: number;
}

/** What the user asked for. Presence of `overrides` makes it non-preset. */
export interface CalibrationRequest {
  readonly chronology: ChronologyKey;
  readonly boundary: BoundaryKey;
  /** Which Ice Age offset; a key into `ice_age_offsets.options`. */
  readonly iceAge: string;
  readonly mode: ModeKey;
  /**
   * Free-parameter overrides. Any value here means the request is no longer a
   * preset, so only the live source can answer it.
   */
  readonly overrides?: Readonly<Partial<GeneralParams>>;
}

/** A solved model, plus everything needed to describe and reuse it. */
export interface Calibration {
  readonly request: CalibrationRequest;
  readonly params: GeneralParams;
  readonly chronology: Chronology;
  readonly constraints: readonly Constraint[];
  /** Relative misfit per constraint, as `predicted / target - 1`. */
  readonly residuals: readonly number[];
  readonly maxAbsResidual: number;
  /** Largest secular age this model can produce; the domain of `inverseAge`. */
  readonly maxSecularAge: number;
  /**
   * False when these numbers were interpolated from the precomputed table
   * rather than computed by the model. Interpolated values are good to ~0.8%
   * on a forward age and ~0.9% on an inverse one — fine for a chart, too coarse
   * to present as an exact figure. The UI should mark them.
   */
  readonly exact: boolean;
  /** Set when the calibration came from a named preset. */
  readonly presetKey?: string;
}

/**
 * Sampled curve. Parallel arrays rather than objects: this gets large.
 *
 * `exact` here asks a narrower question than `Calibration.exact`: did these
 * sample values come from the model? For both sources they did — the
 * precomputed generator called `forward_age` at exactly these ages. What is
 * approximate about the precomputed source is answering at an *arbitrary* age,
 * which interpolates between rows, and `Calibration.exact` governs that.
 */
export interface Series {
  /** AGEs, ascending. */
  readonly trueAge: readonly number[];
  /** Apparent secular age at each `trueAge`. */
  readonly secularAge: readonly number[];
  readonly exact: boolean;
}

/**
 * Decay-rate history: lambda against DATE.
 *
 * The one curve in the app whose x axis is a DATE (years after Day 1 of
 * Creation) rather than an AGE. It is also the one that genuinely steps —
 * `forward_age` is the integral of a bounded rate and therefore continuous,
 * but lambda itself jumps at t_F, the Flood's onset. It does *not* jump at
 * t_F2: `lambda_F2` is pinned to whatever the in-Flood exponential has reached
 * by then, so the rate changes pace there rather than value. The onset carries
 * two samples so a chart draws its jump rather than a ramp.
 */
export interface LambdaSeries {
  /** DATEs, ascending, from 0 to the present. */
  readonly date: readonly number[];
  /** lambda at each DATE, as a multiple of background. */
  readonly lambda: readonly number[];
  readonly floodStartDate: number;
  readonly floodEndDate: number;
  readonly presentDate: number;
  readonly exact: boolean;
}

/**
 * One chronostratigraphic unit, with its secular span mapped through the model.
 *
 * `inRange` is false when the unit's base is older than the calibration can
 * produce — pinning the Flood to the K/Pg boundary caps the model at 66 Myr, so
 * the Cretaceous and everything older simply has no young-earth date. Reported
 * rather than dropped, so a chart can say the column runs out.
 */
export interface GeologicUnit {
  readonly name: string;
  readonly rank: string;
  /** Older boundary, secular years. */
  readonly baseSecularAge: number;
  /** Younger boundary, secular years. */
  readonly topSecularAge: number;
  readonly inRange: boolean;
  /** AGE of the older boundary. Absent when out of range. */
  readonly baseTrueAge?: number;
  readonly topTrueAge?: number;
  /** Young-earth years the unit occupies. Absent when out of range. */
  readonly durationTrue?: number;
  /** Secular years elapsed per young-earth year across this unit. */
  readonly acceleration?: number | null;
}

export interface GeologicColumn {
  readonly units: readonly GeologicUnit[];
  readonly maxSecularAge: number;
  readonly exact: boolean;
}

// ---------------------------------------------------------------------------
// Fossil ranges -- or any labelled secular-age intervals. Mirrors
// `card.ranges`; the live suite holds the two to identical output.
// ---------------------------------------------------------------------------

/** How a range is read off its two brackets. See `rangeFor` in ranges.ts. */
export type RangePolicy = "midpoint" | "maximum" | "minimum";

/** What the fossil-range CSV holds: `card.ranges.CSV_TABLES`. */
export type RangesCsvTable = "bins" | "ranges";

/** What a window covers: the data, the whole timeline, or the Flood year. */
export type WindowExtent = "data" | "full" | "flood";

/**
 * How a window is drawn. `split` is two panels sharing rows -- the Flood in
 * days, the post-Flood period in years -- broken at the Flood's end. `full`
 * is one linear axis, Creation to the present.
 */
export type WindowLayout = "post_flood" | "flood" | "split" | "full";

export type AxisScale = "linear" | "log";

/** Inside the Flood bins are days after its onset; after it, years after its end. */
export type RatePhase = "flood" | "post_flood";

/**
 * One range, as two bracketed observations, in secular years before present.
 *
 * Neither appearance is a date: each is known to a bracket, `early` the
 * oldest it could be and `late` the youngest. For PaleobioDB data those are
 * stratigraphic bin edges.
 */
export interface TaxonInterval {
  readonly label: string;
  /** The row a chart collapses this into; null if unassigned. */
  readonly group: string | null;
  /** Unique within a dataset when present. Labels need not be. */
  readonly id: string | null;
  /** Living (its LAD is the present), extinct, or unknown (treated as extinct). */
  readonly extant: boolean | null;
  readonly occurrences: number | null;
  readonly fadEarly: number;
  readonly fadLate: number;
  readonly ladEarly: number;
  readonly ladLate: number;
}

/** A parsed `card.ranges/1` file. Bounds are always years, whatever `unit` says. */
export interface IntervalDataset {
  readonly label: string;
  /** "species", "genus": a curve of originating genera is not a speciation curve. */
  readonly rank: string | null;
  /** The rank `TaxonInterval.group` names. */
  readonly groupRank: string | null;
  /** Overrides every row's `extant`; applied when the file is parsed. */
  readonly cladeExtinct: boolean;
  /** The unit the source file was in. */
  readonly unit: "Ma" | "ka" | "yr";
  /** Provenance, carried through unread. */
  readonly source: Readonly<Record<string, unknown>> | null;
  readonly intervals: readonly TaxonInterval[];
}

/** One interval in young-earth time. Every `*Age` is an AGE. */
export interface MappedInterval {
  readonly label: string;
  readonly group: string | null;
  readonly id: string | null;
  readonly extant: boolean | null;
  readonly occurrences: number | null;
  /** FAD and LAD under the policy, secular years; the LAD is 0 if living. */
  readonly fadSecularAge: number;
  readonly ladSecularAge: number;
  /** The FAD is within the calibration. The LAD may be mapped even if not. */
  readonly inRange: boolean;
  readonly fadTrueAge: number | null;
  readonly ladTrueAge: number | null;
  /** (early, late) true AGEs; a bound past the calibration is null. */
  readonly fadBracketTrue: readonly [number | null, number | null];
  /** Null for a living taxon, whose LAD is the present by assertion. */
  readonly ladBracketTrue: readonly [number | null, number | null] | null;
  /** True years, FAD to LAD; null unless both are in range. */
  readonly durationTrue: number | null;
  /** Secular years per true year across the range; null at zero duration. */
  readonly acceleration: number | null;
  /** One instant: one stratigraphic bin. */
  readonly zeroLength: boolean;
}

/**
 * The part of the timeline to draw, and how. Named `RangeWindow` because the
 * DOM already owns `Window`.
 *
 * The FAD census -- `outOfRange + preFlood + inFlood + postFlood` -- always
 * sums to the number of intervals, whatever the extent.
 */
export interface RangeWindow {
  readonly extent: WindowExtent;
  readonly layout: WindowLayout;
  /** (oldest, youngest) true AGE the window covers. */
  readonly trueAgeSpan: readonly [number, number];
  /** (first, last) day after the Flood's onset its panel covers; null if none. */
  readonly floodDays: readonly [number, number] | null;
  /** (first, last) year after the Flood's end its panel covers; null if none. */
  readonly postFloodYears: readonly [number, number] | null;
  readonly floodScale: AxisScale;
  readonly postFloodScale: AxisScale;
  readonly visible: number;
  readonly clippedOld: number;
  readonly clippedYoung: number;
  readonly outOfRange: number;
  readonly preFlood: number;
  readonly inFlood: number;
  readonly postFlood: number;
}

/**
 * Originations and extinctions in one bin. Per day inside the Flood, per year
 * after it, and never converted into each other.
 */
export interface RateBin {
  readonly phase: RatePhase;
  readonly lo: number;
  readonly hi: number;
  readonly originations: number;
  readonly extinctions: number;
  readonly originationRate: number;
  readonly extinctionRate: number;
  /** Ranges present at any time in the bin. */
  readonly standingDiversity: number;
  /** Median duration of the ranges originating here, in the bin's unit. */
  readonly medianDuration: number | null;
  /**
   * False when that median is shorter than the bin: most taxa start and end
   * in the same bin, so origination and extinction coincide by construction.
   */
  readonly turnoverResolved: boolean;
}

export interface IntervalOptions {
  readonly policy?: RangePolicy;
  readonly extent?: WindowExtent;
}

/** A dataset under one calibration: mapped, windowed and binned. */
export interface MappedSeries {
  readonly intervals: readonly MappedInterval[];
  readonly window: RangeWindow;
  readonly bins: readonly RateBin[];
  readonly policy: RangePolicy;
  /**
   * False from the precomputed source, which interpolates. Inside the Flood
   * its positions are good to a bound stated in hours, not a percentage --
   * see `PRECOMPUTED_RANGE_ACCURACY` in ranges.ts.
   */
  readonly exact: boolean;
}

/** Thrown when an interval dataset fails validation. */
export class DatasetError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "DatasetError";
  }
}

/** Thrown when a source is asked for something it structurally cannot answer. */
export class UnsupportedRequestError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UnsupportedRequestError";
  }
}

/** Thrown when the model itself rejects the input; carries the package's prose. */
export class ModelError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ModelError";
  }
}

export function hasOverrides(request: CalibrationRequest): boolean {
  return !!request.overrides && Object.keys(request.overrides).length > 0;
}

/**
 * `masoretic:kpg:default`.
 *
 * The Ice Age offset is part of the key because it is part of the solve: the
 * third matched pair fixes `k_PF`, so two requests differing only in that
 * offset are different calibrations, not the same one relabelled.
 */
export function presetKeyFor(request: CalibrationRequest): string {
  return `${request.chronology}:${request.boundary}:${request.iceAge}`;
}
