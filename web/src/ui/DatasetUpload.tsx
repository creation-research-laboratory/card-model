/**
 * Choosing the fossil dataset: a bundled clade, or a file of the reader's
 * own, dropped on the chart or picked from disk.
 *
 * A file is read here, in the page, by the same `parseDatasetFile` every
 * bundled file goes through (plan §1). It costs no network request and no
 * Pyodide boot, and a bad file is refused in the package's own words, naming
 * the line. Nothing is kept: the dataset lives in page state and is gone on
 * reload, and the control says so rather than letting a reader find out.
 */

import { useCallback, useEffect, useRef, useState, type DragEvent, type ReactNode } from "react";

import { usePowerUser } from "./preferences.js";
import { BUNDLED_DATASETS } from "../model/bundledDatasets.js";
import { DATASET_FILE_TYPES, POLICIES, parseDatasetFile } from "../model/ranges.js";
import { DatasetError, type IntervalDataset, type RangePolicy } from "../model/types.js";

/** The select's value for the uploaded file; registry keys are plain names. */
export const UPLOAD_KEY = "upload:";

/** Larger than this is refused before it is read. Ammonoidea is 0.5 MB. */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

export interface UploadedDataset {
  readonly fileName: string;
  readonly dataset: IntervalDataset;
  /** Distinguishes two uploads with the same label, so the chart resets. */
  readonly serial: number;
}

export interface UploadProblem {
  /** The file refused, or null when the problem was not one file's. */
  readonly fileName: string | null;
  readonly message: string;
}

let uploads = 0;

/** Read and validate one file. Rejects with a `DatasetError` a reader can act on. */
export async function readDatasetFile(file: File): Promise<UploadedDataset> {
  if (file.size > MAX_UPLOAD_BYTES) {
    throw new DatasetError(`it is ${(file.size / 1024 / 1024).toFixed(1)} MB, and the ` +
      `limit is ${MAX_UPLOAD_BYTES / 1024 / 1024} MB.`);
  }
  const text = await file.text();
  return { fileName: file.name, dataset: parseDatasetFile(file.name, text), serial: ++uploads };
}

/** What a reader starts from: shown in the format notes and offered as a file. */
export const TEMPLATE_CSV = [
  "# label: My dataset",
  "# rank: species",
  "# group_rank: family",
  "# source: where the ranges come from",
  "label,group,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma",
  "Taxon A,Family 1,150,145,70.6,66",
  "Taxon B,Family 1,40.4,37.7,5.33,3.6",
  "Taxon C,Family 2,2.58,2.58,2.58,2.58",
  "",
].join("\n");

const POLICY_TEXT: Record<RangePolicy, { label: string; help: string }> = {
  midpoint: {
    label: "Bracket midpoints",
    help: "Each appearance at the middle of the interval it is dated to.",
  },
  maximum: {
    label: "Longest",
    help: "Each range at its longest: the oldest first appearance and the youngest " +
      "last appearance its dating allows.",
  },
  minimum: {
    label: "Shortest",
    help: "Each range at its shortest. Where the two dated intervals overlap, the " +
      "range is a single point.",
  },
};

interface Props {
  /** A bundled key, or `UPLOAD_KEY`. */
  value: string;
  uploaded: UploadedDataset | null;
  onSelect(key: string): void;
  onFiles(files: readonly File[]): void;
  problem: UploadProblem | null;
  policy: RangePolicy;
  onPolicy(policy: RangePolicy): void;
  /** The dataset on screen, for its provenance line. */
  shown: IntervalDataset | null;
}

export function DatasetUpload({
  value, uploaded, onSelect, onFiles, problem, policy, onPolicy, shown,
}: Props) {
  const powerUser = usePowerUser();
  const input = useRef<HTMLInputElement>(null);
  const isUpload = value === UPLOAD_KEY && uploaded !== null;

  return (
    <div className="dataset-upload">
      <div className="range-controls">
        <label className="field">
          <span className="visually-hidden">Fossil dataset</span>
          <select value={value} onChange={(e) => onSelect(e.target.value)}
                  aria-label="Fossil dataset">
            {BUNDLED_DATASETS.map((d) => (
              <option key={d.key} value={d.key}>{d.label} ({d.rank})</option>
            ))}
            {uploaded ? (
              <option value={UPLOAD_KEY}>{uploaded.dataset.label} (your file)</option>
            ) : null}
          </select>
        </label>
        <button type="button" className="action compact" onClick={() => input.current?.click()}>
          Open a file…
        </button>
        <input
          ref={input} type="file" accept={DATASET_FILE_TYPES} hidden
          aria-label="Open a fossil range file"
          onChange={(e) => {
            const files = [...(e.target.files ?? [])];
            // Cleared, so choosing the same file again (after fixing it) fires.
            e.target.value = "";
            if (files.length) onFiles(files);
          }}
        />
        <label className="field policy-field">
          <span className="policy-label">Range</span>
          <select value={policy} aria-describedby={powerUser ? undefined : "policy-help"}
                  onChange={(e) => onPolicy(e.target.value as RangePolicy)}>
            {POLICIES.map((p) => <option key={p} value={p}>{POLICY_TEXT[p].label}</option>)}
          </select>
        </label>
      </div>

      {problem ? (
        <p className="notice upload-problem" role="alert">
          <strong>
            {problem.fileName ? <>Could not read <span className="file-name">{problem.fileName}</span>:</>
              : "Could not open that:"}
          </strong>{" "}
          <span className="converter-error">{problem.message}</span>
        </p>
      ) : null}

      <p className="dataset-note">
        {isUpload && shown === uploaded.dataset ? (
          <>
            From <span className="file-name">{uploaded.fileName}</span>
            {powerUser ? "." : <>, read in this page: nothing was sent anywhere, and it is gone when you reload.</>}
          </>
        ) : shown ? <Provenance dataset={shown} /> : null}
      </p>
      {powerUser ? null : (
        <p className="dataset-note" id="policy-help">
          <span className="policy-label">Range:</span> {POLICY_TEXT[policy].help}
        </p>
      )}

      <FormatNotes />
    </div>
  );
}

function Provenance({ dataset }: { dataset: IntervalDataset }) {
  const source = dataset.source ?? {};
  const text = (key: string) => (typeof source[key] === "string" ? source[key] as string : null);
  const name = text("name");
  const url = text("url");
  const retrieved = text("retrieved")?.slice(0, 10) ?? null;
  const license = text("license");
  if (!name) return null;
  return (
    <>
      {url && url.startsWith("https://") ? <a href={url}>{name}</a> : name}
      {retrieved ? `, retrieved ${retrieved}` : ""}
      {license ? `, ${license}` : ""}.
      {source.reviewed === false ? (
        <>
          {" "}
          <span className="badge provisional"
                title="The conversion from the database has not yet been checked by a person.">
            provisional
          </span>
        </>
      ) : null}
    </>
  );
}

function FormatNotes() {
  const download = useCallback(() => {
    const url = URL.createObjectURL(new Blob([TEMPLATE_CSV], { type: "text/csv;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "card-ranges-template.csv";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }, []);
  return (
    <details className="table-view format-notes">
      <summary>Using your own data</summary>
      <p>
        Drop a CSV on the chart, or open one. One row per taxon; the four bounds
        bracket its first and last appearance, older bound first, in millions of
        years (or end the column names <code>_ka</code> or <code>_yr</code> instead
        of <code>_ma</code>):
      </p>
      <pre>{TEMPLATE_CSV}</pre>
      <p>
        <code>group</code> and the <code>#</code> lines are optional; so are
        an <code>id</code>, <code>occurrences</code> and <code>extant</code>{" "}
        (<code>true</code> or <code>false</code>) column, and{" "}
        <code># clade_extinct: true</code>. A JSON file in the bundled datasets&rsquo;
        format works too. The file is read in this page and sent nowhere, and it
        is gone when you reload.
      </p>
      <button type="button" className="action compact" onClick={download}>
        Download this template
      </button>
    </details>
  );
}

/**
 * Makes its children a drop target for a dataset file, with an overlay while
 * a file is held over it. It also stops a file dropped just outside from
 * being opened by the browser, which would replace the app and lose any
 * upload already made.
 */
export function DatasetDropTarget({
  onFiles, children,
}: { onFiles(files: readonly File[]): void; children: ReactNode }) {
  const [over, setOver] = useState(false);
  // dragenter/dragleave fire for every child crossed; count to know when the
  // pointer has really left.
  const depth = useRef(0);

  useEffect(() => {
    const guard = (e: globalThis.DragEvent) => {
      if (e.dataTransfer?.types.includes("Files")) e.preventDefault();
    };
    window.addEventListener("dragover", guard);
    window.addEventListener("drop", guard);
    return () => {
      window.removeEventListener("dragover", guard);
      window.removeEventListener("drop", guard);
    };
  }, []);

  const carriesFiles = (e: DragEvent) => e.dataTransfer.types.includes("Files");
  return (
    <div
      className="drop-target"
      onDragEnter={(e) => {
        if (!carriesFiles(e)) return;
        e.preventDefault();
        depth.current += 1;
        setOver(true);
      }}
      onDragOver={(e) => {
        if (!carriesFiles(e)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
      }}
      onDragLeave={(e) => {
        if (!carriesFiles(e)) return;
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setOver(false);
      }}
      onDrop={(e) => {
        if (!carriesFiles(e)) return;
        e.preventDefault();
        depth.current = 0;
        setOver(false);
        onFiles([...e.dataTransfer.files]);
      }}
    >
      {children}
      {over ? (
        <div className="drop-overlay" aria-hidden="true">
          <span>Drop a CSV or JSON file to chart it</span>
        </div>
      ) : null}
    </div>
  );
}
