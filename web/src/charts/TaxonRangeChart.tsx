/**
 * Fossil ranges in young-earth time.
 *
 * One row per group (a family, an order), expanding to one row per taxon: a
 * bar from first appearance to last, whiskers for the brackets each is known
 * to, a point where the two are the same instant. A sibling of the geologic
 * column, and read the same way -- past on the left, present on the right.
 *
 * What is new is the axis. The data rarely fits one: Testudines at K/Pg
 * originates across two hundred days of the Flood and four thousand years
 * after it, so when ranges sit on both sides the chart splits into two
 * panels sharing the rows, the Flood in days and the era after it in years,
 * broken at the Flood's end. `card.ranges.window_for` decides that, and
 * `rangeLayout.ts` turns it into pixels.
 *
 * Colour encodes one thing: whether a range begins inside the Flood or after
 * it, which is the quantity that moves with the calibration. Groups are the
 * row labels, not hues -- Testudines has 47 families.
 */

import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";

import { groupMarkers, labelForGroup, markersFor, type Marker } from "./breakpoints.js";
import { formatAge, formatDuration, formatMultiplier, pluralRank } from "./format.js";
import {
  buildAxis, describeAge, diversityBars, EXPANSION_STEP, initiallyExpanded,
  layoutRows, phaseOf, summarizeGroups, tickLabel,
  type GroupSummary, type Panel, type Phase, type Row,
} from "./rangeLayout.js";
import { PRECOMPUTED_RANGE_ACCURACY, windowFor } from "../model/ranges.js";
import type {
  AxisScale, Calibration, IntervalDataset, MappedInterval, MappedSeries,
  RangeWindow, WindowExtent,
} from "../model/types.js";
import { usePowerUser } from "../ui/preferences.js";

interface Props {
  series: MappedSeries;
  dataset: IntervalDataset;
  calibration: Calibration;
  /** Rendered in the caption above the chart's own controls: the dataset choice. */
  picker?: ReactNode;
  /** Rendered after `picker`, before the chart's own controls: the clade rates. */
  summary?: ReactNode;
  /**
   * Names the dataset. When it changes the view starts afresh -- extent,
   * scales, which groups are open -- as for a new chart. It is a prop rather
   * than a React `key` because a remount would also replace `picker`, taking
   * keyboard focus off the select the reader just used.
   */
  resetKey?: string;
  width?: number;
}

const MARGIN = { top: 4, right: 16, bottom: 40, left: 178 };
const BAND_TOP = 0;
const BAND_HEIGHT = 34;
const MARK_PRIMARY = BAND_TOP + BAND_HEIGHT + 16;
const MARK_SECONDARY = MARK_PRIMARY + 12;
const ROWS_TOP = MARK_SECONDARY + 12;
const GROUP_HEIGHT = 22;
const MEMBER_HEIGHT = 16;
const POINT_RADIUS = 4;
/** 11px sans, averaged; used only to decide whether labels clash. */
const CHAR_PX = 5.7;
const LABEL_CHARS = 28;

const PHASE_COLOUR: Record<Phase, string> = {
  flood: "var(--phase-flood)",
  post_flood: "var(--phase-post)",
  pre_flood: "var(--phase-pre)",
  out_of_range: "var(--phase-pre)",
};

const EXTENTS: ReadonlyArray<{ key: WindowExtent; label: string }> = [
  { key: "data", label: "Where the data is" },
  { key: "flood", label: "The Flood year" },
  { key: "full", label: "Full timeline" },
];

const plural = pluralRank;

function clip(label: string, chars = LABEL_CHARS): string {
  return label.length > chars ? `${label.slice(0, chars - 1)}…` : label;
}

const count = (n: number) => n.toLocaleString("en-US");

function rowKey(row: Row): string {
  return row.kind === "member" ? `m:${row.index}`
    : row.kind === "group" ? `g:${row.group.key}` : `more:${row.groupKey}`;
}

function heightOf(row: Row): number {
  return row.kind === "group" ? GROUP_HEIGHT : MEMBER_HEIGHT;
}

export function TaxonRangeChart({
  series, dataset, calibration, picker, summary, resetKey, width = 720,
}: Props) {
  const powerUser = usePowerUser();
  const chronology = calibration.chronology;
  const innerW = width - MARGIN.left - MARGIN.right;
  const digits = series.exact ? 5 : 3;

  const [extent, setExtent] = useState<WindowExtent>(series.window.extent);
  // Null keeps the window's suggestion; a click overrides it for that panel.
  const [floodScale, setFloodScale] = useState<AxisScale | null>(null);
  const [postScale, setPostScale] = useState<AxisScale | null>(null);
  const [hover, setHover] = useState<
    { kind: "row"; row: Row } | { kind: "marker"; key: string } | null
  >(null);

  const groups = useMemo(
    () => summarizeGroups(series.intervals, chronology,
      dataset.groupRank ? `no ${dataset.groupRank}` : "ungrouped"),
    [series.intervals, chronology, dataset.groupRank],
  );
  const [expanded, setExpanded] = useState<Set<string>>(
    () => initiallyExpanded(groups, series.intervals.length));
  const [shown, setShown] = useState<Map<string, number>>(() => new Map());
  // React's pattern for state that follows a prop: reset during render, which
  // re-renders at once, before anything stale reaches the screen.
  const [viewFor, setViewFor] = useState(resetKey);
  if (viewFor !== resetKey) {
    setViewFor(resetKey);
    setExtent(series.window.extent);
    setFloodScale(null);
    setPostScale(null);
    setHover(null);
    setExpanded(initiallyExpanded(groups, series.intervals.length));
    setShown(new Map());
  }

  // The source answered for the data extent; the others are the same ranges
  // windowed differently, which the port does without another round trip.
  const windowed = useMemo((): { window: RangeWindow | null; error: string | null } => {
    if (extent === series.window.extent) return { window: series.window, error: null };
    try {
      return { window: windowFor(series.intervals, chronology, extent), error: null };
    } catch (caught) {
      return { window: null, error: caught instanceof Error ? caught.message : String(caught) };
    }
  }, [series, chronology, extent]);
  const win = windowed.window;

  const axis = useMemo(
    () => win && buildAxis(win, chronology, innerW, floodScale, postScale),
    [win, chronology, innerW, floodScale, postScale],
  );
  // One toggle per panel: in a split layout the two often want different
  // scales (Ammonoidea at K/Pg: log days, linear years).
  const scaleControls = (axis?.panels ?? [])
    .filter((p) => p.kind !== "full")
    .map((p) => ({
      kind: p.kind,
      scale: p.scale,
      label: p.kind === "flood" ? "Flood axis" : "Post-Flood axis",
      set: p.kind === "flood" ? setFloodScale : setPostScale,
    }));

  const rows = useMemo(() => layoutRows(groups, expanded, shown), [groups, expanded, shown]);
  const offsets = useMemo(() => {
    let y = ROWS_TOP;
    return rows.map((r) => {
      const top = y;
      y += heightOf(r);
      return top;
    });
  }, [rows]);
  const rowsBottom = rows.length
    ? offsets[offsets.length - 1] + heightOf(rows[rows.length - 1]) : ROWS_TOP;
  const height = rowsBottom + MARGIN.top + MARGIN.bottom;

  const bars = useMemo(
    () => (axis ? diversityBars(series.bins, chronology, axis) : []),
    [axis, series.bins, chronology],
  );
  const peak = Math.max(1, ...bars.map((b) => b.bin.standingDiversity));

  const markerGroups = useMemo(() => {
    if (!axis) return [];
    const visible = markersFor(calibration)
      .filter((m) => axis.place(m.trueAge).clipped === 0)
      // As in the geologic column: on the full timeline the Flood is a third
      // of a pixel, and its day marks would only add names to its label.
      .filter((m) => axis.panels[0].kind !== "full" || m.kind !== "reference");
    return groupMarkers(visible, (age) => axis.place(age).px);
  }, [axis, calibration]);

  // One tier of marker labels: a label that would collide keeps its line and
  // its hover detail but drops its text.
  const markerLabels = useMemo(() => {
    let rightEdge = -Infinity;
    return markerGroups.map((group) => {
      const names = labelForGroup(group.markers);
      const mid = (group.from + group.to) / 2;
      const anchor: "start" | "end" | "middle" =
        mid > innerW - 40 ? "end" : mid < 40 ? "start" : "middle";
      const w = Math.max(names.primary.length, names.secondary?.length ?? 0) * CHAR_PX;
      const left = anchor === "start" ? mid : anchor === "end" ? mid - w : mid - w / 2;
      const fits = left > rightEdge + 6;
      if (fits) rightEdge = left + w;
      return { group, names, mid, anchor, fits, key: group.markers.map((m) => m.key).join("+") };
    });
  }, [markerGroups, innerW]);

  const toggle = (key: string) => setExpanded((open) => {
    const next = new Set(open);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    return next;
  });
  const showMore = (key: string) => setShown((m) =>
    new Map(m).set(key, (m.get(key) ?? EXPANSION_STEP) + EXPANSION_STEP));
  const onKey = (action: () => void) => (e: KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      action();
    }
  };

  const hidden = win ? series.intervals.length - win.visible : 0;
  const phases = (["flood", "post_flood", "pre_flood"] as const)
    .filter((p) => groups.some((g) => g.counts[p] > 0));
  const anyPoints = series.intervals.some((m) => m.zeroLength && m.inRange);
  // A file with no group column is one "ungrouped" row, already open.
  const grouped = series.intervals.some((m) => m.group !== null);
  const total = series.intervals.length;
  const noun = plural(dataset.rank, total);

  return (
    <figure className="chart">
      <figcaption>
        <h3>{dataset.label} in young-earth time</h3>
        {powerUser ? null : (
          <p>
            Each {plural(dataset.rank, 1)} from its first appearance to its last,
            converted through this calibration
            {!grouped ? ". "
              : dataset.groupRank ? <> and grouped by {dataset.groupRank}. </> : " and grouped. "}
            {grouped ? "Click a group to list its members. " : null}
            Colour says whether a range begins inside the Flood or after it.
          </p>
        )}
        {picker}
        {summary}
        <div className="range-controls">
          <div className="segmented" role="group" aria-label="Fossil chart time range">
            {EXTENTS.map(({ key, label }) => (
              <button key={key} type="button" aria-pressed={extent === key}
                      className={extent === key ? "on" : ""}
                      onClick={() => setExtent(key)}>
                {label}
              </button>
            ))}
          </div>
          {scaleControls.map(({ kind, scale, label, set }) => (
            <span key={kind} className="scale-control">
              {scaleControls.length > 1 || !powerUser ? (
                <span className="scale-control-label" aria-hidden="true">{label}</span>
              ) : null}
              <span className="segmented" role="group" aria-label={`${label} scale`}>
                {(["linear", "log"] as const).map((s) => (
                  <button key={s} type="button" aria-pressed={scale === s}
                          className={scale === s ? "on" : ""}
                          onClick={() => set(s)}>
                    {s === "linear" ? "Linear" : "Log"}
                  </button>
                ))}
              </span>
            </span>
          ))}
        </div>
        <div className="legend" aria-label="Colour key">
          {phases.map((p) => (
            <span key={p} className="legend-item">
              <span className="legend-swatch" style={{ background: PHASE_COLOUR[p] }}
                    aria-hidden="true" />
              {p === "flood" ? "begins in the Flood"
                : p === "post_flood" ? "begins after the Flood" : "begins before the Flood"}
            </span>
          ))}
          {anyPoints ? (
            <span className="legend-item">
              <span className="legend-point" aria-hidden="true" />
              one interval: no measurable duration
            </span>
          ) : null}
        </div>
      </figcaption>

      {windowed.error ? (
        <p className="notice"><strong>Nothing to show here.</strong> {windowed.error}</p>
      ) : null}

      {axis && win ? (
        <div className="chart-wrap">
          <svg
            className="chart-svg"
            viewBox={`0 0 ${width} ${height}`}
            data-layout={win.layout}
            aria-label={
              `${dataset.label}: ${count(total)} ${noun} in ${count(groups.length)} ` +
              `groups. ${count(win.inFlood)} begin in the Flood, ` +
              `${count(win.postFlood)} after it.`
            }
          >
            <g transform={`translate(${MARGIN.left},${MARGIN.top})`}>
              {/* Standing diversity: where the compression reads as a result. */}
              <text className="axis-label" x={-10} y={BAND_TOP + BAND_HEIGHT / 2}
                    dy="0.32em" textAnchor="end" fill="var(--text-muted)">
                {powerUser ? "standing" : `${noun} present`}
              </text>
              {bars.map(({ x1, x2, bin }) => {
                const h = (bin.standingDiversity / peak) * BAND_HEIGHT;
                return (
                  <rect key={`${bin.phase}:${bin.lo}`} x={x1} width={Math.max(1, x2 - x1 - 1)}
                        y={BAND_TOP + BAND_HEIGHT - h} height={h}
                        fill="var(--text-muted)" opacity={0.35}>
                    <title>
                      {`${count(bin.standingDiversity)} present, ` +
                        (bin.phase === "flood"
                          ? `days ${bin.lo}–${bin.hi} of the Flood`
                          : `${bin.lo}–${Math.round(bin.hi)} years after it`)}
                    </title>
                  </rect>
                );
              })}
              <line className="axis-line" x1={0} x2={innerW}
                    y1={BAND_TOP + BAND_HEIGHT} y2={BAND_TOP + BAND_HEIGHT} />

              {/* Panel grids, ticks and titles. */}
              {axis.panels.map((panel) => (
                <g key={panel.kind}>
                  {panel.ticks.map((t) => {
                    const px = panel.toPx(t);
                    const anchor = px > panel.x0 + panel.width - 16 ? "end"
                      : px < panel.x0 + 16 ? "start" : "middle";
                    return (
                      <g key={t} transform={`translate(${px},0)`}>
                        <line className="grid-line" y1={ROWS_TOP - 4} y2={rowsBottom} />
                        <text className="axis-label" y={rowsBottom + 14} textAnchor={anchor}>
                          {tickLabel(panel, t)}
                        </text>
                      </g>
                    );
                  })}
                  <AxisTitle panel={panel} y={rowsBottom + 32} />
                </g>
              ))}

              {axis.gap ? (
                // The break: the Flood's last day and the first year after it
                // are the same instant, drawn at two scales.
                <g aria-hidden="true">
                  <rect x={axis.gap[0]} width={axis.gap[1] - axis.gap[0]}
                        y={BAND_TOP} height={rowsBottom - BAND_TOP}
                        fill="var(--surface-2)" />
                  {[BAND_TOP + BAND_HEIGHT, rowsBottom].map((y) => (
                    <path key={y} className="axis-break"
                          d={`M${axis.gap![0] + 3},${y + 5} l6,-10 M${axis.gap![0] + 9},${y + 5} l6,-10`} />
                  ))}
                </g>
              ) : null}

              {/* Markers: where the model changes, where it was pinned. */}
              {markerLabels.map(({ group, names, mid, anchor, fits, key }) => {
                const isRate = group.markers.some((m) => m.kind === "rate");
                const isReference = group.markers.every((m) => m.kind === "reference");
                const dash = isRate ? undefined : isReference ? "1 3" : "4 3";
                const stroke = isRate ? "var(--marker)"
                  : isReference ? "var(--text-secondary)" : "var(--text-muted)";
                const open = hover?.kind === "marker" && hover.key === key;
                return (
                  <g key={key} style={{ cursor: "help" }}
                     onPointerEnter={() => setHover({ kind: "marker", key })}
                     onPointerLeave={() => setHover(null)}>
                    <rect x={mid - 6} y={MARK_PRIMARY - 12} width={12}
                          height={ROWS_TOP - MARK_PRIMARY + 12} fill="transparent" />
                    <line x1={mid} x2={mid} y1={BAND_TOP} y2={rowsBottom}
                          stroke={stroke} strokeDasharray={dash}
                          opacity={open ? 1 : 0.7} />
                    {fits ? (
                      <>
                        <text className="axis-label" x={mid} y={MARK_PRIMARY}
                              textAnchor={anchor} fill="var(--text-secondary)">
                          {names.primary}
                        </text>
                        {names.secondary ? (
                          <text className="axis-label" x={mid} y={MARK_SECONDARY}
                                textAnchor={anchor}
                                fill={names.displaced ? "var(--warn)" : "var(--text-muted)"}>
                            {names.secondary}{names.displaced ? " (moved)" : null}
                          </text>
                        ) : null}
                      </>
                    ) : null}
                  </g>
                );
              })}

              {rows.map((row, i) => (
                <RangeRow
                  key={rowKey(row)}
                  row={row} y={offsets[i]} innerW={innerW}
                  intervals={series.intervals} axis={axis} calibration={calibration}
                  rank={dataset.rank}
                  hovered={hover?.kind === "row" && hover.row === row}
                  onHover={(on) => setHover(on ? { kind: "row", row } : null)}
                  onToggle={() => row.kind === "group" && toggle(row.group.key)}
                  onMore={() => row.kind === "more" && showMore(row.groupKey)}
                  onKey={onKey}
                />
              ))}
            </g>
          </svg>
        </div>
      ) : null}

      {/* Reserved height, so hovering does not reflow the page. */}
      <div className="marker-detail range-detail" aria-live="polite">
        <Detail hover={hover} rows={rows} markerGroups={markerGroups} series={series}
                calibration={calibration} rank={dataset.rank} digits={digits} />
      </div>

      {!powerUser && win && win.outOfRange > 0 ? (
        <p className="notice" style={{ marginTop: ".6rem" }}>
          <strong>
            {count(win.outOfRange)} of {count(total)} {noun} first appear earlier
            than this calibration reaches
          </strong>{" "}
          (older than {formatAge(calibration.maxSecularAge)}), so they have no
          young-earth date. They are listed in their groups, not drawn.
        </p>
      ) : null}
      {!powerUser && win && hidden > 0 ? (
        <p className="notice" style={{ marginTop: ".6rem" }}>
          {count(hidden)} of {count(total)} {noun} fall outside this view
          {win.extent === "flood" && win.postFlood ? ", most of them after the Flood year" : ""}.
          {" "}Their rows say where they are.
        </p>
      ) : null}
      {!powerUser && !series.exact ? (
        <p className="notice" style={{ marginTop: ".6rem" }}>
          Positions are interpolated from the preset&rsquo;s table: within{" "}
          {PRECOMPUTED_RANGE_ACCURACY.floodHours} hours inside the Flood, and{" "}
          {PRECOMPUTED_RANGE_ACCURACY.postFloodPosition * 100}% after it. The
          full model gives them exactly.
        </p>
      ) : null}

      <details className="table-view">
        <summary>Data table ({count(groups.length)} groups)</summary>
        <div className="scroll-x">
          <table className="data-table">
            <caption className="visually-hidden">
              Each group&rsquo;s {noun}, by where their first appearances fall under
              this calibration.
            </caption>
            <thead>
              <tr>
                <th scope="col">{dataset.groupRank ?? "Group"}</th>
                <th scope="col">{noun}</th>
                <th scope="col">begin in the Flood</th>
                <th scope="col">after it</th>
                <th scope="col">beyond the calibration</th>
                <th scope="col">first appearance</th>
                <th scope="col">last appearance</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g) => (
                <tr key={g.key}>
                  <td>{g.label}</td>
                  <td>{count(g.members.length)}</td>
                  <td>{count(g.counts.flood)}</td>
                  <td>{count(g.counts.post_flood)}</td>
                  <td>{count(g.counts.out_of_range)}</td>
                  <td>{g.oldestFad === null ? "—" : describeAge(g.oldestFad, chronology, digits)}</td>
                  <td>{g.youngestLad === null ? "—" : describeAge(g.youngestLad, chronology, digits)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

/**
 * A panel's axis title, shortened and right-aligned when the panel is too
 * narrow for it: at the 20% floor a post-Flood panel is about a hundred
 * pixels wide.
 */
function AxisTitle({ panel, y }: { panel: Panel; y: number }) {
  const long = panel.kind === "flood" ? "Days after the Flood began"
    : panel.kind === "post_flood" ? "Years after the Flood ended"
      : "True age (years before present)";
  const short = panel.kind === "flood" ? "Flood, days"
    : panel.kind === "post_flood" ? "After, years" : long;
  const suffix = panel.scale === "log" ? " (log)" : "";
  const text = (long + suffix).length * CHAR_PX < panel.width ? long + suffix : short + suffix;
  const wide = text.length * CHAR_PX < panel.width;
  return (
    <text className="axis-title" y={y}
          x={wide ? panel.x0 + panel.width / 2 : panel.x0 + panel.width}
          textAnchor={wide ? "middle" : "end"}>
      {text}
    </text>
  );
}

// ---------------------------------------------------------------------- rows

interface RowProps {
  row: Row;
  y: number;
  innerW: number;
  intervals: readonly MappedInterval[];
  axis: NonNullable<ReturnType<typeof buildAxis>>;
  calibration: Calibration;
  rank: string | null;
  hovered: boolean;
  onHover(on: boolean): void;
  onToggle(): void;
  onMore(): void;
  onKey(action: () => void): (e: KeyboardEvent) => void;
}

function RangeRow(props: RowProps) {
  const { row } = props;
  if (row.kind === "group") return <GroupRow {...props} group={row.group} expanded={row.expanded} />;
  if (row.kind === "more") {
    const h = MEMBER_HEIGHT;
    const next = Math.min(EXPANSION_STEP, row.total - row.shown);
    return (
      <g transform={`translate(0,${props.y})`} role="button" tabIndex={0}
         className="range-more" onClick={props.onMore} onKeyDown={props.onKey(props.onMore)}>
        <rect x={-MARGIN.left} width={MARGIN.left + props.innerW} height={h} fill="transparent" />
        <text className="axis-label" x={4} y={h / 2} dy="0.32em">
          Show {next} more of the {count(row.total - row.shown)} not listed
        </text>
      </g>
    );
  }
  return <MemberRow {...props} m={props.intervals[row.index]} />;
}

function GroupRow({
  group, expanded, y, innerW, intervals, axis, calibration, rank, hovered,
  onHover, onToggle, onKey,
}: RowProps & { group: GroupSummary; expanded: boolean }) {
  const h = GROUP_HEIGHT;
  const mid = h / 2;
  const chronology = calibration.chronology;
  const drawn = group.oldestFad !== null && group.youngestLad !== null;
  const from = drawn ? axis.place(group.oldestFad!) : null;
  const to = drawn ? axis.place(group.youngestLad!, "flood") : null;
  const outside = from && to && (to.clipped === -1 ? "before this view"
    : from.clipped === 1 ? "after this view" : null);

  return (
    <g transform={`translate(0,${y})`} role="button" tabIndex={0}
       aria-expanded={expanded}
       aria-label={`${group.label}, ${count(group.members.length)} ${plural(rank, group.members.length)}`}
       className="range-group"
       onClick={onToggle} onKeyDown={onKey(onToggle)}
       onPointerEnter={() => onHover(true)} onPointerLeave={() => onHover(false)}>
      <rect x={-MARGIN.left} width={MARGIN.left + innerW} height={h}
            fill={hovered ? "var(--surface-2)" : "transparent"} />
      <path aria-hidden="true" fill="var(--text-secondary)"
            d={expanded
              ? `M${-MARGIN.left + 4},${mid - 3}h9l-4.5,6z`
              : `M${-MARGIN.left + 6},${mid - 4.5}v9l6,-4.5z`} />
      <text className="axis-label range-group-label" x={-10} y={mid} dy="0.32em" textAnchor="end">
        <title>{group.label}</title>
        {clip(group.label, LABEL_CHARS - 6)}
        <tspan fill="var(--text-muted)"> {count(group.members.length)}</tspan>
      </text>
      {!drawn ? (
        <text className="axis-label" x={4} y={mid} dy="0.32em" fill="var(--text-muted)">
          beyond this calibration&rsquo;s range
        </text>
      ) : outside ? (
        <text className="axis-label" x={4} y={mid} dy="0.32em" fill="var(--text-muted)">
          {outside}
        </text>
      ) : (
        <>
          <rect x={from!.px} width={Math.max(2, to!.px - from!.px)} y={mid - 3} height={6}
                rx={3} fill="var(--text-muted)" opacity={0.25} />
          {group.members.map((i) => {
            const m = intervals[i];
            if (m.fadTrueAge === null) return null;
            const at = axis.place(m.fadTrueAge);
            if (at.clipped) return null;
            return (
              <line key={i} x1={at.px} x2={at.px} y1={mid - 6} y2={mid + 6}
                    stroke={PHASE_COLOUR[phaseOf(m, chronology)]}
                    strokeWidth={1.5} opacity={0.7} />
            );
          })}
        </>
      )}
    </g>
  );
}

function MemberRow({
  m, y, innerW, axis, calibration, hovered, onHover,
}: RowProps & { m: MappedInterval }) {
  const h = MEMBER_HEIGHT;
  const mid = h / 2;
  const colour = PHASE_COLOUR[phaseOf(m, calibration.chronology)];

  let mark: ReactNode;
  if (m.fadTrueAge === null) {
    mark = (
      <text className="axis-label" x={4} y={mid} dy="0.32em" fill="var(--text-muted)">
        beyond this calibration&rsquo;s range
      </text>
    );
  } else {
    const from = axis.place(m.fadTrueAge);
    const to = axis.place(m.ladTrueAge ?? 0, "flood");
    const outside = to.clipped === -1 ? "before this view"
      : from.clipped === 1 ? "after this view" : null;
    if (outside) {
      mark = (
        <text className="axis-label" x={4} y={mid} dy="0.32em" fill="var(--text-muted)">
          {outside}
        </text>
      );
    } else if (m.zeroLength) {
      mark = (
        <circle cx={from.px} cy={mid} r={POINT_RADIUS} fill={colour}
                stroke="var(--surface-1)" strokeWidth={1.5} />
      );
    } else {
      // Whiskers: how far each appearance could move within its bracket.
      const whisker = (bracket: readonly [number | null, number | null] | null, tie: "flood" | "post_flood") => {
        if (!bracket) return null;
        const a = bracket[0] === null ? { px: 0, clipped: -1 as const } : axis.place(bracket[0], tie);
        const b = bracket[1] === null ? a : axis.place(bracket[1], tie);
        if (b.px - a.px < 3) return null;
        return (
          <path className="range-whisker"
                d={`M${a.px},${mid - 3}v6M${a.px},${mid}H${b.px}M${b.px},${mid - 3}v6`} />
        );
      };
      mark = (
        <>
          {whisker(m.fadBracketTrue, "post_flood")}
          {whisker(m.ladBracketTrue, "flood")}
          <rect x={from.px} width={Math.max(2, to.px - from.px)} y={mid - 4} height={8}
                rx={2} fill={colour} stroke="var(--surface-1)" strokeWidth={1} />
        </>
      );
    }
  }

  return (
    <g transform={`translate(0,${y})`}
       onPointerEnter={() => onHover(true)} onPointerLeave={() => onHover(false)}>
      <rect x={-MARGIN.left} width={MARGIN.left + innerW} height={h}
            fill={hovered ? "var(--surface-2)" : "transparent"} />
      <text className="axis-label range-member-label" x={-10} y={mid} dy="0.32em" textAnchor="end">
        <title>{m.label}</title>
        {clip(m.label)}
      </text>
      {mark}
    </g>
  );
}

// -------------------------------------------------------------------- detail

function Detail({
  hover, rows, markerGroups, series, calibration, rank, digits,
}: {
  hover: { kind: "row"; row: Row } | { kind: "marker"; key: string } | null;
  rows: readonly Row[];
  markerGroups: ReadonlyArray<{ markers: Marker[] }>;
  series: MappedSeries;
  calibration: Calibration;
  rank: string | null;
  digits: number;
}) {
  const chronology = calibration.chronology;
  const at = (age: number | null) => (age === null ? "beyond the calibration"
    : describeAge(age, chronology, digits));

  if (hover?.kind === "marker") {
    const group = markerGroups.find((g) => g.markers.map((m) => m.key).join("+") === hover.key);
    if (group) {
      return (
        <dl>
          {group.markers.map((m) => (
            <div key={m.key}>
              <dt className={m.kind}>
                {m.label}
                {m.boundary ? <span className="marker-contact"> — {m.boundary}</span> : null}
                <span className="marker-age"> · {at(m.trueAge)}</span>
              </dt>
              <dd>{m.detail}</dd>
            </div>
          ))}
        </dl>
      );
    }
  }

  if (hover?.kind === "row" && rows.includes(hover.row)) {
    const row = hover.row;
    if (row.kind === "group") {
      const g = row.group;
      const n = g.members.length;
      const parts = [
        g.counts.flood ? `${count(g.counts.flood)} begin in the Flood` : null,
        g.counts.post_flood ? `${count(g.counts.post_flood)} after it` : null,
        g.counts.pre_flood ? `${count(g.counts.pre_flood)} before it` : null,
        g.counts.out_of_range ? `${count(g.counts.out_of_range)} earlier than the calibration reaches` : null,
      ].filter(Boolean);
      return (
        <dl>
          <div>
            <dt>
              {g.label}
              <span className="marker-age"> · {count(n)} {plural(rank, n)}</span>
            </dt>
            <dd>
              {parts.join(", ")}.{" "}
              {g.oldestFad !== null ? <>First appearance {at(g.oldestFad)}; </> : null}
              {g.youngestLad !== null ? <>last {at(g.youngestLad)}. </> : null}
              {row.expanded ? "Click to collapse." : "Click to list them."}
            </dd>
          </div>
        </dl>
      );
    }
    if (row.kind === "member") {
      const m = series.intervals[row.index];
      return (
        <dl>
          <div>
            <dt>
              <i>{m.label}</i>
              {m.group ? <span className="marker-contact"> — {m.group}</span> : null}
              {m.occurrences ? (
                <span className="marker-age">
                  {" "}· {count(m.occurrences)} occurrence{m.occurrences === 1 ? "" : "s"}
                </span>
              ) : null}
            </dt>
            <dd>
              {m.zeroLength ? (
                <>
                  Known from a single interval, so its first and last appearance
                  are one instant: {formatAge(m.fadSecularAge)} secular,{" "}
                  {at(m.fadTrueAge)}.
                </>
              ) : (
                <>
                  First appears at {formatAge(m.fadSecularAge)} secular,{" "}
                  {at(m.fadTrueAge)}.{" "}
                  {m.extant ? "Still living." : (
                    <>Last appears at {formatAge(m.ladSecularAge)} secular, {at(m.ladTrueAge)}.</>
                  )}
                  {m.durationTrue !== null
                    ? ` It lasts ${formatDuration(m.durationTrue)}` +
                      (m.acceleration ? `, ${formatMultiplier(m.acceleration)} secular years per year.` : ".")
                    : null}
                </>
              )}
            </dd>
          </div>
        </dl>
      );
    }
  }

  return (
    <p>
      <span className="marker-key rate" aria-hidden="true" /> where λ or its
      relaxation changes ·{" "}
      <span className="marker-key anchor" aria-hidden="true" /> a date the model was
      fitted to ·{" "}
      <span className="marker-key reference" aria-hidden="true" /> a day of the
      Flood account. Hover a row or a marker for detail.
    </p>
  );
}
