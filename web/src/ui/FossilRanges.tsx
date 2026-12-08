/**
 * The fossil-range section: which dataset, how its brackets are read, the
 * chart of it under the calibration on screen, every clade's post-Flood
 * speciation rate beside it, and the shown clade's binned rates below.
 *
 * All bundled datasets are fetched -- the selected one first -- because the
 * rate table compares them; together they are about 100 kB compressed. An
 * uploaded dataset is already in hand. All of them came through
 * `parseDatasetFile`, and every one is mapped by `mapIntervals`, which asks
 * the source already in force: for a preset that is the precomputed one, so
 * neither the chart nor the table ever starts Pyodide.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { TaxonRangeChart } from "../charts/TaxonRangeChart.js";
import {
  DatasetDropTarget, DatasetUpload, UPLOAD_KEY, readDatasetFile,
  type UploadProblem, type UploadedDataset,
} from "./DatasetUpload.js";
import { PostFloodRates, postFloodRate, type RateRow } from "./PostFloodRates.js";
import { RatePanel } from "./RatePanel.js";
import {
  BUNDLED_DATASETS, DEFAULT_DATASET, loadBundledDataset,
} from "../model/bundledDatasets.js";
import type {
  Calibration, IntervalDataset, IntervalOptions, MappedSeries, RangePolicy, RangesCsvTable,
  RangeWindow,
} from "../model/types.js";

/**
 * How long the calibration must hold still before the other clades are
 * re-mapped. Through the precomputed source all three take ~5 ms; through
 * Pyodide, ~230 ms in the worker, and a slider drag would queue a batch per
 * step. The shown clade's row needs no wait: it reads the chart's mapping.
 */
export const RATE_SETTLE_MS = 150;

interface Props {
  calibration: Calibration | null;
  /**
   * Maps a dataset through the source in force. Its identity should change
   * when that source does, so the ranges are re-mapped by the live model
   * once it is up.
   */
  mapIntervals(
    calibration: Calibration, dataset: IntervalDataset, options: IntervalOptions,
  ): Promise<MappedSeries>;
  /** Where bundled datasets come from; tests pass one that reads the disk. */
  loadBundled?: (key: string) => Promise<IntervalDataset>;
  /**
   * Writes the rate panel's CSV through the live model, booting it if
   * necessary: the bytes `card ranges` would write for the same inputs.
   */
  downloadRanges(
    calibration: Calibration, dataset: IntervalDataset,
    options: { policy: RangePolicy; table: RangesCsvTable },
  ): Promise<string>;
  /** True when a download would start the 5.8 MB download. */
  willStartDownload: boolean;
}

/** What is loaded: `key` names it (a bundled key, or one upload). */
interface Loaded {
  readonly key: string;
  readonly dataset: IntervalDataset;
}

/**
 * A result with everything it was mapped from, so the chart never pairs a new
 * dataset's labels, or a new calibration's chronology, with ranges computed
 * for the previous one while the new mapping is in flight -- and the table
 * can tell a current rate from a stale one.
 */
interface Mapped extends Loaded {
  readonly calibration: Calibration;
  readonly policy: RangePolicy;
  readonly series: MappedSeries;
}

type RateResult =
  | { readonly calibration: Calibration; readonly policy: RangePolicy; readonly window: RangeWindow }
  | { readonly calibration: Calibration; readonly policy: RangePolicy; readonly error: string };

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function FossilRanges({
  calibration, mapIntervals, loadBundled = loadBundledDataset, downloadRanges, willStartDownload,
}: Props) {
  const [datasetKey, setDatasetKey] = useState(DEFAULT_DATASET);
  const [uploaded, setUploaded] = useState<UploadedDataset | null>(null);
  const [problem, setProblem] = useState<UploadProblem | null>(null);
  const [policy, setPolicy] = useState<RangePolicy>("midpoint");
  const [bundled, setBundled] = useState<ReadonlyMap<string, IntervalDataset>>(new Map());
  const [loadErrors, setLoadErrors] = useState<ReadonlyMap<string, string>>(new Map());
  const [mapped, setMapped] = useState<Mapped | null>(null);
  const [mapError, setMapError] = useState<string | null>(null);
  const [rates, setRates] = useState<ReadonlyMap<string, RateResult>>(new Map());

  // ------------------------------------------------------------- datasets

  const pending = useRef(new Set<string>());
  const load = useCallback((key: string) => {
    if (pending.current.has(key)) return;
    pending.current.add(key);
    setLoadErrors((m) => { const next = new Map(m); next.delete(key); return next; });
    loadBundled(key).then(
      (dataset) => setBundled((m) => new Map(m).set(key, dataset)),
      (e: unknown) => setLoadErrors((m) => new Map(m).set(key, message(e))),
    ).finally(() => pending.current.delete(key));
  }, [loadBundled]);

  // Every clade, the one on screen first.
  useEffect(() => {
    for (const { key } of [...BUNDLED_DATASETS].sort((a, b) =>
      Number(b.key === DEFAULT_DATASET) - Number(a.key === DEFAULT_DATASET))) {
      load(key);
    }
  }, [load]);

  // Choosing a clade whose fetch failed asks for it again.
  const bundledNow = useRef(bundled);
  bundledNow.current = bundled;
  useEffect(() => {
    if (datasetKey !== UPLOAD_KEY && !bundledNow.current.has(datasetKey)) load(datasetKey);
  }, [datasetKey, load]);

  const shownDataset = datasetKey === UPLOAD_KEY ? uploaded?.dataset : bundled.get(datasetKey);
  const shownKey = datasetKey === UPLOAD_KEY && uploaded ? `upload:${uploaded.serial}` : datasetKey;
  const loaded = useMemo<Loaded | null>(
    () => (shownDataset ? { key: shownKey, dataset: shownDataset } : null),
    [shownKey, shownDataset],
  );

  // -------------------------------------------------------------- mapping

  // The chart's dataset, at once: a read, like the converter, so it must not
  // be what triggers the 5.8 MB download.
  useEffect(() => {
    if (!calibration || !loaded) return;
    let stale = false;
    mapIntervals(calibration, loaded.dataset, { policy }).then(
      (series) => {
        if (stale) return;
        setMapped({ ...loaded, calibration, policy, series });
        setMapError(null);
      },
      (e: unknown) => {
        if (stale) return;
        setMapped(null);
        setMapError(message(e));
      },
    );
    return () => { stale = true; };
  }, [mapIntervals, calibration, loaded, policy]);

  // Every dataset, for the table, once the calibration settles.
  const everything = useMemo(() => {
    const all: Loaded[] = BUNDLED_DATASETS.flatMap(({ key }) => {
      const dataset = bundled.get(key);
      return dataset ? [{ key, dataset }] : [];
    });
    // Keyed per upload, so a second file's row never shows the first's rate.
    if (uploaded) all.push({ key: `upload:${uploaded.serial}`, dataset: uploaded.dataset });
    return all;
  }, [bundled, uploaded]);

  useEffect(() => {
    if (!calibration) return;
    let stale = false;
    const timer = setTimeout(() => {
      for (const { key, dataset } of everything) {
        mapIntervals(calibration, dataset, { policy }).then(
          ({ window }) => {
            if (!stale) setRates((m) => new Map(m).set(key, { calibration, policy, window }));
          },
          (e: unknown) => {
            if (!stale) setRates((m) => new Map(m).set(key, { calibration, policy, error: message(e) }));
          },
        );
      }
    }, RATE_SETTLE_MS);
    return () => { stale = true; clearTimeout(timer); };
  }, [mapIntervals, calibration, policy, everything]);

  const rateRows = useMemo((): RateRow[] => {
    const current = (r: { calibration: Calibration; policy: RangePolicy }) =>
      r.calibration === calibration && r.policy === policy;
    const rowFor = (
      key: string, loadedAs: string, label: string, rank: string | null, upload: boolean,
    ): RateRow => {
      const shown = key === datasetKey;
      // The chart's own mapping, when it is for this row and up to date:
      // the shown row then changes in the same frame as the chart.
      const fromChart = shown && mapped && mapped.key === loadedAs && current(mapped)
        ? { calibration: mapped.calibration, policy: mapped.policy, window: mapped.series.window }
        : null;
      const result = fromChart ?? rates.get(loadedAs) ?? null;
      const failed = loadErrors.get(key);
      return {
        key, label, rank, upload, shown,
        result: failed ? { error: "could not be loaded" }
          : result === null ? null
          : "error" in result ? { error: result.error }
          : postFloodRate(result.window, result.calibration.chronology),
        stale: result !== null && !failed && !current(result),
      };
    };
    const rows = BUNDLED_DATASETS.map((d) => rowFor(d.key, d.key, d.label, d.rank, false));
    if (uploaded) {
      rows.push(rowFor(UPLOAD_KEY, `upload:${uploaded.serial}`, uploaded.dataset.label,
        uploaded.dataset.rank, true));
    }
    return rows;
  }, [rates, mapped, calibration, policy, datasetKey, uploaded, loadErrors]);

  // ------------------------------------------------------------- choosing

  const select = useCallback((key: string) => {
    setProblem(null);
    setMapError(null);
    setDatasetKey(key);
  }, []);

  // A refused file leaves the chart on what it was showing: the reader still
  // has the old dataset to look at while they fix the new one.
  const openFiles = useCallback((files: readonly File[]) => {
    if (files.length !== 1) {
      setProblem({ fileName: null, message: "drop one file at a time." });
      return;
    }
    const [file] = files;
    readDatasetFile(file).then(
      (upload) => {
        setProblem(null);
        setMapError(null);
        setUploaded(upload);
        setDatasetKey(UPLOAD_KEY);
      },
      (e: unknown) => setProblem({ fileName: file.name, message: message(e) }),
    );
  }, []);

  const controls = (
    <DatasetUpload
      value={datasetKey}
      uploaded={uploaded}
      onSelect={select}
      onFiles={openFiles}
      problem={problem}
      policy={policy}
      onPolicy={setPolicy}
      shown={mapped?.dataset ?? null}
    />
  );
  const table = <PostFloodRates rows={rateRows} onSelect={select} />;

  // The panel downloads what it shows: the mapping's own calibration,
  // dataset and policy, even while a newer one is in flight.
  const download = useCallback(
    (which: RangesCsvTable) => {
      if (!mapped) return Promise.reject(new Error("nothing is mapped yet"));
      return downloadRanges(mapped.calibration, mapped.dataset,
        { policy: mapped.policy, table: which });
    },
    [mapped, downloadRanges],
  );
  const error = mapError ?? (datasetKey === UPLOAD_KEY ? null : loadErrors.get(datasetKey) ?? null);

  return (
    <DatasetDropTarget onFiles={openFiles}>
      {error ? (
        <div className="notice">
          <strong>Could not show the fossil ranges.</strong> {error}
          {controls}
          {table}
        </div>
      ) : mapped ? (
        <>
          <TaxonRangeChart
            resetKey={mapped.key}
            series={mapped.series}
            dataset={mapped.dataset}
            calibration={mapped.calibration}
            picker={controls}
            summary={table}
          />
          <RatePanel
            series={mapped.series}
            dataset={mapped.dataset}
            calibration={mapped.calibration}
            onDownload={download}
            willStartDownload={willStartDownload}
          />
        </>
      ) : null}
    </DatasetDropTarget>
  );
}
