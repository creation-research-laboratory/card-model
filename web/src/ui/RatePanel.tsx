/**
 * Origination and extinction in bins fixed to the Flood: plan §2.5's
 * statistic, stated carefully (§5.3).
 *
 * The aggregate rate in the table above divides one count by the whole
 * post-Flood period, whose ends the chronology fixes, so it barely moves.
 * What a calibration moves is *where* in time the ranges fall, and that is
 * what this panel shows:
 *
 * - the in-Flood fraction first, as the headline, because it is the number
 *   that moves most;
 * - one chart per phase. Inside the Flood the bins are days after its onset
 *   and the rates are per day; after it, years after its end and per year.
 *   Never one axis, and never converted: 1,313 ammonoid genera in days 30-60
 *   is 43.8 a day, and as a yearly rate it would be a number quoted without
 *   its denominator;
 * - extinctions only where turnover is resolved. Where most ranges are
 *   shorter than their bin, first and last appearances land in the same bin
 *   and the two counts coincide by construction (1,313 against 1,314), so a
 *   second bar would invite a comparison that means nothing;
 * - the peak bin, and the §7 caveats.
 *
 * Power-user mode drops the caveats and notes as well as the explanation. The
 * ≈ marks stay, and say why on hover; so does a download error; and the CSV
 * keeps every caveat in its header, since the file travels without the page.
 *
 * The bins come from the mapping the chart already has -- `card.ranges.
 * rate_bins`, or its port in `ranges.ts` for the precomputed source -- so the
 * panel asks nothing new of the model. Only the download needs the live one.
 */

import { useCallback, useId, useState } from "react";

import { saveCsv } from "./CsvDownload.js";
import { usePowerUser } from "./preferences.js";
import { count, pluralRank, sig3, trim } from "../charts/format.js";
import { linearTicks } from "../charts/axes.js";
import { DAYS_PER_YEAR } from "../model/ranges.js";
import type {
  Calibration, IntervalDataset, MappedSeries, RangePolicy, RangesCsvTable, RateBin, RatePhase,
} from "../model/types.js";

interface Props {
  series: MappedSeries;
  dataset: IntervalDataset;
  calibration: Calibration;
  /** Builds the CSV through the live model, booting it if necessary. */
  onDownload(table: RangesCsvTable): Promise<string>;
  /** True when downloading would start the 5.8 MB download. */
  willStartDownload: boolean;
}

const PHASES: ReadonlyArray<{
  phase: RatePhase; title: string; unit: string; axis: string; colour: string;
}> = [
  { phase: "flood", title: "Inside the Flood", unit: "day",
    axis: "Days after the Flood began", colour: "var(--phase-flood)" },
  { phase: "post_flood", title: "After the Flood", unit: "year",
    axis: "Years after the Flood ended", colour: "var(--phase-post)" },
];

const TABLES: ReadonlyArray<{ key: RangesCsvTable; label: string }> = [
  { key: "bins", label: "Rate bins" },
  { key: "ranges", label: "Every range" },
];

/** "0–1", "240–365", "2,000–4,399": a bin's edges, as its label. */
export function binLabel(bin: RateBin): string {
  const edge = (v: number) => count(Number.isInteger(v) ? v : Math.round(v));
  return `${edge(bin.lo)}–${edge(bin.hi)}`;
}

/** Where a bin is, in words: "days 30–60 of the Flood", "100–500 years after it". */
export function binPlace(bin: RateBin): string {
  return bin.phase === "flood"
    ? `days ${binLabel(bin)} of the Flood`
    : `${binLabel(bin)} years after the Flood`;
}

/**
 * A median range length, given in the bin's own unit: hours under a day,
 * days under a year. A range originating inside the Flood can run centuries
 * past it, and "109,444 days" is accurate and unreadable. A length is not a
 * rate, so stating it in years annualises nothing.
 */
function duration(value: number, phase: RatePhase): string {
  if (value === 0) return "no measurable length";
  const years = phase === "post_flood" ? value : value / DAYS_PER_YEAR;
  if (years >= 1) return `${sig3(years)} years`;
  return value < 1 && phase === "flood" ? `${sig3(value * 24)} hours`
    : phase === "flood" ? `${sig3(value)} days` : `${sig3(value * DAYS_PER_YEAR)} days`;
}

/** A share as a whole percentage that never rounds a nonzero part to 0 or 100. */
export function percent(part: number, whole: number): string {
  if (whole === 0 || part === 0) return "0%";
  if (part === whole) return "100%";
  const p = (100 * part) / whole;
  return p < 1 ? "<1%" : p > 99 ? ">99%" : `${Math.round(p)}%`;
}

/** The bin with the highest origination rate in a phase, or null if none originate. */
export function peakBin(bins: readonly RateBin[]): RateBin | null {
  let peak: RateBin | null = null;
  for (const b of bins) {
    if (b.originations > 0 && (!peak || b.originationRate > peak.originationRate)) peak = b;
  }
  return peak;
}

/** A filename that says what was mapped, under what. */
function filenameFor(
  calibration: Calibration, dataset: IntervalDataset, policy: RangePolicy, table: RangesCsvTable,
): string {
  const { chronology, boundary } = calibration.request;
  const clade = dataset.label.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "dataset";
  const custom = calibration.presetKey ? "" : "-custom";
  return `card-ranges-${clade}-${chronology}-${boundary}${custom}-${policy}-${table}.csv`;
}

export function RatePanel({ series, dataset, calibration, onDownload, willStartDownload }: Props) {
  const powerUser = usePowerUser();
  const headingId = useId();
  const { window: win, bins } = series;
  const total = win.outOfRange + win.preFlood + win.inFlood + win.postFlood;
  const noun = pluralRank(dataset.rank, total);
  const one = pluralRank(dataset.rank, 1);
  const many = pluralRank(dataset.rank, 2);

  const floodEndAge = calibration.chronology.ageOfEarth - calibration.chronology.floodEndDate;
  const onEnd = series.intervals.filter((m) => m.inRange && m.fadTrueAge === floodEndAge).length;

  const charts = PHASES.map((p) => ({ ...p, bins: bins.filter((b) => b.phase === p.phase) }))
    .filter((p) => p.bins.length > 0);
  const unresolved = charts.flatMap((c) => c.bins.filter((b) => !b.turnoverResolved));
  const notSpecies = dataset.rank !== "species";

  return (
    <figure className="chart rate-panel" aria-labelledby={headingId}>
      <figcaption>
        <h3 id={headingId}>When {dataset.label} {many} appear and disappear</h3>
        {powerUser ? null : (
          <p>
            First and last appearances counted in bins fixed to the Flood: days
            after it began inside it, years after it ended beyond it. The bins
            are the same under every calibration of a chronology, so these
            curves can be laid side by side between presets, which the rate in
            the table above, pinned by the ends of the post-Flood period,
            cannot show.
          </p>
        )}
      </figcaption>

      <p className="rate-headline">
        <strong className="rate-hero">{percent(win.inFlood, total)}</strong>{" "}
        <span>
          of {count(total)} {noun} first appear inside the Flood year
          {": "}{count(win.inFlood)} inside it, {count(win.postFlood)} after it
          {win.preFlood ? <>, {count(win.preFlood)} before it</> : null}
          {win.outOfRange ? <>, {count(win.outOfRange)} earlier than this calibration reaches</> : null}.
        </span>
      </p>

      {charts.map((c) => (
        <PhaseChart key={c.phase} {...c} one={one} many={many} />
      ))}

      {!powerUser && unresolved.length > 0 ? (
        <p className="notice rate-warning">
          <strong>
            Turnover is unresolved in {unresolved.length === 1
              ? binPlace(unresolved[0]) : `${count(unresolved.length)} bins`} (≈).
          </strong>{" "}
          Most {many} originating there last less than the bin itself, so their
          first and last appearances land in the same bin and the two counts
          coincide by construction. Those bins show first appearances alone: the
          difference between the counts would mean nothing.
        </p>
      ) : null}
      {!powerUser && onEnd > 0 ? (
        <p className="notice rate-warning">
          <strong>{count(onEnd)} first appearances sit exactly on the Flood&rsquo;s end,</strong>{" "}
          which is a calibration anchor: their oldest possible first appearance
          is the stratigraphic boundary this calibration places there. They count
          as after the Flood, and in the first post-Flood bin they are one shared
          edge, not {count(onEnd)} separate events.
        </p>
      ) : null}
      {!powerUser && !series.exact ? (
        <p className="notice">
          Counted from interpolated positions, so a range within hours of a bin
          edge can land in its neighbour. The download uses the full model.
        </p>
      ) : null}

      {powerUser ? null : (
        <p className="rate-caveat">
          First and last appearances under an assumed calibration, not measured
          speciation or extinction rates. The model was fitted to radiometric
          pairs and the ranges mapped through it, so they are not evidence for it.
          Bracket edges are stratigraphic boundaries, not dates: a tall bar can be
          one shared edge rather than a pulse, and whether the clustering exceeds
          what the calibration&rsquo;s own compression produces needs a null model
          this does not have.
          {notSpecies ? <> This counts {dataset.rank ? many : "rows of unstated rank"}, not species.</> : null}
        </p>
      )}

      <BinTable bins={bins} many={many} />

      <RangesDownload
        calibration={calibration}
        dataset={dataset}
        policy={series.policy}
        onDownload={onDownload}
        willStartDownload={willStartDownload}
      />
    </figure>
  );
}

// --------------------------------------------------------------------- chart

const WIDTH = 720;
const HEIGHT = 196;
const MARGIN = { top: 24, right: 12, bottom: 42, left: 58 };
const MAX_BAR = 26;
const MIN_BAR = 1.5;

/** A bar with its data end rounded and its baseline square. */
function barPath(x: number, base: number, w: number, h: number): string {
  const r = Math.min(4, w / 2, h);
  const top = base - h;
  return `M${x},${base}V${top + r}Q${x},${top} ${x + r},${top}` +
    `H${x + w - r}Q${x + w},${top} ${x + w},${top + r}V${base}Z`;
}

function PhaseChart({ phase, title, unit, axis, colour, bins, one, many }: {
  phase: RatePhase; title: string; unit: string; axis: string; colour: string;
  bins: readonly RateBin[]; one: string; many: string;
}) {
  const shown = (b: RateBin) => b.turnoverResolved;
  const anything = bins.some((b) => b.originations > 0 || b.extinctions > 0);
  const peak = peakBin(bins);

  if (!anything) {
    return (
      <section className="rate-phase" data-phase={phase}>
        <h4>{title}</h4>
        <p className="rate-empty">
          No {one} first or last appears {phase === "flood" ? "inside the Flood" : "after the Flood"}{" "}
          under this calibration.
        </p>
      </section>
    );
  }

  const innerW = WIDTH - MARGIN.left - MARGIN.right;
  const innerH = HEIGHT - MARGIN.top - MARGIN.bottom;
  const yMax = Math.max(...bins.map((b) =>
    Math.max(b.originationRate, shown(b) ? b.extinctionRate : 0)));
  const ticks = linearTicks(0, yMax, 4);
  const top = Math.max(yMax, ticks[ticks.length - 1]);
  const y = (v: number) => innerH - (v / top) * innerH;
  const slot = innerW / bins.length;
  const barW = Math.min(MAX_BAR, (slot - 12) / 2);

  return (
    <section className="rate-phase" data-phase={phase}>
      <h4>
        {title}, per {unit}
        <span className="rate-key" aria-hidden="true">
          <span className="rate-swatch" style={{ background: colour }} /> first appearances
          <span className="rate-swatch hollow" style={{ borderColor: colour, color: colour }} /> last
          appearances
        </span>
      </h4>
      {peak ? (
        <p className="rate-peak">
          Peak: <strong>{sig3(peak.originationRate)} {many} a {unit}</strong>,{" "}
          {binPlace(peak)} ({count(peak.originations)}{" "}
          {peak.originations === 1 ? one : many}).
        </p>
      ) : null}
      <div className="chart-wrap">
        <svg
          className="chart-svg"
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          role="img"
          aria-label={
            `${title}: first appearances per ${unit} in ${bins.length} bins` +
            (peak ? `, peaking at ${sig3(peak.originationRate)} in ${binPlace(peak)}.` : ".")
          }
        >
          <g transform={`translate(${MARGIN.left},${MARGIN.top})`}>
            {ticks.map((t) => (
              <g key={t}>
                <line className="grid-line" x1={0} x2={innerW} y1={y(t)} y2={y(t)} />
                <text className="axis-label" x={-8} y={y(t)} dy="0.32em" textAnchor="end">
                  {trim(t, 3)}
                </text>
              </g>
            ))}
            {bins.map((b, i) => {
              const cx = i * slot + slot / 2;
              // A nonzero count is never drawn as nothing: one origination in
              // 2,400 years is still one.
              const height = (v: number) => (v > 0 ? Math.max(MIN_BAR, innerH - y(v)) : 0);
              const oh = height(b.originationRate);
              const eh = height(b.extinctionRate);
              const isPeak = b === peak;
              return (
                <g key={b.lo} className="rate-bin" data-resolved={b.turnoverResolved}>
                  {oh > 0 ? (
                    <path className="rate-bar origination" d={barPath(cx - barW - 1, innerH, barW, oh)}
                          fill={colour} />
                  ) : null}
                  {shown(b) && eh > 0 ? (
                    <path className="rate-bar extinction" d={barPath(cx + 1, innerH, barW, eh)}
                          fill={colour} fillOpacity={0.28} stroke={colour} strokeWidth={1.25} />
                  ) : null}
                  {!shown(b) ? (
                    <text className="rate-unresolved" x={cx + 1 + barW / 2} y={innerH - 4}
                          textAnchor="middle">≈</text>
                  ) : null}
                  {isPeak ? (
                    <text className="rate-peak-label" x={cx - barW / 2 - 1} y={innerH - oh - 6}
                          textAnchor="middle">
                      {sig3(b.originationRate)}
                    </text>
                  ) : null}
                  <text className="axis-label" x={cx} y={innerH + 16} textAnchor="middle">
                    {binLabel(b)}
                  </text>
                  {/* Hit target: the whole slot, not the thin bar. */}
                  <rect x={i * slot} y={0} width={slot} height={innerH + 22} fill="transparent">
                    <title>{binTitle(b, unit, one, many)}</title>
                  </rect>
                </g>
              );
            })}
            <line className="axis-line" x1={0} x2={innerW} y1={innerH} y2={innerH} />
            <text className="axis-title" x={innerW / 2} y={innerH + 36} textAnchor="middle">
              {axis}
            </text>
          </g>
        </svg>
      </div>
    </section>
  );
}

function binTitle(b: RateBin, unit: string, one: string, many: string): string {
  const n = (k: number) => `${count(k)} ${k === 1 ? one : many}`;
  const place = binPlace(b);
  const lines = [
    `${place[0].toUpperCase()}${place.slice(1)}:`,
    `${n(b.originations)} first appear (${sig3(b.originationRate)} a ${unit})`,
    `${count(b.extinctions)} last appear (${sig3(b.extinctionRate)} a ${unit})`,
    `${count(b.standingDiversity)} present`,
  ];
  if (b.medianDuration !== null) {
    lines.push(`median range of those first appearing: ${duration(b.medianDuration, b.phase)}` +
      (b.turnoverResolved ? "" : ", shorter than the bin, so turnover is unresolved"));
  }
  return lines.join("\n");
}

// --------------------------------------------------------------------- table

function BinTable({ bins, many }: { bins: readonly RateBin[]; many: string }) {
  return (
    <details className="table-view">
      <summary>Data table ({count(bins.length)} bins)</summary>
      <div className="scroll-x">
        <table className="data-table">
          <caption className="visually-hidden">
            First and last appearances of {many} in each bin, with rates per day
            inside the Flood and per year after it.
          </caption>
          <thead>
            <tr>
              <th scope="col">Bin</th>
              <th scope="col">First appear</th>
              <th scope="col">Last appear</th>
              <th scope="col">First, rate</th>
              <th scope="col">Last, rate</th>
              <th scope="col">Present</th>
              <th scope="col">Median range</th>
              <th scope="col">Turnover</th>
            </tr>
          </thead>
          <tbody>
            {bins.map((b) => {
              const unit = b.phase === "flood" ? "day" : "yr";
              return (
                <tr key={`${b.phase}:${b.lo}`}>
                  <th scope="row">{binPlace(b)}</th>
                  <td>{count(b.originations)}</td>
                  <td>{count(b.extinctions)}</td>
                  <td>{sig3(b.originationRate)} /{unit}</td>
                  <td>{sig3(b.extinctionRate)} /{unit}</td>
                  <td>{count(b.standingDiversity)}</td>
                  <td>{b.medianDuration === null ? "—" : duration(b.medianDuration, b.phase)}</td>
                  <td>{b.turnoverResolved ? "resolved" : "unresolved"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}

// ------------------------------------------------------------------ download

function RangesDownload({ calibration, dataset, policy, onDownload, willStartDownload }: {
  calibration: Calibration; dataset: IntervalDataset; policy: RangePolicy;
  onDownload(table: RangesCsvTable): Promise<string>; willStartDownload: boolean;
}) {
  const powerUser = usePowerUser();
  const [table, setTable] = useState<RangesCsvTable>("bins");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      saveCsv(await onDownload(table), filenameFor(calibration, dataset, policy, table));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  }, [onDownload, table, calibration, dataset, policy]);

  return (
    <div className="rate-download">
      <label className="field">
        <span>Download</span>
        <select value={table} disabled={busy} onChange={(e) => setTable(e.target.value as RangesCsvTable)}>
          {TABLES.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <button type="button" className="action compact" onClick={() => void run()} disabled={busy}>
        {busy ? "Preparing…" : "Download CSV"}
      </button>
      {error ? (
        <p className="notice" role="alert">
          <strong>Could not build the file.</strong> <span className="converter-error">{error}</span>
        </p>
      ) : null}
      {powerUser ? null : (
        <p className="param-help">
          The bins, or every range with its young-earth dates, under the full
          model, with a header recording the calibration, the range policy and
          these caveats. Identical to what <code>card ranges</code> writes.
          {willStartDownload ? <> Needs the full model: a <strong>5.8&nbsp;MB download</strong>, once.</> : null}
        </p>
      )}
    </div>
  );
}
