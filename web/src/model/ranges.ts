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

// ----------------------------------------------------------------------- csv
//
// A port of `card.ranges`' CSV layer, line for line: a CSV is translated into
// the JSON document and handed to `parseDataset`, so every rule lives in one
// place. Both sides are pinned to `tests/data/ranges_csv_cases.json`, which
// is why the parser is written out: the two must split a file identically,
// malformed quoting included.

/** The suffix on a bound column names its unit: `fad_early_ma` is in Ma. */
const CSV_UNITS: Record<string, IntervalDataset["unit"]> = { ma: "Ma", ka: "ka", yr: "yr" };
const CSV_TEXT_COLUMNS = ["id", "label", "group"];
const CSV_COLUMNS = [
  "id", "label", "group", ...FILE_BOUNDS.map((b) => `${b}_<unit>`), "occurrences", "extant",
];
const CSV_HEADER_KEYS = ["label", "rank", "group_rank", "clade_extinct", "source"];
const CSV_BOUND = /^(fad_early|fad_late|lad_early|lad_late)_([a-z]+)$/;
/** `key: value`. Not `key://`, so a comment may start with a URL. */
const CSV_HEADER_FIELD = /^([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?)\s*:(?!\/\/)(.*)$/;
/** A plain decimal: not `Number()`'s `0x10` or `Infinity`, nor Python's `inf`. */
const CSV_NUMBER = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
const CSV_WHOLE = /^\d+$/;
const CSV_ROW_INDEX = /^intervals\[(\d+)\]/;

type CsvRecord = [line: number, cells: string[]];

/** Split CSV text into (first line, cells) records, RFC 4180 quoting. */
function csvRecords(text: string, line: number): CsvRecord[] {
  const records: CsvRecord[] = [];
  const n = text.length;
  let i = 0;
  while (i < n) {
    const start = line;
    const row: string[] = [];
    for (;;) {
      let j = i;
      while (j < n && (text[j] === " " || text[j] === "\t")) j++;
      if (j < n && text[j] === '"') {
        const opened = line;
        const parts: string[] = [];
        i = j + 1;
        for (;;) {
          if (i >= n) throw new DatasetError(`line ${opened}: a quoted value is never closed.`);
          const c = text[i];
          if (c === '"') {
            if (i + 1 < n && text[i + 1] === '"') {
              parts.push('"');
              i += 2;
              continue;
            }
            i += 1;
            break;
          }
          if (c === "\n" || (c === "\r" && text[i + 1] !== "\n")) line += 1;
          parts.push(c);
          i += 1;
        }
        while (i < n && (text[i] === " " || text[i] === "\t")) i++;
        if (i < n && !",\r\n".includes(text[i])) {
          throw new DatasetError(`line ${line}: a quoted value must be followed by a ` +
            "comma or the end of the line.");
        }
        row.push(parts.join(""));
      } else {
        while (j < n && !",\r\n".includes(text[j])) j++;
        row.push(text.slice(i, j));
        i = j;
      }
      if (i < n && text[i] === ",") {
        i += 1;
        continue;
      }
      break;
    }
    if (i < n) {
      i += text.startsWith("\r\n", i) ? 2 : 1;
      line += 1;
    }
    records.push([start, row]);
  }
  return records;
}

/** The leading `#` lines: fields, comments, where the columns begin, and their line. */
function csvHeader(text: string): {
  fields: Map<string, string | boolean>; comments: string[]; offset: number; line: number;
} {
  const fields = new Map<string, string | boolean>();
  const comments: string[] = [];
  const n = text.length;
  let pos = 0;
  let line = 1;
  while (pos < n) {
    let end = pos;
    while (end < n && text[end] !== "\r" && text[end] !== "\n") end++;
    let content = text.slice(pos, end).trim();
    if (content && !content.startsWith("#")) break;
    pos = end + (text.startsWith("\r\n", end) ? 2 : 1);
    const here = line;
    line += 1;
    content = content.slice(1).trim();
    const match = CSV_HEADER_FIELD.exec(content);
    if (!match) {
      if (content) comments.push(content);
      continue;
    }
    const key = match[1];
    const value = match[2].trim();
    if (key === "unit") {
      throw new DatasetError(`line ${here}: the unit goes in the column names, not the ` +
        "header -- fad_early_ma, fad_early_ka or fad_early_yr.");
    }
    if (!(CSV_HEADER_KEYS.includes(key) || key.startsWith("source."))) {
      throw new DatasetError(`line ${here}: unknown header key '${key}'.  Allowed: ` +
        `${[...CSV_HEADER_KEYS].sort().join(", ")}, source.<field>.  A ` +
        "'#' line that does not begin 'key:' is a comment.");
    }
    // `source` is the source's name; the rest of it is `source.<field>`.
    const canonical = key === "source" ? "source.name" : key;
    if (fields.has(canonical)) throw new DatasetError(`line ${here}: '${key}' is given twice.`);
    if (!value) throw new DatasetError(`line ${here}: '${key}' has no value.`);
    if (key === "clade_extinct") {
      const lower = value.toLowerCase();
      if (lower !== "true" && lower !== "false") {
        throw new DatasetError(`line ${here}: clade_extinct must be true or false, ` +
          `got '${value}'.`);
      }
      fields.set(canonical, lower === "true");
    } else {
      fields.set(canonical, value);
    }
  }
  return { fields, comments, offset: pos, line };
}

/** Map column names to document keys; returns the keys and the unit. */
function csvColumns(names: string[], line: number): { keys: string[]; unit: string } {
  if (names.length === 1) {
    for (const [sep, called] of [[";", "semicolons"], ["\t", "tabs"]] as const) {
      if (names[0].includes(sep)) {
        throw new DatasetError(`line ${line}: the column names are separated by ` +
          `${called}.  Save the file as comma-separated values.`);
      }
    }
  }
  const keys: string[] = [];
  const units: string[] = [];
  const unknown: string[] = [];
  for (const raw of names) {
    const name = raw.trim().toLowerCase();
    const match = CSV_BOUND.exec(name);
    if ((FILE_BOUNDS as readonly string[]).includes(name)) {
      throw new DatasetError(`line ${line}: column '${name}' needs its unit: ${name}_ma, ` +
        `${name}_ka or ${name}_yr.`);
    }
    let key: string;
    if (match && match[2] in CSV_UNITS) {
      key = match[1];
      units.push(match[2]);
    } else if (CSV_TEXT_COLUMNS.includes(name) || name === "occurrences" || name === "extant") {
      key = name;
    } else if (name === "") {
      key = "";
    } else {
      unknown.push(`'${raw.trim()}'`);
      continue;
    }
    if (key && keys.includes(key)) {
      throw new DatasetError(`line ${line}: column '${name}' appears twice.`);
    }
    keys.push(key);
  }
  if (unknown.length) {
    throw new DatasetError(`line ${line}: unknown column(s) ${unknown.join(", ")}.  ` +
      `Allowed: ${CSV_COLUMNS.join(", ")}, where <unit> is ma, ka or yr.`);
  }
  const distinct = [...new Set(units)].sort();
  if (distinct.length > 1) {
    throw new DatasetError(`line ${line}: the bound columns mix units ` +
      `(${distinct.join(", ")}); use one.`);
  }
  const unit = units.length ? units[0] : "<unit>";
  const missing = ["label", ...FILE_BOUNDS]
    .filter((k) => !keys.includes(k))
    .map((k) => (k === "label" ? k : `${k}_${unit}`));
  if (missing.length) {
    throw new DatasetError(`line ${line}: missing column(s) ${missing.join(", ")}.`);
  }
  return { keys, unit };
}

function csvCell(key: string, column: string, cell: string, line: number): unknown {
  if ((FILE_BOUNDS as readonly string[]).includes(key)) {
    if (!cell) throw new DatasetError(`line ${line}: ${column} is empty.`);
    if (!CSV_NUMBER.test(cell)) {
      throw new DatasetError(`line ${line}: ${column} must be a number, got '${cell}'.`);
    }
    return Number(cell);
  }
  if (key === "occurrences") {
    if (!CSV_WHOLE.test(cell)) {
      throw new DatasetError(`line ${line}: occurrences must be a whole number, got ` +
        `'${cell}'.`);
    }
    return Number(cell);
  }
  if (key === "extant") {
    const lower = cell.toLowerCase();
    if (lower !== "true" && lower !== "false") {
      throw new DatasetError(`line ${line}: extant must be true, false or empty, got ` +
        `'${cell}'.`);
    }
    return lower === "true";
  }
  return cell;
}

function csvParse(
  text: string, label: string | null,
): { doc: Record<string, unknown>; lines: number[] } {
  if (text.startsWith("﻿")) text = text.slice(1);
  const { fields, comments, offset, line: first } = csvHeader(text);
  const records = csvRecords(text.slice(offset), first)
    .filter(([, cells]) => cells.some((c) => c.trim()));
  if (!records.length) throw new DatasetError("the file has no column names.");
  const [headLine, names] = records[0];
  const { keys, unit } = csvColumns(names, headLine);
  const columns = names.map((name) => name.trim());

  const rows: Record<string, unknown>[] = [];
  const lines: number[] = [];
  for (const [line, all] of records.slice(1)) {
    let cells = all;
    if (cells[0].trim().startsWith("#")) {
      throw new DatasetError(`line ${line}: '#' lines belong above the column names.`);
    }
    if (cells.length > keys.length) {
      if (cells.slice(keys.length).some((c) => c.trim())) {
        throw new DatasetError(`line ${line}: ${cells.length} values, but only ` +
          `${keys.length} columns.`);
      }
      cells = cells.slice(0, keys.length);
    }
    const row: Record<string, unknown> = {};
    keys.forEach((key, index) => {
      const cell = index < cells.length ? cells[index].trim() : "";
      if (!key) {
        if (cell) {
          throw new DatasetError(`line ${line}: a value sits under a column with no name.`);
        }
        return;
      }
      if (!cell && !(FILE_BOUNDS as readonly string[]).includes(key)) return;
      row[key] = csvCell(key, columns[index], cell, line);
    });
    rows.push(row);
    lines.push(line);
  }

  const doc: Record<string, unknown> = {};
  if (comments.length) doc.$comment = comments;
  doc.schema = SCHEMA;
  const name = (fields.get("label") as string | undefined) || label;
  fields.delete("label");
  if (!name) {
    throw new DatasetError("the file has no label: add a '# label: <name>' line above " +
      "the column names.");
  }
  doc.label = name;
  for (const key of ["rank", "group_rank", "clade_extinct"]) {
    if (fields.has(key)) {
      doc[key] = fields.get(key);
      fields.delete(key);
    }
  }
  if (fields.size) {
    doc.source = Object.fromEntries(
      [...fields].map(([key, value]) => [key.slice("source.".length), value]));
  }
  doc.unit = CSV_UNITS[unit];
  doc.intervals = rows;
  return { doc, lines };
}

/**
 * Translate a CSV into the interchange document, without validating it. As
 * `card.ranges.csv_document`, whose docstring describes the layout.
 *
 * @param label The dataset's label when the file has no `# label:` line --
 *   the upload control passes the file name.
 */
export function csvDocument(text: string, label: string | null = null): Record<string, unknown> {
  return csvParse(text, label).doc;
}

/**
 * Read a CSV dataset: `csvDocument`, then `parseDataset`. A row error names
 * the file's line, not the `intervals[i]` index, which means nothing to
 * someone holding a CSV.
 */
export function parseCsv(text: string, label: string | null = null): IntervalDataset {
  const { doc, lines } = csvParse(text, label);
  try {
    return parseDataset(doc);
  } catch (err) {
    if (!(err instanceof DatasetError)) throw err;
    const match = CSV_ROW_INDEX.exec(err.message);
    if (!match) throw err;
    throw new DatasetError(
      `line ${lines[Number(match[1])]}${err.message.slice(match[0].length)}`);
  }
}

/** File types the upload control offers. */
export const DATASET_FILE_TYPES = ".csv,.json,text/csv,application/json";

/**
 * Read a dataset file of either kind, by its name: the one path every dataset
 * takes into the app, bundled or uploaded (plan §1). A name ending `.json`
 * or `.csv` decides; otherwise a file starting `{` is JSON. A CSV with no
 * `# label:` line is labelled by the file's name.
 */
export function parseDatasetFile(name: string, text: string): IntervalDataset {
  const base = name.split(/[\\/]/).pop() ?? name;
  const dot = base.lastIndexOf(".");
  const ext = dot > 0 ? base.slice(dot + 1).toLowerCase() : "";
  const stem = dot > 0 ? base.slice(0, dot) : base;
  const json = ext === "json" || (ext !== "csv" && text.replace(/^﻿/, "").trimStart().startsWith("{"));
  if (!json) return parseCsv(text, stem || null);
  let doc: unknown;
  try {
    doc = JSON.parse(text.replace(/^﻿/, ""));
  } catch (err) {
    // The name is the caller's to show: the upload control already says
    // which file it could not read.
    throw new DatasetError(`not valid JSON (${err instanceof Error ? err.message : String(err)}).`);
  }
  return parseDataset(doc);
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
