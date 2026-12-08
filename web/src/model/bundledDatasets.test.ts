/**
 * The bundled datasets reach the browser through the registry, and through
 * the same parser an upload will.
 */

import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import registry from "../../data/pbdb-datasets.json";
import { BUNDLED_DATASETS, DEFAULT_DATASET, loadBundledDataset } from "./bundledDatasets.js";

const WEB = dirname(dirname(dirname(fileURLToPath(import.meta.url))));

/** Serves the files from disk, by the name in the hashed URL. */
const diskFetch = (async (url: string) => {
  const name = String(url).split("/").pop()!.replace(/\?.*$/, "");
  const body = readFileSync(join(WEB, "data", name), "utf8");
  return new Response(body, { status: 200 });
}) as typeof fetch;

describe("bundled datasets", () => {
  it("offers every registry entry, in registry order", () => {
    expect(BUNDLED_DATASETS.map((d) => d.key)).toEqual(Object.keys(registry.datasets));
    expect(BUNDLED_DATASETS.map((d) => d.label)).toEqual(["Proboscidea", "Testudines", "Ammonoidea"]);
    expect(BUNDLED_DATASETS.some((d) => d.key === DEFAULT_DATASET)).toBe(true);
  });

  it("parses a fetched file as an upload would be parsed", async () => {
    const d = await loadBundledDataset("ammonoidea", diskFetch);
    expect(d.intervals).toHaveLength(2836);
    expect(d.cladeExtinct).toBe(true);
    expect(d.rank).toBe("genus");
  });

  it("does not cache a failure", async () => {
    let calls = 0;
    const flaky = (async (url: string) => {
      calls++;
      return calls === 1 ? new Response("", { status: 503 }) : diskFetch(url);
    }) as typeof fetch;
    await expect(loadBundledDataset("testudines", flaky)).rejects.toThrow(/HTTP 503/);
    await expect(loadBundledDataset("testudines", flaky)).resolves.toMatchObject({ label: "Testudines" });
  });

  it("refuses a name it does not have", async () => {
    await expect(loadBundledDataset("trilobita")).rejects.toThrow(/no bundled dataset/);
  });
});
