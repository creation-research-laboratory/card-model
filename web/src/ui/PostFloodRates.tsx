/**
 * The post-Flood speciation rate of each clade under the calibration on
 * screen: how many taxa first appear after the Flood, divided by the years
 * from its end to the present.
 *
 * The count is the window census's `postFlood` -- the same classification
 * the chart colours by, held identical to `card.ranges` by the live suite --
 * so the table and the chart cannot disagree about which side of the Flood's
 * end a first appearance falls. Only the division is new.
 *
 * What moves it is measured, not assumed (plan §2.5). The years are the whole
 * post-Flood period, fixed by the chronology, so only the count changes: with
 * the post-Flood boundary, the range policy and custom parameters. The Ice Age
 * setting does not change it at all -- it rearranges ranges inside the
 * post-Flood period without moving any across the Flood's end -- and the
 * table says so, because a number that ignores a control looks broken.
 */

import { usePowerUser } from "./preferences.js";
import { count, pluralRank, sig3 } from "../charts/format.js";
import type { Chronology, RangeWindow } from "../model/types.js";

export interface PostFloodRate {
  /** Taxa whose first appearance falls after the Flood's end. */
  readonly originations: number;
  /** Every row of the dataset, including those the calibration cannot reach. */
  readonly total: number;
  /** Years from the Flood's end to the present: the chronology's, exactly. */
  readonly years: number;
  /** `originations / years`. */
  readonly perYear: number;
}

/** The rate from a window's census. A FAD on the Flood's end counts as after it. */
export function postFloodRate(window: RangeWindow, chronology: Chronology): PostFloodRate {
  const years = chronology.ageOfEarth - chronology.floodEndDate;
  const total = window.outOfRange + window.preFlood + window.inFlood + window.postFlood;
  return { originations: window.postFlood, total, years, perYear: window.postFlood / years };
}

export interface RateRow {
  /** What `onSelect` is called with: a bundled key, or the upload's. */
  readonly key: string;
  readonly label: string;
  readonly rank: string | null;
  readonly upload: boolean;
  /** The dataset the chart is drawing. */
  readonly shown: boolean;
  /** The rate, a reason there is none, or null while it is first worked out. */
  readonly result: PostFloodRate | { readonly error: string } | null;
  /** Worked out for an earlier calibration or policy; the new one is coming. */
  readonly stale: boolean;
}

export function PostFloodRates({
  rows, onSelect,
}: { rows: readonly RateRow[]; onSelect(key: string): void }) {
  const powerUser = usePowerUser();
  const years = rows.map((r) => r.result).find((r): r is PostFloodRate => !!r && "years" in r)?.years;
  const genera = rows.filter((r) => r.rank && r.rank !== "species").map((r) => r.label);

  return (
    <section className="post-flood-rates" aria-labelledby="post-flood-rates-heading">
      <h4 id="post-flood-rates-heading">Post-Flood speciation rate</h4>
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">Clade</th>
            <th scope="col">First appear after the Flood</th>
            <th scope="col">Per year</th>
            <th scope="col">One every</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const { result } = row;
            const unit = pluralRank(row.rank, 2);
            return (
              <tr key={row.key} className={row.stale ? "stale" : undefined}
                  aria-current={row.shown ? "true" : undefined} aria-busy={row.stale || undefined}>
                <th scope="row">
                  {row.shown ? (
                    <span className="rate-clade">{row.label}</span>
                  ) : (
                    <button type="button" className="link-button rate-clade"
                            onClick={() => onSelect(row.key)}
                            title={`Chart ${row.label}`}>
                      {row.label}
                    </button>
                  )}
                  {row.upload ? <span className="rate-note"> your file</span> : null}
                </th>
                {result === null ? (
                  <td colSpan={3} className="rate-pending">working it out…</td>
                ) : "error" in result ? (
                  <td colSpan={3} className="rate-pending">{result.error}</td>
                ) : (
                  <>
                    <td>{count(result.originations)} of {count(result.total)} {unit}</td>
                    <td>
                      {result.originations ? `${sig3(result.perYear)} ${unit}` : "none"}
                    </td>
                    <td>
                      {result.originations ? `${sig3(1 / result.perYear)} yr` : "—"}
                    </td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {powerUser ? null : (
        <>
          <p className="rate-caveat">
            {years !== undefined ? (
              <>The number that first appear after the Flood, divided by the {count(years)}{" "}
              years since it ended. </>
            ) : null}
            It counts first appearances under this calibration and is not a measured
            speciation rate: the calibration decides which side of the Flood&rsquo;s end
            each one lands, and the fossils play no part in fitting it.
            {genera.length ? ` ${genera.join(" and ")} ${genera.length > 1 ? "count" : "counts"} genera, not species.` : ""}
          </p>
          <p className="rate-caveat">
            Only the count moves: it changes with the post-Flood boundary, the range
            policy and custom parameters, and the chronology sets the years. The Ice Age
            setting leaves it unchanged — it rearranges ranges within the post-Flood
            period but moves none across the Flood&rsquo;s end. How originations are
            spread over those years is what the chart shows.
          </p>
        </>
      )}
    </section>
  );
}
