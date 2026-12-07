/**
 * The app shell.
 *
 * Phase 4 ships presets only — free parameters are Phase 5 — so nothing here
 * needs the live source yet, and Pyodide never starts unless the reader asks
 * for it. That is the loading strategy the Phase 2 measurements forced: 5.84 MB
 * is a fixed cost, and a first-time visitor on a slow connection would be
 * looking at a spinner for 40 seconds.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AgeComparisonChart, type AgeOrientation } from "../charts/AgeComparisonChart.js";
import { GeologicColumnChart, type ColumnZoom } from "../charts/GeologicColumnChart.js";
import { LambdaHistoryChart, type LambdaZoom } from "../charts/LambdaHistoryChart.js";
import { TaxonRangeChart } from "../charts/TaxonRangeChart.js";
import { AgeConverter } from "./AgeConverter.js";
import { CalibrationReadout } from "./CalibrationReadout.js";
import { CsvDownload } from "./CsvDownload.js";
import { ParameterPanel } from "./ParameterPanel.js";
import { Logo } from "./Logo.js";
import { PowerUserToggle } from "./PowerUserToggle.js";
import { PresetPicker } from "./PresetPicker.js";
import { SeriesTable } from "./SeriesTable.js";
import { PreferencesProvider, usePowerUser } from "./preferences.js";
import {
  BUNDLED_DATASETS, DEFAULT_DATASET, loadBundledDataset,
} from "../model/bundledDatasets.js";
import { ModelSourceManager, type ManagerState } from "../model/ModelSourceManager.js";
import { PrecomputedSource, type PrecomputedData } from "../model/PrecomputedSource.js";
import { PyodideSource } from "../model/PyodideSource.js";
import { WorkerTransport } from "../worker/transport.js";
import type {
  Calibration, CalibrationRequest, GeneralParams, GeologicColumn,
  IntervalDataset, LambdaSeries, MappedSeries, Series,
} from "../model/types.js";

interface Props {
  data: PrecomputedData;
}

export function App(props: Props) {
  return (
    <PreferencesProvider>
      <AppBody {...props} />
    </PreferencesProvider>
  );
}

function AppBody({ data }: Props) {
  const powerUser = usePowerUser();
  const precomputed = useMemo(() => new PrecomputedSource(data), [data]);

  const manager = useMemo(
    () => new ModelSourceManager({
      precomputed,
      createLive: async () => {
        const worker = new Worker(
          new URL("../worker/pyodide.worker.ts", import.meta.url),
          { type: "module", name: "card-pyodide" },
        );
        return new PyodideSource(
          new WorkerTransport(worker, new URL(import.meta.env.BASE_URL, location.href).href),
          {
            chronologies: data.chronologies,
            boundaries: data.boundaries,
            calibration: data.calibration,
            iceAgeOffsets: data.ice_age_offsets.options,
            floodDurationYears: data.flood_duration_years,
            // The ICS chart, published once in the index: it is the same for
            // every preset because it is an input, not a result.
            geologicUnits: data.ics.units.map((u) => ({
              name: u.name, rank: u.rank, baseSecularAge: u.base_secular_age,
            })),
          },
        );
      },
    }),
    [precomputed, data],
  );

  // Which boundary, if any, reaches every unit of the geologic column. Read
  // from the data rather than hardcoded, so adding a boundary to presets.json
  // is still a data-only change.
  const fullColumnBoundary = useMemo(() => {
    // A preset reaches every unit when the oldest apparent age it can produce
    // covers the oldest unit base. Computed from `max_secular_age` rather than
    // from a column, because the columns now live in the per-preset files and
    // this has to be answerable before any of them is fetched.
    const oldestUnit = Math.max(...data.ics.units.map((u) => u.base_secular_age));
    for (const preset of Object.values(data.presets)) {
      if (preset.max_secular_age >= oldestUnit) {
        return { key: preset.boundary, label: data.boundaries[preset.boundary].label };
      }
    }
    return null;
  }, [data]);

  const [state, setState] = useState<ManagerState>(manager.state);
  const [request, setRequest] = useState<CalibrationRequest>({
    chronology: data.defaults.chronology,
    boundary: data.defaults.boundary,
    iceAge: data.defaults.ice_age,
    mode: data.defaults.mode,
  });
  const [calibration, setCalibration] = useState<Calibration | null>(null);
  const [series, setSeries] = useState<Series | null>(null);
  const [history, setHistory] = useState<LambdaSeries | null>(null);
  const [column, setColumn] = useState<GeologicColumn | null>(null);
  // `fromParameters` decides where the message belongs. A rejected slider
  // combination is reported beside the sliders; anything else stays with the
  // charts. The two travel together because showing one without the other is
  // how a message ends up in the wrong column.
  const [failure, setFailure] = useState<
    { message: string; fromParameters: boolean } | null
  >(null);
  // Which way round the age chart is read. Both directions are the same
  // model; a reader arriving with a published radiometric age wants "true".
  const [orientation, setOrientation] = useState<AgeOrientation>("apparent");
  const [lambdaZoom, setLambdaZoom] = useState<LambdaZoom>("full");
  // The column has the same two ranges as the decay chart, and for the same
  // reason: nearly every unit is inside the Flood year.
  const [columnZoom, setColumnZoom] = useState<ColumnZoom>("full");

  // Fossil ranges. The dataset is fetched on selection -- Ammonoidea is half
  // a megabyte -- and mapped through whichever source is up, which for a
  // preset is the precomputed one: choosing a dataset never starts Pyodide.
  const [datasetKey, setDatasetKey] = useState(DEFAULT_DATASET);
  const [dataset, setDataset] = useState<IntervalDataset | null>(null);
  const [ranges, setRanges] = useState<MappedSeries | null>(null);
  const [rangesError, setRangesError] = useState<string | null>(null);

  // Parameter overrides the reader has made. Empty means "the preset as
  // calibrated"; anything in here makes the request non-preset, which only the
  // live source can answer.
  const [overrides, setOverrides] = useState<Partial<GeneralParams>>({});
  const overridden = useMemo(
    () => new Set(Object.keys(overrides)), [overrides],
  );

  // The parameter form, from the package. Available before Pyodide boots
  // because the generator emits it alongside the presets.
  const modeSchema = useMemo(
    () => precomputed.schemaFor(request.mode, request.chronology),
    [precomputed, request.mode, request.chronology],
  );

  useEffect(() => manager.subscribe(setState), [manager]);

  // A Pyodide instance holds ~100 MB; terminating on pagehide is what makes
  // repeated loads deterministic.
  useEffect(() => {
    const dispose = () => void manager.dispose();
    addEventListener("pagehide", dispose);
    return () => removeEventListener("pagehide", dispose);
  }, [manager]);

  // Guards against an out-of-order response overwriting a newer one when the
  // reader changes preset twice before the first resolves.
  const generation = useRef(0);

  const load = useCallback(async (next: CalibrationRequest) => {
    const mine = ++generation.current;
    try {
      const source = await manager.resolve(next);
      const cal = await source.calibrate(next);
      const [curve, lambda, geology] = await Promise.all([
        source.series(cal, 400),
        source.lambdaHistory(cal, 400),
        source.geologicColumn(cal),
      ]);
      if (mine !== generation.current) return;
      setCalibration(cal);
      setSeries(curve);
      setHistory(lambda);
      setColumn(geology);
      setFailure(null);
    } catch (caught) {
      if (mine !== generation.current) return;
      // The last good calibration stays on screen — recomputing it would cost
      // another solve and the reader is mid-drag — so the failure has to say
      // that the figures are no longer the parameters shown.
      setFailure({
        message: caught instanceof Error ? caught.message : String(caught),
        fromParameters: Boolean(next.overrides),
      });
    }
  }, [manager]);

  // Overrides are part of what gets solved, so they belong in the request the
  // loader sees rather than in a second channel.
  const effectiveRequest = useMemo<CalibrationRequest>(
    () => (overridden.size ? { ...request, overrides } : request),
    [request, overrides, overridden.size],
  );

  useEffect(() => { void load(effectiveRequest); }, [load, effectiveRequest]);

  useEffect(() => {
    let stale = false;
    setRangesError(null);
    loadBundledDataset(datasetKey).then(
      (d) => { if (!stale) setDataset(d); },
      (e: unknown) => {
        if (!stale) setRangesError(e instanceof Error ? e.message : String(e));
      },
    );
    return () => { stale = true; };
  }, [datasetKey]);

  // Re-mapped whenever the calibration on screen changes. Asks the source
  // already in force, like the converter: this is a read, and must not be
  // what triggers the 5.8 MB download.
  useEffect(() => {
    if (!calibration || !dataset) return;
    let stale = false;
    manager.current.intervals(calibration, dataset).then(
      (mapped) => {
        if (stale) return;
        setRanges(mapped);
        setRangesError(null);
      },
      (e: unknown) => {
        if (stale) return;
        setRanges(null);
        setRangesError(e instanceof Error ? e.message : String(e));
      },
    );
    return () => { stale = true; };
  }, [manager, calibration, dataset, state.kind]);

  const datasetPicker = (
    <label className="field">
      <span className="visually-hidden">Fossil dataset</span>
      <select value={datasetKey} onChange={(e) => setDatasetKey(e.target.value)}
              aria-label="Fossil dataset">
        {BUNDLED_DATASETS.map((d) => (
          <option key={d.key} value={d.key}>{d.label} ({d.rank})</option>
        ))}
      </select>
    </label>
  );

  // Changing preset abandons any overrides: they were values for a different
  // calibration, and carrying them across would silently mix two scenarios.
  const changePreset = useCallback((patch: Partial<CalibrationRequest>) => {
    setOverrides({});
    setRequest((r) => ({ ...r, ...patch }));
  }, []);

  const onParameter = useCallback((name: string, value: number) => {
    setOverrides((o) => ({ ...o, [name]: value }));
  }, []);

  // The converter asks the source in force, against the calibration on screen.
  // Rebuilt when either changes, so a slider move updates the answer without
  // the reader retyping it. Unlike a parameter change, converting is a *read* —
  // it must not start the 5.8 MB download on its own, so it stays on whatever
  // source is already up.
  const convertForward = useCallback(async (age: number) => {
    if (!calibration) throw new Error("no calibration yet");
    return manager.current.forwardAge(calibration, age);
  }, [manager, calibration, state.kind]);

  const convertInverse = useCallback(async (age: number) => {
    if (!calibration) throw new Error("no calibration yet");
    return manager.current.inverseAge(calibration, age);
  }, [manager, calibration, state.kind]);

  // The CSV is written by Python, so it needs the live source. Unlike the
  // converter — which is a read and must not trigger a boot on its own — a
  // download is an explicit request, so booting here is what the reader asked
  // for.
  const downloadCsv = useCallback(async (points: number) => {
    if (!calibration) throw new Error("no calibration yet");
    const live = await manager.ensureLive();
    const exact = await live.calibrate(effectiveRequest);
    return live.csv(exact, {
      points,
      description: calibration.presetKey
        ? `preset ${calibration.presetKey}`
        : "custom parameters",
    });
  }, [manager, calibration, effectiveRequest]);

  const sourceKind = state.kind;

  return (
    <div className="app">
      <header className="app-header">
        <div className="app-title">
          <h1>
            <Logo />
            <span className="wordmark">
              CARD<span className="wordmark-tail">ulator</span>
            </span>
          </h1>
          <PowerUserToggle />
        </div>
        {powerUser ? null : (
          <p>
            {/*
              * The bold initials spell the acronym out without a clause saying
              * so, and match how the docs site introduces it — the wordmark
              * above no longer expands it.
              */}
            <strong>C</strong>alibrating <strong>A</strong>ccelerated{" "}
            <strong>R</strong>adiometric <strong>D</strong>ecay: converting
            between young-earth ages and the apparent ages rock would yield
            under a time-varying decay rate. <a href="https://github.com/creation-research-laboratory/card-model" title="Go to repository" className="md-source" data-md-component="source">Model documentation available here.</a>
          </p>
        )}
      </header>

      <div className="layout">
        {/*
          * `tabIndex` because a scroll container that only a mouse can reach is
          * unusable by keyboard. Chrome and Firefox now focus overflow
          * containers on their own; Safari does not, so it is set explicitly.
          */}
        <div role="region" aria-label="Model controls" tabIndex={0}>
          <PresetPicker
            data={data}
            chronology={request.chronology}
            boundary={request.boundary}
            onChronology={(chronology) => changePreset({ chronology })}
            onBoundary={(boundary) => changePreset({ boundary })}
            iceAge={request.iceAge}
            onIceAge={(iceAge) => changePreset({ iceAge })}
          />

          {calibration ? (
            <CalibrationReadout
              calibration={calibration}
              sourceKind={sourceKind}
            />
          ) : null}

          {modeSchema && calibration ? (
            <ParameterPanel
              mode={modeSchema}
              fittable={precomputed.fittable}
              values={calibration.params}
              overridden={overridden}
              onChange={onParameter}
              onReset={() => setOverrides({})}
              error={failure?.fromParameters ? failure.message : null}
              // Honest about the cost before it is incurred, rather than
              // freezing on a 5.8 MB fetch the reader did not ask for.
              willStartDownload={sourceKind !== "live"}
            />
          ) : null}

          {calibration ? (
            <AgeConverter
              forward={convertForward}
              inverse={convertInverse}
              exact={calibration.exact}
              initialApparent={data.boundaries[request.boundary].secular_age}
            />
          ) : null}

          {calibration ? (
            <CsvDownload
              calibration={calibration}
              onDownload={downloadCsv}
              willStartDownload={sourceKind !== "live"}
            />
          ) : null}

          <section className="panel" aria-labelledby="source-heading">
            <h2 id="source-heading">Model source</h2>
            {powerUser ? null : (
              <p style={{ margin: "0 0 .6rem", fontSize: ".84rem", color: "var(--text-secondary)" }}>
                {sourceKind === "live" ? (
                  <>Running the <strong>card</strong> Python package in your
                  browser. Every value is computed, not interpolated.</>
                ) : (
                  <>Reading precomputed results. The full model is a 5.8&nbsp;MB
                  download and is not fetched unless you ask for it.</>
                )}
              </p>
            )}
            <span className={`badge ${sourceKind === "live" ? "live" : ""}`}>
              {sourceKind === "live" ? "live · exact" : "precomputed · ≈1%"}
            </span>
            {sourceKind !== "live" ? (
              <p style={{ margin: ".7rem 0 0" }}>
                <button
                  className="action"
                  disabled={state.liveStatus === "booting"}
                  onClick={() => void manager.ensureLive().then(
                    () => load(request),
                    () => undefined,
                  )}
                >
                  {state.liveStatus === "booting"
                    ? "Loading the model…"
                    : "Load the full model (5.8 MB)"}
                </button>
              </p>
            ) : null}
            {state.liveStatus === "failed" ? (
              <p className="notice" style={{ marginTop: ".7rem", marginBottom: 0 }}>
                <strong>Could not load the full model.</strong> {state.error}{" "}
                Presets still work.
              </p>
            ) : null}
          </section>
        </div>

        <main aria-label="Charts" tabIndex={0}>
          {failure && !failure.fromParameters ? (
            <p className="notice"><strong>Error.</strong> {failure.message}</p>
          ) : null}

          {failure?.fromParameters ? (
            // The prose itself is beside the controls; repeating it here would
            // just be loud. What this column has to say is that the figures
            // below are stale — they are the last combination that solved, not
            // the one the sliders are showing.
            <p className="notice">
              <strong>These figures are out of date.</strong> They show the last
              parameters the model accepted; see <em>Parameters</em> for why the
              current ones were rejected.
            </p>
          ) : null}

          {series && calibration ? (
            <>
              <div
                className="segmented"
                role="group"
                aria-label="Age chart orientation"
              >
                <button
                  type="button"
                  className={orientation === "apparent" ? "on" : ""}
                  aria-pressed={orientation === "apparent"}
                  onClick={() => setOrientation("apparent")}
                >
                  True → apparent
                </button>
                <button
                  type="button"
                  className={orientation === "true" ? "on" : ""}
                  aria-pressed={orientation === "true"}
                  onClick={() => setOrientation("true")}
                >
                  Apparent → true
                </button>
              </div>
              <AgeComparisonChart
                series={series}
                calibration={calibration}
                orientation={orientation}
              />
            </>
          ) : null}

          {history ? (
            <LambdaHistoryChart
              history={history}
              zoom={lambdaZoom}
              onZoom={setLambdaZoom}
            />
          ) : null}

          {column && calibration ? (
            <GeologicColumnChart
              column={column}
              calibration={calibration}
              zoom={columnZoom}
              onZoom={setColumnZoom}
              fullColumnBoundary={fullColumnBoundary}
              onSelectBoundary={(boundary) =>
                setRequest((r) => ({ ...r, boundary }))}
            />
          ) : null}

          {ranges && dataset && calibration ? (
            // Keyed on the dataset, so its expansion state does not carry
            // over to another clade's groups.
            <TaxonRangeChart
              key={dataset.label}
              series={ranges}
              dataset={dataset}
              calibration={calibration}
              picker={datasetPicker}
            />
          ) : rangesError ? (
            <div className="notice">
              <strong>Could not show the fossil ranges.</strong> {rangesError}
              <div className="range-controls">{datasetPicker}</div>
            </div>
          ) : null}

          {series && calibration ? (
            <SeriesTable series={series} calibration={calibration} />
          ) : null}
        </main>
      </div>
    </div>
  );
}
