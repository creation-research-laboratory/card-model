#!/usr/bin/env python3
"""
Reconstructed coastlines from the GPlates Web Service, as committed data.

A sibling of `fetch_pbdb_occurrences.py` and `fetch_pbdb.py`, built to the
same rules:

  * the raw responses are kept verbatim in a committed gzipped snapshot;
  * the dataset file is a pure function of that snapshot plus the spec, so
    `--check` can prove the checked-in file is current without a network;
  * `--rebuild` rebuilds from the snapshot, `--drift` asks whether the live
    service has changed, and `--out` fetches a variant that is not checked in.

**The model must match the occurrences.**  The ammonoid artifact draws these
coastlines under points reconstructed by the same service and the same model.
That is not a stylistic preference: PBDB publishes its own reconstruction
under the model name `scotese`, and for the Australian plate it disagrees
with this service's `paleomap` by up to 10 degrees of latitude -- five of the
2-degree cells the artifact grids on, which is the difference between a
fossil on a shelf and a fossil in open ocean.  Points and outlines therefore
come from one service, and `analysis/data/*-occs.json*` records the pairing in
its `paleomodel` block.

Licence.  The reconstructions are EarthByte Group data, CC BY 3.0 Unported,
which permits this redistribution with attribution; the attribution travels
in every dataset's `source` block.  The service's documentation site carries
a separate "all rights reserved" notice covering the site rather than the
data -- see `earthbyte.org/gplates-2-4-software-and-data-sets/`, which is the
page that states the licence.

Usage:

    python analysis/tools/fetch_paleocoastlines.py            # fetch all
    python analysis/tools/fetch_paleocoastlines.py --check    # offline
    python analysis/tools/fetch_paleocoastlines.py --rebuild  # from snapshot
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
DATA = ANALYSIS / "data"
SPEC_NAME = "paleocoastline-sets.json"
SNAPSHOT_DIR = "gplates"

GWS = "https://gws.gplates.org"
SCHEMA = "card.paleocoastlines/1"
SNAPSHOT_FORMAT = "gplates-coastline-snapshot/1"

USER_AGENT = "fetch_paleocoastlines.py (Python urllib)"
TIMEOUT_S = 300

#: Attempts per request, and the pause before each retry. The service is
#: free to use and occasionally answers 502 under load; backing off is both
#: the way to finish a multi-slice fetch and the polite response.
ATTEMPTS = 4
BACKOFF_S = (2.0, 8.0, 32.0)
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

SPEC_KEYS = {"label", "model", "anchor_plate", "ages", "tolerance",
             "min_extent", "precision"}
REQUIRED_SPEC_KEYS = {"label", "model", "ages", "tolerance"}


class DatasetError(ValueError):
    """A spec, snapshot or response that cannot produce a trustworthy dataset."""


# --------------------------------------------------------------------- spec

def validate_spec(key: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(spec, dict):
        raise DatasetError(f"{key}: a dataset entry must be an object")
    unknown = sorted(set(spec) - SPEC_KEYS)
    if unknown:
        raise DatasetError(
            f"{key}: unknown key(s) {', '.join(unknown)}; allowed: "
            f"{', '.join(sorted(SPEC_KEYS))}")
    absent = sorted(REQUIRED_SPEC_KEYS - set(spec))
    if absent:
        raise DatasetError(f"{key}: missing {', '.join(absent)}")
    if not isinstance(spec["label"], str) or not spec["label"]:
        raise DatasetError(f"{key}: label must be a non-empty string")
    if not isinstance(spec["model"], str) or not spec["model"]:
        raise DatasetError(f"{key}: model must name a GWS model")
    ages = spec["ages"]
    if not isinstance(ages, list) or not ages:
        raise DatasetError(f"{key}: ages must be a non-empty list")
    for age in ages:
        if isinstance(age, bool) or not isinstance(age, (int, float)) or age < 0:
            raise DatasetError(f"{key}: age {age!r} must be a number >= 0")
    if len(set(ages)) != len(ages):
        raise DatasetError(f"{key}: ages has duplicates")
    if list(ages) != sorted(ages, reverse=True):
        raise DatasetError(
            f"{key}: ages must run oldest first, so the file reads in the "
            "order the artifact animates")
    for name, low in (("tolerance", 0.0), ("min_extent", 0.0)):
        if name in spec:
            value = spec[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)) \
                    or value < low:
                raise DatasetError(f"{key}: {name} must be a number >= {low}")
    anchor = spec.get("anchor_plate", 0)
    if not isinstance(anchor, int) or isinstance(anchor, bool):
        raise DatasetError(f"{key}: anchor_plate must be an integer")
    precision = spec.get("precision", 2)
    if not isinstance(precision, int) or isinstance(precision, bool) \
            or not 0 <= precision <= 6:
        raise DatasetError(f"{key}: precision must be an integer 0..6")
    return spec


def load_spec(path: Path) -> Dict[str, Dict[str, Any]]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DatasetError(f"no spec file at {path}") from exc
    except json.JSONDecodeError as exc:
        raise DatasetError(f"{path.name} is not valid JSON ({exc})") from exc
    if "datasets" not in doc:
        raise DatasetError(f"{path.name} has no 'datasets' object")
    for key in doc["datasets"]:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            raise DatasetError(f"{path.name}: dataset key {key!r} must be lower_snake_case")
    return {k: validate_spec(k, v) for k, v in doc["datasets"].items()}


# ----------------------------------------------------------------- network

def coastlines_url(spec: Dict[str, Any], age: float) -> str:
    """The reconstructed coastlines of one time slice."""
    return f"{GWS}/reconstruct/coastlines/?" + urllib.parse.urlencode({
        "time": f"{age:g}",
        "model": spec["model"],
        "anchor_plate_id": str(spec.get("anchor_plate", 0)),
    })


def _fetch(url: str) -> str:
    """Fetch, retrying the failures that mean "try again later"."""
    last = ""
    for attempt in range(ATTEMPTS):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRY_STATUS:
                raise DatasetError(f"could not fetch {url}: {exc}") from exc
            last = str(exc)
        except (urllib.error.URLError, TimeoutError) as exc:
            last = str(exc)
        if attempt < len(BACKOFF_S):
            print(f"    retrying after {last} ({url})", file=sys.stderr)
            time.sleep(BACKOFF_S[attempt])
    raise DatasetError(
        f"could not fetch {url}: gave up after {ATTEMPTS} attempts, last {last}")


def take_snapshot(spec: Dict[str, Any],
                  now: Optional[datetime] = None) -> Dict[str, Any]:
    """One request per age, bodies kept verbatim."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "format": SNAPSHOT_FORMAT,
        "retrieved": stamp,
        "model": spec["model"],
        "anchor_plate_id": str(spec.get("anchor_plate", 0)),
        "slices": [
            {"age": float(age),
             "request": coastlines_url(spec, float(age)),
             "body": _fetch(coastlines_url(spec, float(age)))}
            for age in spec["ages"]
        ],
    }


def write_snapshot(path: Path, snapshot: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")
    # mtime=0 so the same snapshot always compresses to the same bytes.
    path.write_bytes(gzip.compress(payload, mtime=0))


def read_snapshot(path: Path) -> Dict[str, Any]:
    try:
        snapshot = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    except FileNotFoundError as exc:
        raise DatasetError(f"no snapshot at {path}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetError(f"{path.name} is not a readable snapshot ({exc})") from exc
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise DatasetError(
            f"{path.name} is format {snapshot.get('format')!r}, expected "
            f"{SNAPSHOT_FORMAT!r}")
    return snapshot


# ----------------------------------------------------------- simplification

Point = Tuple[float, float]


def _perpendicular(point: Point, start: Point, end: Point) -> float:
    """Distance from `point` to the segment start..end, in degrees."""
    (x, y), (x1, y1), (x2, y2) = point, start, end
    dx, dy = x2 - x1, y2 - y1
    if dx == 0.0 and dy == 0.0:
        return ((x - x1) ** 2 + (y - y1) ** 2) ** 0.5
    along = ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)
    along = max(0.0, min(1.0, along))
    return ((x - (x1 + along * dx)) ** 2 + (y - (y1 + along * dy)) ** 2) ** 0.5


def simplify(points: Sequence[Point], tolerance: float) -> List[Point]:
    """Douglas-Peucker, iterative.

    Iterative rather than recursive on purpose: a coastline ring runs to
    thousands of vertices and the recursive form hits Python's recursion
    limit on the worst of them, which would make the tool's output depend on
    an interpreter setting.
    """
    if tolerance <= 0.0 or len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        if last <= first + 1:
            continue
        worst, index = tolerance, -1
        for i in range(first + 1, last):
            distance = _perpendicular(points[i], points[first], points[last])
            if distance > worst:
                worst, index = distance, i
        if index >= 0:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))
    return [point for point, kept in zip(points, keep) if kept]


def outer_rings(body: Dict[str, Any], what: str) -> List[List[Point]]:
    """The outer ring of every polygon in a GeoJSON FeatureCollection.

    Outer rings only, as the artifact's modern coastline does: an inland sea
    drawn as a hole would need a fill rule the page does not have, and at
    these tolerances the holes are mostly below the simplification threshold
    anyway.
    """
    features = body.get("features")
    if not isinstance(features, list):
        raise DatasetError(f"{what}: response has no features")
    rings: List[List[Point]] = []
    for feature in features:
        geometry = (feature or {}).get("geometry") or {}
        kind = geometry.get("type")
        if kind == "Polygon":
            shapes = [geometry.get("coordinates")]
        elif kind == "MultiPolygon":
            shapes = geometry.get("coordinates") or []
        else:
            continue
        for shape in shapes:
            if not shape:
                continue
            rings.append([(float(x), float(y)) for x, y in shape[0]])
    if not rings:
        raise DatasetError(f"{what}: response has no polygons")
    return rings


def _extent(ring: Sequence[Point]) -> Tuple[float, float]:
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return max(xs) - min(xs), max(ys) - min(ys)


def slice_rings(spec: Dict[str, Any], body: Dict[str, Any],
                what: str) -> List[List[List[float]]]:
    """One time slice's rings, simplified, rounded and de-specked."""
    tolerance = float(spec["tolerance"])
    min_extent = float(spec.get("min_extent", 0.0))
    precision = int(spec.get("precision", 2))
    out: List[List[List[float]]] = []
    for ring in outer_rings(body, what):
        rounded = [(round(x, precision), round(y, precision)) for x, y in ring]
        reduced = simplify(rounded, tolerance)
        # Drop consecutive duplicates that rounding may have created.
        deduped: List[Point] = []
        for point in reduced:
            if not deduped or point != deduped[-1]:
                deduped.append(point)
        if len(deduped) < 4:
            continue
        width, height = _extent(deduped)
        if width < min_extent and height < min_extent:
            continue
        out.append([[x, y] for x, y in deduped])
    return out


# ---------------------------------------------------------------- the build

def convert(spec: Dict[str, Any], snapshot: Dict[str, Any],
            snapshot_ref: str) -> Dict[str, Any]:
    """Build the dataset document from a snapshot. Pure and deterministic."""
    wanted = [float(age) for age in spec["ages"]]
    have = {float(entry["age"]): entry for entry in snapshot.get("slices", ())}
    missing = [age for age in wanted if age not in have]
    if missing:
        raise DatasetError(
            f"snapshot has no slice for {missing}; re-fetch it, a rebuild "
            "cannot add a request that was never made")

    slices: List[Dict[str, Any]] = []
    for age in wanted:
        entry = have[age]
        what = f"{age:g} Ma"
        if entry["request"] != coastlines_url(spec, age):
            raise DatasetError(
                f"{what} was fetched with {entry['request']}, but the spec "
                f"now asks for {coastlines_url(spec, age)}. Re-fetch it.")
        try:
            body = json.loads(entry["body"])
        except json.JSONDecodeError as exc:
            raise DatasetError(
                f"{what}: the service did not return JSON ({exc})") from exc
        rings = slice_rings(spec, body, what)
        raw = outer_rings(body, what)
        slices.append({
            "age": age,
            "polygons": len(rings),
            "points": sum(len(r) for r in rings),
            "polygons_before_simplification": len(raw),
            "points_before_simplification": sum(len(r) for r in raw),
            "rings": rings,
        })

    return {
        "$comment": [
            "Generated by analysis/tools/fetch_paleocoastlines.py from the",
            "snapshot named in `source`. Do not edit by hand:",
            "`fetch_paleocoastlines.py --check` fails when this file differs",
            "from what the tool builds from that snapshot.",
            "",
            "`rings` are OUTER rings only, as [longitude, latitude] pairs in",
            "degrees, in the reconstruction's own frame. A ring may cross the",
            "antimeridian; splitting it is the drawing code's business, since",
            "where to split depends on the projection.",
            "",
            "These coastlines are only comparable with occurrences",
            "reconstructed by the same service and the same model. See the",
            "module docstring: the same model name at a different service",
            "moves the Australian plate by five grid cells.",
        ],
        "schema": SCHEMA,
        "label": spec["label"],
        "unit": "Ma",
        "model": spec["model"],
        "anchor_plate": spec.get("anchor_plate", 0),
        "source": {
            "name": "GPlates Web Service",
            "url": GWS,
            "provider": "EarthByte Group, The University of Sydney",
            "license": "Creative Commons Attribution 3.0 Unported",
            "license_url": "https://creativecommons.org/licenses/by/3.0/",
            "cite": "Please cite the references listed at "
                    "https://www.earthbyte.org/gplates-2-4-software-and-data-sets/",
            "requests": {f"{age:g}": coastlines_url(spec, age) for age in wanted},
            "retrieved": snapshot["retrieved"],
            "snapshot": snapshot_ref,
            "reviewed": False,
        },
        "simplification": {
            "algorithm": "Douglas-Peucker",
            "tolerance_degrees": float(spec["tolerance"]),
            "min_extent_degrees": float(spec.get("min_extent", 0.0)),
            "precision": int(spec.get("precision", 2)),
            "rings": "outer only",
        },
        "summary": {
            "slices": len(slices),
            "age_range": [max(wanted), min(wanted)],
            "polygons": sum(s["polygons"] for s in slices),
            "points": sum(s["points"] for s in slices),
            "points_before_simplification":
                sum(s["points_before_simplification"] for s in slices),
        },
        "slices": slices,
    }


def render(doc: Dict[str, Any]) -> str:
    """Pretty header, then one ring per line so a re-fetch diffs by ring."""
    head = {k: v for k, v in doc.items() if k != "slices"}
    text = json.dumps(head, indent=2, ensure_ascii=False)
    blocks = []
    for entry in doc["slices"]:
        meta = {k: v for k, v in entry.items() if k != "rings"}
        lines = ",\n".join(
            "        " + json.dumps(ring, separators=(",", " "))
            for ring in entry["rings"])
        head_text = json.dumps(meta, ensure_ascii=False)[1:-1]
        blocks.append("    {" + head_text + ',\n     "rings": [\n'
                      + lines + "\n    ]}")
    return text[:-2] + ',\n  "slices": [\n' + ",\n".join(blocks) + "\n  ]\n}\n"


def paths_for(data_dir: Path, key: str) -> Tuple[Path, Path, str]:
    """Dataset file, snapshot file, and the snapshot as the dataset names it."""
    ref = f"{SNAPSHOT_DIR}/{key}-coastlines.snapshot.json.gz"
    return data_dir / f"{key}-coastlines.json", data_dir / ref, ref


def build(spec: Dict[str, Any], snapshot_path: Path, ref: str) -> str:
    snapshot = read_snapshot(snapshot_path)
    if snapshot.get("model") != spec["model"] or \
            snapshot.get("anchor_plate_id") != str(spec.get("anchor_plate", 0)):
        raise DatasetError(
            f"{snapshot_path.name} was fetched for model "
            f"{snapshot.get('model')!r} anchor {snapshot.get('anchor_plate_id')!r}, "
            f"but the spec now asks for {spec['model']!r} anchor "
            f"{spec.get('anchor_plate', 0)!r}. Re-fetch it; a rebuild cannot "
            "change the rotation.")
    return render(convert(spec, snapshot, ref))


def check(data_dir: Path) -> List[str]:
    """Every problem with the checked-in datasets, offline. Empty means current."""
    specs = load_spec(data_dir.parent / "tools" / SPEC_NAME)
    problems: List[str] = []
    for key, spec in specs.items():
        out, snap, ref = paths_for(data_dir, key)
        if not snap.exists():
            problems.append(f"{key}: no snapshot at {ref}; fetch it")
            continue
        try:
            text = build(spec, snap, ref)
        except DatasetError as exc:
            problems.append(f"{key}: {exc}")
            continue
        if not out.exists():
            problems.append(
                f"{key}: {out.name} is missing; run fetch_paleocoastlines.py --rebuild")
        elif out.read_text(encoding="utf-8") != text:
            problems.append(
                f"{key}: {out.name} is stale; run fetch_paleocoastlines.py --rebuild")
    for path in sorted(data_dir.glob("*-coastlines.json")):
        if path.name[: -len("-coastlines.json")] not in specs:
            problems.append(f"{path.name}: not in {SPEC_NAME}")
    snapshot_dir = data_dir / SNAPSHOT_DIR
    if snapshot_dir.exists():
        for path in sorted(snapshot_dir.glob("*-coastlines.snapshot.json.gz")):
            if path.name[: -len("-coastlines.snapshot.json.gz")] not in specs:
                problems.append(f"{SNAPSHOT_DIR}/{path.name}: not in {SPEC_NAME}")
    return problems


def report(key: str, doc: Dict[str, Any]) -> str:
    summary, simplification = doc["summary"], doc["simplification"]
    old, new = summary["points_before_simplification"], summary["points"]
    lines = [
        f"{key}: {summary['slices']} slices, "
        f"{summary['age_range'][0]:g} to {summary['age_range'][1]:g} Ma "
        f"({doc['model']}, anchor {doc['anchor_plate']})",
        f"    {summary['polygons']} polygons, {new} points "
        f"(from {old}, {100 * new / old:.1f}% kept at "
        f"{simplification['tolerance_degrees']:g} degrees)",
    ]
    for entry in doc["slices"]:
        lines.append(
            f"    {entry['age']:>7g} Ma  {entry['polygons']:>4} polygons  "
            f"{entry['points']:>6} points  "
            f"(from {entry['points_before_simplification']})")
    return "\n".join(lines)


def drift(old_text: str, new_doc: Dict[str, Any]) -> Dict[str, Any]:
    """What a fresh fetch would change in the checked-in file."""
    old = json.loads(old_text)
    old_by_age = {s["age"]: s for s in old["slices"]}
    new_by_age = {s["age"]: s for s in new_doc["slices"]}
    moved = sorted(age for age in old_by_age.keys() & new_by_age.keys()
                   if old_by_age[age]["rings"] != new_by_age[age]["rings"])
    return {
        "added": sorted(new_by_age.keys() - old_by_age.keys()),
        "removed": sorted(old_by_age.keys() - new_by_age.keys()),
        "changed": moved,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("datasets", nargs="*", help="dataset keys; default all")
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--check", action="store_true",
                        help="offline: are the checked-in files current?")
    parser.add_argument("--rebuild", action="store_true",
                        help="rebuild datasets from their snapshots")
    parser.add_argument("--drift", action="store_true",
                        help="fetch and report what has changed, writing nothing")
    parser.add_argument("-o", "--out", type=Path,
                        help="fetch one variant to this path, checked in nowhere")
    parser.add_argument("--model", help="with --out: override the model")
    parser.add_argument("--ages", help="with --out: comma-separated ages")
    parser.add_argument("--tolerance", type=float,
                        help="with --out: override the simplification tolerance")
    args = parser.parse_args(argv)

    try:
        specs = load_spec(args.data_dir.parent / "tools" / SPEC_NAME)

        if args.out:
            if args.check or args.rebuild or args.drift:
                raise DatasetError(
                    "--out fetches a variant; it does not combine with a mode")
            if len(args.datasets) != 1:
                raise DatasetError("--out needs exactly one dataset key to vary")
            spec = dict(specs[args.datasets[0]])
            if args.model:
                spec["model"] = args.model
            if args.ages:
                spec["ages"] = sorted(
                    (float(a) for a in args.ages.split(",")), reverse=True)
            if args.tolerance is not None:
                spec["tolerance"] = args.tolerance
            spec = validate_spec(args.datasets[0], spec)
            snapshot = take_snapshot(spec)
            snap_path = args.out.with_name(
                args.out.name.removesuffix(".json") + ".snapshot.json.gz")
            # Written before the conversion: the snapshot is the expensive
            # half and a bug in convert() must not cost a re-fetch.
            write_snapshot(snap_path, snapshot)
            doc = convert(spec, snapshot, snap_path.name)
            args.out.write_text(render(doc), encoding="utf-8")
            print(report(args.out.name, doc))
            return 0

        if args.check:
            problems = check(args.data_dir)
            for problem in problems:
                print(f"STALE  {problem}", file=sys.stderr)
            if not problems:
                print(f"{len(specs)} paleocoastline datasets match their snapshots")
            return 1 if problems else 0

        status = 0
        for key in (args.datasets or list(specs)):
            spec = specs[key]
            out, snap_path, ref = paths_for(args.data_dir, key)
            if args.rebuild:
                text = build(spec, snap_path, ref)
                out.write_text(text, encoding="utf-8")
                print(report(key, json.loads(text)))
                continue
            snapshot = take_snapshot(spec)
            if not args.drift:
                write_snapshot(snap_path, snapshot)
            doc = convert(spec, snapshot, ref)
            if args.drift:
                if not out.exists():
                    print(f"{key}: nothing checked in to compare against")
                    status = 1
                    continue
                changes = drift(out.read_text(encoding="utf-8"), doc)
                if any(changes.values()):
                    status = 1
                    print(f"{key}: the service has changed since "
                          f"{json.loads(out.read_text())['source']['retrieved']}")
                    for kind, ages in changes.items():
                        if ages:
                            print(f"    {kind} {len(ages)}: "
                                  + ", ".join(f"{a:g}" for a in ages[:8]))
                else:
                    print(f"{key}: unchanged")
                continue
            out.write_text(render(doc), encoding="utf-8")
            print(report(key, doc))
        return status
    except DatasetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
