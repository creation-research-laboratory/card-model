/**
 * The fossil chart, rendered: what reaches the screen for the bundled
 * datasets, and what the controls do to it.
 *
 * @vitest-environment happy-dom
 */

import { StrictMode, act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { TaxonRangeChart } from "./TaxonRangeChart.js";
import { PreferencesProvider, STORAGE_KEY } from "../ui/preferences.js";
import { parseDataset } from "../model/ranges.js";
import { bundledDataset, makeSource } from "../model/testData.js";
import type { Calibration, IntervalDataset, MappedSeries } from "../model/types.js";

const source = makeSource();

// Tells React these renders are wrapped in act(), so it flushes effects
// inside it and does not warn.
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  localStorage.clear();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

async function mapped(boundary: string, dataset: IntervalDataset) {
  const calibration: Calibration = await source.calibrate({
    chronology: "masoretic", boundary, iceAge: "default", mode: "flood_only",
  });
  const series: MappedSeries = await source.intervals(calibration, dataset);
  return { calibration, series, dataset };
}

function render(props: Awaited<ReturnType<typeof mapped>>, powerUser = false) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({ powerUser }));
  act(() => {
    root.render(
      <StrictMode>
        <PreferencesProvider>
          <TaxonRangeChart {...props} />
        </PreferencesProvider>
      </StrictMode>,
    );
  });
}

const svg = () => container.querySelector("svg[data-layout]")!;
const groupRows = () => [...container.querySelectorAll(".range-group")];
const memberLabels = () => [...container.querySelectorAll(".range-member-label")];
const button = (text: string) =>
  [...container.querySelectorAll("button")].find((b) => b.textContent === text)!;
const click = (el: Element) => act(() => {
  el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
});

describe("the bundled datasets", () => {
  it("collapses Testudines to its 47 families and splits at K/Pg", async () => {
    render(await mapped("kpg", bundledDataset("testudines")));
    expect(svg().getAttribute("data-layout")).toBe("split");
    expect(groupRows()).toHaveLength(47);
    expect(memberLabels()).toHaveLength(0);
    // Both phases drawn, so both are in the key.
    const key = container.querySelector(".legend")!.textContent!;
    expect(key).toContain("begins in the Flood");
    expect(key).toContain("begins after the Flood");
    // The two panels' titles, the post-Flood one on the suggested log scale.
    const titles = [...container.querySelectorAll(".axis-title")].map((t) => t.textContent);
    expect(titles).toEqual(["Days after the Flood began", "Years after the Flood ended (log)"]);
  });

  it("draws Ammonoidea inside the Flood alone at P-E", async () => {
    render(await mapped("pe", bundledDataset("ammonoidea")));
    expect(svg().getAttribute("data-layout")).toBe("flood");
    expect(container.querySelector(".legend")!.textContent).not.toContain("after the Flood");
  });

  it("expands a group on click and on Enter, and caps the list", async () => {
    render(await mapped("kpg", bundledDataset("ammonoidea")));
    const ammonitida = groupRows().find((g) => g.getAttribute("aria-label")!.startsWith("Ammonitida"))!;
    expect(ammonitida.getAttribute("aria-expanded")).toBe("false");
    click(ammonitida);
    expect(memberLabels()).toHaveLength(100);
    const more = container.querySelector(".range-more")!;
    expect(more.textContent).toBe("Show 100 more of the 1,261 not listed");
    click(more);
    expect(memberLabels()).toHaveLength(200);

    const ceratitida = groupRows().find((g) => g.getAttribute("aria-label")!.startsWith("Ceratitida"))!;
    act(() => {
      ceratitida.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
    expect(ceratitida.getAttribute("aria-expanded")).toBe("true");
    expect(memberLabels()).toHaveLength(300);
  });

  it("draws a single-interval genus as a point, not a bar", async () => {
    render(await mapped("kpg", bundledDataset("ammonoidea")));
    click(groupRows().find((g) => g.getAttribute("aria-label")!.startsWith("Ammonitida"))!);
    // Each listed member is either a point or a bar; the first hundred
    // Ammonitida include both.
    expect(container.querySelectorAll("circle").length).toBeGreaterThan(0);
    expect(container.querySelector(".legend")!.textContent)
      .toContain("one interval: no measurable duration");
  });
});

describe("the controls", () => {
  it("re-windows without asking the source again", async () => {
    render(await mapped("kpg", bundledDataset("testudines")));
    click(button("The Flood year"));
    expect(svg().getAttribute("data-layout")).toBe("flood");
    // Ranges that begin after the Flood are counted, not silently dropped.
    expect(container.textContent).toMatch(/fall outside this view, most of them after the Flood year/);
    click(button("Full timeline"));
    expect(svg().getAttribute("data-layout")).toBe("full");
    // One linear axis: no scale toggle to offer.
    expect(button("Log")).toBeUndefined();
  });

  it("switches one panel's scale and leaves the other", async () => {
    render(await mapped("kpg", bundledDataset("testudines")));
    const groups = [...container.querySelectorAll(".scale-control")];
    expect(groups.map((g) => g.querySelector(".scale-control-label")!.textContent))
      .toEqual(["Flood axis", "Post-Flood axis"]);
    const postLinear = [...groups[1].querySelectorAll("button")].find((b) => b.textContent === "Linear")!;
    click(postLinear);
    const titles = [...container.querySelectorAll(".axis-title")].map((t) => t.textContent);
    expect(titles).toEqual(["Days after the Flood began", "Years after the Flood ended"]);
  });

  it("says the positions are interpolated when they are", async () => {
    render(await mapped("kpg", bundledDataset("proboscidea")));
    expect(container.textContent).toContain("within 24 hours inside the Flood");
  });
});

describe("a small uploaded file", () => {
  const upload = parseDataset({
    schema: "card.ranges/1",
    label: "Hand-written",
    unit: "Ma",
    intervals: [
      { label: "Too old", fad_early: 700, fad_late: 690, lad_early: 680, lad_late: 670 },
      { label: "In the Flood", fad_early: 300, fad_late: 300, lad_early: 300, lad_late: 300 },
      { label: "After it", fad_early: 50, fad_late: 49, lad_early: 10, lad_late: 9 },
    ],
  });

  it("opens as a list, and accounts for a range the calibration cannot reach", async () => {
    render(await mapped("kpg", upload));
    // No groups: one row of "ungrouped", already open.
    expect(groupRows()).toHaveLength(1);
    expect(groupRows()[0].getAttribute("aria-expanded")).toBe("true");
    expect(memberLabels().map((l) => l.querySelector("title")!.textContent))
      .toEqual(["In the Flood", "After it", "Too old"]);
    expect(container.textContent).toContain("beyond this calibration’s range");
    expect(container.textContent).toMatch(/1 of 3 ranges first appear earlier than this calibration reaches/);
    expect(svg().getAttribute("data-layout")).toBe("split");
  });

  it("drops its notes for a power user, but not the row they describe", async () => {
    render(await mapped("kpg", upload), true);
    expect(container.querySelector(".notice")).toBeNull();
    expect(container.textContent).not.toMatch(/first appear earlier than this calibration reaches/);
    expect(container.textContent).not.toContain("Positions are interpolated");
    expect(container.textContent).toContain("beyond this calibration’s range");
    // The Flood year leaves "After it" outside the view, which everyone else
    // is told in a note.
    click(button("The Flood year"));
    expect(svg().getAttribute("data-layout")).toBe("flood");
    expect(container.querySelector(".notice")).toBeNull();
  });

  it("still tells a power user when a view has nothing to show", async () => {
    const tooOld = parseDataset({
      schema: "card.ranges/1", label: "Too old", unit: "Ma",
      intervals: [{ label: "Ancient", fad_early: 700, fad_late: 690, lad_early: 680, lad_late: 670 }],
    });
    const calibration = await source.calibrate({
      chronology: "masoretic", boundary: "kpg", iceAge: "default", mode: "flood_only",
    });
    const series = await source.intervals(calibration, tooOld, { extent: "full" });
    render({ calibration, series, dataset: tooOld }, true);
    click(button("Where the data is"));
    expect(container.querySelector(".notice")!.textContent).toMatch(/^Nothing to show here\. no interval reaches/);
  });
});
