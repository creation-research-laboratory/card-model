/**
 * The dataset control's parts: reading a file, the template it offers, what
 * it says about where a dataset came from, and the drop target.
 *
 * @vitest-environment happy-dom
 */

import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  DatasetDropTarget, DatasetUpload, MAX_UPLOAD_BYTES, TEMPLATE_CSV, UPLOAD_KEY,
  readDatasetFile, type UploadedDataset,
} from "./DatasetUpload.js";
import { PreferencesProvider, STORAGE_KEY } from "./preferences.js";
import { parseCsv } from "../model/ranges.js";
import { bundledDataset } from "../model/testData.js";
import { DatasetError } from "../model/types.js";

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
  localStorage.clear();
});

describe("reading a file", () => {
  it("parses it in the page, labelled by its name", async () => {
    const csv = "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma\nA,5,4,3,2\n";
    const first = await readDatasetFile(new File([csv], "my clade.csv"));
    const second = await readDatasetFile(new File([csv], "my clade.csv"));
    expect(first.dataset.label).toBe("my clade");
    expect(first.fileName).toBe("my clade.csv");
    expect(second.serial).toBeGreaterThan(first.serial);
  });

  it("refuses a file too large before reading it", async () => {
    const file = new File(["x"], "huge.csv");
    Object.defineProperty(file, "size", { value: MAX_UPLOAD_BYTES + 1 });
    const text = vi.spyOn(file, "text");
    await expect(readDatasetFile(file)).rejects.toThrow(/the limit is 10 MB/);
    expect(text).not.toHaveBeenCalled();
  });

  it("rejects with the package's prose", async () => {
    await expect(readDatasetFile(new File(["label,fad_early\n"], "x.csv")))
      .rejects.toThrow(DatasetError);
  });

  it("offers a template that is itself a valid file", () => {
    const dataset = parseCsv(TEMPLATE_CSV);
    expect(dataset.label).toBe("My dataset");
    expect(dataset.intervals.map((iv) => iv.label)).toEqual(["Taxon A", "Taxon B", "Taxon C"]);
    expect(dataset.groupRank).toBe("family");
  });
});

describe("the control", () => {
  const proboscidea = bundledDataset("proboscidea");
  const uploaded: UploadedDataset = {
    fileName: "mine.csv", serial: 1, dataset: parseCsv(TEMPLATE_CSV),
  };

  function render(props: Partial<Parameters<typeof DatasetUpload>[0]> = {}, powerUser = false) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ powerUser }));
    act(() => root.unmount());
    root = createRoot(container);
    act(() => {
      root.render(
        <PreferencesProvider>
          <DatasetUpload
            value="proboscidea" uploaded={null} onSelect={() => {}} onFiles={() => {}}
            problem={null} policy="midpoint" onPolicy={() => {}} shown={proboscidea}
            {...props}
          />
        </PreferencesProvider>,
      );
    });
  }
  const options = () => [...container.querySelectorAll("select[aria-label='Fossil dataset'] option")]
    .map((o) => o.textContent);

  it("names a bundled dataset's source and says it is provisional", () => {
    render();
    const note = container.querySelector(".dataset-note")!;
    expect(note.textContent).toMatch(/^The Paleobiology Database, retrieved 2026-\d\d-\d\d, Creative Commons CC0\./);
    expect(note.querySelector("a")!.getAttribute("href")).toBe("https://paleobiodb.org/");
    expect(note.querySelector(".badge.provisional")).not.toBeNull();
  });

  it("offers the upload beside the bundled clades once there is one", () => {
    render();
    expect(options()).toEqual(["Proboscidea (species)", "Testudines (species)", "Ammonoidea (genus)"]);
    render({ uploaded, value: UPLOAD_KEY, shown: uploaded.dataset });
    expect(options().at(-1)).toBe("My dataset (your file)");
    expect(container.querySelector(".dataset-note")!.textContent).toBe(
      "From mine.csv, read in this page: nothing was sent anywhere, and it is gone when you reload.");
  });

  it("names an upload's file to a power user, without the note", () => {
    render({ uploaded, value: UPLOAD_KEY, shown: uploaded.dataset }, true);
    expect(container.querySelector(".dataset-note")!.textContent).toBe("From mine.csv.");
    // A bundled dataset's source is provenance, not a note, and stays.
    render({}, true);
    expect(container.querySelector(".dataset-note")!.textContent).toMatch(/^The Paleobiology Database/);
  });

  it("does not link a URL an uploaded file supplies unless it is https", () => {
    const sourced = { ...proboscidea, source: { name: "Somewhere", url: "javascript:alert(1)" } };
    render({ shown: sourced });
    expect(container.querySelector(".dataset-note a")).toBeNull();
    expect(container.querySelector(".dataset-note")!.textContent).toBe("Somewhere.");
  });

  it("explains the policy, except to a power user", () => {
    render({ policy: "maximum" });
    expect(container.querySelector("#policy-help")!.textContent).toContain("at its longest");
    render({ policy: "maximum" }, true);
    expect(container.querySelector("#policy-help")).toBeNull();
    // The control itself stays.
    expect(container.querySelector<HTMLSelectElement>(".policy-field select")!.value).toBe("maximum");
  });

  it("hands a picked file over, and clears the input so it can be picked again", () => {
    const onFiles = vi.fn();
    render({ onFiles });
    const input = container.querySelector<HTMLInputElement>("input[type=file]")!;
    const click = vi.spyOn(input, "click").mockImplementation(() => {});
    act(() => {
      [...container.querySelectorAll("button")].find((b) => b.textContent === "Open a file…")!
        .dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });
    expect(click).toHaveBeenCalled();
    const file = new File(["x"], "x.csv");
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    // A file input reads as empty here whatever happens, so watch the write.
    const cleared = vi.spyOn(input, "value", "set");
    act(() => { input.dispatchEvent(new Event("change", { bubbles: true })); });
    expect(onFiles).toHaveBeenCalledWith([file]);
    expect(cleared).toHaveBeenCalledWith("");
  });

  it("shows a problem as an alert, naming the file", () => {
    render({ problem: { fileName: "bad.csv", message: "line 3: fad_late_ma is empty." } });
    const alert = container.querySelector("[role=alert]")!;
    expect(alert.textContent).toBe("Could not read bad.csv: line 3: fad_late_ma is empty.");
  });
});

describe("the drop target", () => {
  function render(onFiles = vi.fn()) {
    act(() => {
      root.render(
        <DatasetDropTarget onFiles={onFiles}>
          <p className="inner">chart</p>
        </DatasetDropTarget>,
      );
    });
    return onFiles;
  }
  function drag(type: string, target: Element, types = ["Files"], files: File[] = []) {
    const event = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(event, "dataTransfer", { value: { types, files, dropEffect: "none" } });
    act(() => { target.dispatchEvent(event); });
    return event;
  }
  const overlay = () => container.querySelector(".drop-overlay");

  it("shows where to drop while a file is held over it, through its children", () => {
    const onFiles = render();
    const target = container.querySelector(".drop-target")!;
    const inner = container.querySelector(".inner")!;
    drag("dragenter", target);
    drag("dragenter", inner);
    drag("dragleave", target);
    expect(overlay()).not.toBeNull();
    drag("dragleave", inner);
    expect(overlay()).toBeNull();

    const file = new File(["x"], "x.csv");
    drag("dragenter", inner);
    expect(drag("drop", inner, ["Files"], [file]).defaultPrevented).toBe(true);
    expect(onFiles).toHaveBeenCalledWith([file]);
    expect(overlay()).toBeNull();
  });

  it("ignores a drag that carries no file", () => {
    const onFiles = render();
    const target = container.querySelector(".drop-target")!;
    drag("dragenter", target, ["text/plain"]);
    expect(overlay()).toBeNull();
    expect(drag("drop", target, ["text/plain"]).defaultPrevented).toBe(false);
    expect(onFiles).not.toHaveBeenCalled();
  });

  it("stops a file dropped beside it from replacing the page", () => {
    render();
    expect(drag("drop", document.body).defaultPrevented).toBe(true);
    expect(drag("drop", document.body, ["text/plain"]).defaultPrevented).toBe(false);
  });
});
