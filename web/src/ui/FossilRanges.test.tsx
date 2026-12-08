/**
 * The fossil section end to end, on the precomputed source: a file dropped
 * or opened becomes a chart, a bad one is refused in the package's words
 * without losing the chart on screen, and the controls survive the dataset
 * they choose being replaced.
 *
 * Phase E's criterion is the first test: a hand-written three-row CSV
 * renders.
 *
 * @vitest-environment happy-dom
 */

import { StrictMode, act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FossilRanges, RATE_SETTLE_MS } from "./FossilRanges.js";
import { PreferencesProvider } from "./preferences.js";
import { bundledDataset, makeSource } from "../model/testData.js";
import type { Calibration, IntervalDataset, IntervalOptions } from "../model/types.js";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const source = makeSource();
const HAND_WRITTEN = [
  "# label: Hand-written",
  "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma",
  "Too old,700,690,680,670",
  "In the Flood,300,300,300,300",
  "After it,50,49,10,9",
].join("\n");

let container: HTMLDivElement;
let root: Root;
let calibration: Calibration;
let asked: { dataset: string; policy?: string }[];
let downloads: { calibration: Calibration; dataset: string; policy: string; table: string }[];

beforeEach(async () => {
  localStorage.clear();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  calibration = await source.calibrate({
    chronology: "masoretic", boundary: "kpg", iceAge: "default", mode: "flood_only",
  });
  asked = [];
  downloads = [];
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const mapIntervals = (cal: Calibration, dataset: IntervalDataset, options: IntervalOptions) => {
  asked.push({ dataset: dataset.label, policy: options.policy });
  return source.intervals(cal, dataset, options);
};

/** Lets the file read, the mapping and React's commit all finish. */
async function settle() {
  for (let i = 0; i < 5; i++) {
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  }
}

const fromDisk = (key: string) => Promise.resolve(bundledDataset(key));

const downloadRanges = (
  cal: Calibration, dataset: IntervalDataset, { policy, table }: { policy: string; table: string },
) => {
  downloads.push({ calibration: cal, dataset: dataset.label, policy, table });
  return Promise.resolve("# a file\n");
};

function draw(cal: Calibration, loadBundled: (key: string) => Promise<IntervalDataset>) {
  act(() => {
    root.render(
      <StrictMode>
        <PreferencesProvider>
          <FossilRanges calibration={cal} mapIntervals={mapIntervals} loadBundled={loadBundled}
                        downloadRanges={downloadRanges} willStartDownload />
        </PreferencesProvider>
      </StrictMode>,
    );
  });
}

async function mount(loadBundled = fromDisk) {
  draw(calibration, loadBundled);
  await settle();
}

/** Past the wait the other clades' rates take to follow a change. */
async function settleRates() {
  await act(async () => { await new Promise((r) => setTimeout(r, RATE_SETTLE_MS + 30)); });
  await settle();
}

const rateRows = () => [...container.querySelectorAll(".post-flood-rates tbody tr")]
  .map((tr) => [...tr.children].map((c) => c.textContent).join(" | "));

const title = () => container.querySelector("figure h3")?.textContent;
const picker = () => container.querySelector<HTMLSelectElement>("select[aria-label='Fossil dataset']")!;
const policy = () => container.querySelector<HTMLSelectElement>(".policy-field select")!;
const members = () =>
  [...container.querySelectorAll(".range-member-label title")].map((t) => t.textContent);
const problem = () => container.querySelector(".upload-problem")?.textContent ?? null;

/** A drag carrying files, the way the browser builds one. */
function drag(type: string, files: File[], target: Element = container.querySelector(".drop-target")!) {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, "dataTransfer", {
    value: { types: ["Files"], files, dropEffect: "none" },
  });
  act(() => { target.dispatchEvent(event); });
  return event;
}

async function drop(...files: File[]) {
  drag("dragenter", files);
  drag("drop", files);
  await settle();
}

async function choose(select: HTMLSelectElement, value: string) {
  act(() => {
    select.value = value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await settle();
}

describe("a file of the reader's own", () => {
  it("renders a hand-written three-row CSV", async () => {
    await mount();
    expect(title()).toBe("Proboscidea in young-earth time");
    await drop(new File([HAND_WRITTEN], "three rows.csv", { type: "text/csv" }));
    expect(title()).toBe("Hand-written in young-earth time");
    expect(container.querySelector("svg[data-layout]")!.getAttribute("data-layout")).toBe("split");
    expect(members()).toEqual(["In the Flood", "After it", "Too old"]);
    expect(container.textContent).toMatch(/1 of 3 ranges first appear earlier than this calibration reaches/);
    expect(picker().selectedOptions[0].textContent).toBe("Hand-written (your file)");
    expect(container.querySelector(".dataset-note")!.textContent).toContain(
      "From three rows.csv, read in this page: nothing was sent anywhere");
  });

  it("is mapped by the source it was given, and only that", async () => {
    await mount();
    // The chart's dataset at once; the table's only once the calibration settles.
    expect(asked.map((a) => a.dataset)).toEqual(["Proboscidea"]);
    await drop(new File([HAND_WRITTEN], "x.csv"));
    expect(asked.map((a) => a.dataset)).toEqual(["Proboscidea", "Hand-written"]);
    await settleRates();
    expect(new Set(asked.map((a) => a.dataset))).toEqual(
      new Set(["Proboscidea", "Testudines", "Ammonoidea", "Hand-written"]));
  });

  it("refuses a bad file by line, and keeps the chart it had", async () => {
    await mount();
    await drop(new File([HAND_WRITTEN.replace("50,49", "fifty,49")], "typo.csv"));
    expect(problem()).toBe(
      "Could not read typo.csv: line 5: fad_early_ma must be a number, got 'fifty'.");
    expect(container.querySelector("[role=alert]")).not.toBeNull();
    expect(title()).toBe("Proboscidea in young-earth time");
    // Fixed and dropped again, it goes through and the complaint goes.
    await drop(new File([HAND_WRITTEN], "typo.csv"));
    expect(title()).toBe("Hand-written in young-earth time");
    expect(problem()).toBeNull();
  });

  it("takes one file at a time", async () => {
    await mount();
    await drop(new File([HAND_WRITTEN], "a.csv"), new File([HAND_WRITTEN], "b.csv"));
    expect(problem()).toBe("Could not open that: drop one file at a time.");
    expect(title()).toBe("Proboscidea in young-earth time");
  });

  it("opens through the file picker as well", async () => {
    await mount();
    const input = container.querySelector<HTMLInputElement>("input[type=file]")!;
    expect(input.accept).toBe(".csv,.json,text/csv,application/json");
    const file = new File([JSON.stringify({
      schema: "card.ranges/1", label: "From JSON", unit: "ka",
      intervals: [{ label: "A", fad_early: 4500, fad_late: 4400, lad_early: 300, lad_late: 200 }],
    })], "mine.json");
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    act(() => { input.dispatchEvent(new Event("change", { bubbles: true })); });
    await settle();
    expect(title()).toBe("From JSON in young-earth time");
  });
});

describe("the controls", () => {
  it("stay put while the dataset they chose is replaced", async () => {
    await mount();
    const select = picker();
    await drop(new File([HAND_WRITTEN], "mine.csv"));
    await choose(picker(), "testudines");
    expect(title()).toBe("Testudines in young-earth time");
    await choose(picker(), "upload:");
    expect(title()).toBe("Hand-written in young-earth time");
    // The same element throughout: a remount would drop keyboard focus.
    expect(picker()).toBe(select);
  });

  it("reset the view for a new dataset but not for a new policy", async () => {
    await mount();
    const elephants = () => [...container.querySelectorAll(".range-group")]
      .find((g) => g.getAttribute("aria-label")!.startsWith("Elephantidae"))!;
    act(() => { elephants().dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    const points = () => container.querySelectorAll("svg[data-layout] circle").length;
    const midpoint = points();

    await choose(policy(), "minimum");
    expect(asked.at(-1)).toEqual({ dataset: "Proboscidea", policy: "minimum" });
    expect(elephants().getAttribute("aria-expanded")).toBe("true");
    // Overlapping brackets collapse to points under the shortest reading.
    expect(points()).toBeGreaterThan(midpoint);
    expect(container.querySelector("#policy-help")!.textContent).toContain("a single point");

    await choose(picker(), "testudines");
    expect(container.querySelectorAll(".range-group[aria-expanded=true]")).toHaveLength(0);
  });

  it("are still offered when a bundled dataset cannot be loaded", async () => {
    await mount((key) => key === "proboscidea"
      ? Promise.reject(new Error("could not load Proboscidea (HTTP 503)"))
      : Promise.resolve(bundledDataset(key)));
    expect(container.textContent).toContain("Could not show the fossil ranges.");
    expect(container.textContent).toContain("HTTP 503");
    await choose(picker(), "ammonoidea");
    expect(title()).toBe("Ammonoidea in young-earth time");
  });
});

describe("the post-Flood speciation rates", () => {
  it("are given for every clade, beside the chart", async () => {
    await mount();
    await settleRates();
    expect(rateRows()).toEqual([
      "Proboscidea | 217 of 217 species | 0.0493 species | 20.3 yr",
      "Testudines | 709 of 1,055 species | 0.161 species | 6.20 yr",
      "Ammonoidea | 0 of 2,836 genera | none | —",
    ]);
    const current = container.querySelector(".post-flood-rates tr[aria-current=true]")!;
    expect(current.textContent).toContain("Proboscidea");
  });

  it("follow a new calibration: the shown clade at once, the others once it settles", async () => {
    await mount();
    await settleRates();
    const nq = await source.calibrate({
      chronology: "masoretic", boundary: "nq", iceAge: "default", mode: "flood_only",
    });
    draw(nq, fromDisk);
    await settle();
    const before = rateRows();
    expect(before[0]).toBe("Proboscidea | 51 of 217 species | 0.0116 species | 86.3 yr");
    // Testudines still shows K/Pg's 709, and is marked as behind.
    expect(before[1]).toContain("709 of 1,055");
    expect(container.querySelectorAll(".post-flood-rates tr.stale")).toHaveLength(2);
    await settleRates();
    expect(rateRows()[1]).toBe("Testudines | 105 of 1,055 species | 0.0239 species | 41.9 yr");
    expect(container.querySelectorAll(".post-flood-rates tr.stale")).toHaveLength(0);
  });

  it("follow the range policy", async () => {
    const nq = await source.calibrate({
      chronology: "masoretic", boundary: "nq", iceAge: "default", mode: "flood_only",
    });
    draw(nq, fromDisk);
    await settle();
    await choose(policy(), "minimum");
    await settleRates();
    expect(rateRows().slice(0, 2).map((r) => r.split(" | ")[1]))
      .toEqual(["62 of 217 species", "117 of 1,055 species"]);
  });

  it("include an uploaded file, and chart a clade when its row is clicked", async () => {
    await mount();
    await drop(new File([HAND_WRITTEN], "three rows.csv"));
    await settleRates();
    expect(rateRows()[3]).toBe("Hand-written your file | 1 of 3 ranges | 0.000227 ranges | 4,399 yr");
    const testudines = [...container.querySelectorAll(".post-flood-rates tbody button")]
      .find((b) => b.textContent === "Testudines")!;
    act(() => { testudines.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
    await settle();
    expect(title()).toBe("Testudines in young-earth time");
    expect(picker().value).toBe("testudines");
  });

  it("say which clade could not be loaded, and still give the others", async () => {
    await mount((key) => key === "ammonoidea"
      ? Promise.reject(new Error("HTTP 503"))
      : Promise.resolve(bundledDataset(key)));
    await settleRates();
    expect(rateRows()[2]).toBe("Ammonoidea | could not be loaded");
    expect(rateRows()[0]).toContain("217 of 217");
  });
});

describe("the binned rates", () => {
  const panelTitle = () => container.querySelector(".rate-panel h3")?.textContent;

  // happy-dom does not save files; the panel's own tests check what it saves.
  beforeEach(() => {
    vi.stubGlobal("URL", { ...URL, createObjectURL: () => "blob:fake", revokeObjectURL: () => {} });
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  });
  afterEach(async () => {
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("follow the chart's dataset and policy", async () => {
    await mount();
    expect(panelTitle()).toBe("When Proboscidea species appear and disappear");
    await choose(picker(), "ammonoidea");
    expect(panelTitle()).toBe("When Ammonoidea genera appear and disappear");
    expect(container.querySelector(".rate-hero")!.textContent).toBe("100%");
    await drop(new File([HAND_WRITTEN], "three rows.csv"));
    // The file states no rank: its rows are ranges, and it says so.
    expect(panelTitle()).toBe("When Hand-written ranges appear and disappear");
    expect(container.querySelector(".rate-panel")!.textContent)
      .toContain("This counts rows of unstated rank, not species.");
  });

  it("download what they show: its calibration, dataset and policy", async () => {
    await mount();
    await choose(picker(), "testudines");
    await choose(policy(), "minimum");
    await act(async () => {
      container.querySelector<HTMLButtonElement>(".rate-download button")!.click();
    });
    expect(downloads).toHaveLength(1);
    expect(downloads[0]).toMatchObject({ dataset: "Testudines", policy: "minimum", table: "bins" });
    expect(downloads[0].calibration).toBe(calibration);
  });
});
