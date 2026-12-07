/**
 * The fossil datasets shipped with the app.
 *
 * Which ones, and what they are called, comes from `data/pbdb-datasets.json`
 * -- the same registry `tools/fetch_pbdb.py` builds them from -- so bundling
 * a fourth clade is a data change. The files themselves are emitted as
 * hashed assets and fetched on selection: Ammonoidea is 534 kB, and a reader
 * who never opens the fossil chart should not pay for it.
 *
 * A bundled file goes through `parseDataset` exactly as an upload will
 * (plan §1): there is no second, trusted path.
 */

import registry from "../../data/pbdb-datasets.json";
import { parseDataset } from "./ranges.js";
import type { IntervalDataset } from "./types.js";

const urls = import.meta.glob("../../data/*-pbdb.json", {
  query: "?url", import: "default", eager: true,
}) as Record<string, string>;

export interface BundledDataset {
  readonly key: string;
  readonly label: string;
  /** "species", "genus". */
  readonly rank: string;
  readonly url: string;
}

export const BUNDLED_DATASETS: readonly BundledDataset[] = Object.entries(
  registry.datasets,
).flatMap(([key, entry]) => {
  const url = urls[`../../data/${key}-pbdb.json`];
  // A registry entry whose file was never generated is a build problem, but
  // not one worth a blank page over: it simply is not offered.
  return url ? [{ key, label: entry.label, rank: entry.rank, url }] : [];
});

export const DEFAULT_DATASET = "proboscidea";

const cache = new Map<string, Promise<IntervalDataset>>();

/** Fetch and parse one bundled dataset; repeated calls share the request. */
export function loadBundledDataset(
  key: string,
  fetcher: typeof fetch = fetch,
): Promise<IntervalDataset> {
  const known = BUNDLED_DATASETS.find((d) => d.key === key);
  if (!known) return Promise.reject(new Error(`no bundled dataset named ${key}`));
  let pending = cache.get(key);
  if (!pending) {
    pending = fetcher(known.url)
      .then((r) => {
        if (!r.ok) throw new Error(`could not load ${known.label} (HTTP ${r.status})`);
        return r.json();
      })
      .then(parseDataset);
    // A failed fetch is not cached, so choosing the dataset again retries.
    pending.catch(() => cache.delete(key));
    cache.set(key, pending);
  }
  return pending;
}
