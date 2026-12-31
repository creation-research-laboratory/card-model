#!/usr/bin/env python3
"""
Fetch fossil occurrences with coordinates from the Paleobiology Database and
write them in the interchange format `card.grid` reads (`card.occurrences/1`).

Run from anywhere:

    python analysis/tools/fetch_pbdb_occurrences.py              # every dataset in the spec
    python analysis/tools/fetch_pbdb_occurrences.py proboscidea  # one
    python analysis/tools/fetch_pbdb_occurrences.py --check      # offline: fail if a file is stale
    python analysis/tools/fetch_pbdb_occurrences.py --rebuild    # offline: rewrite from snapshots
    python analysis/tools/fetch_pbdb_occurrences.py --drift      # fetch fresh, report what moved

    # A variant that is not checked in -- Europe included, or no basis filter:
    python analysis/tools/fetch_pbdb_occurrences.py proboscidea \
        --continents AFR,ASI,EUR,NOA --out /tmp/proboscidea-eur.json
    python analysis/tools/fetch_pbdb_occurrences.py proboscidea \
        --basis-excluded '' --out /tmp/proboscidea-all-basis.json

**Why this is not `web/tools/fetch_pbdb.py`.** That tool reads
`taxa/list.json` and writes one bracketed range per taxon (`card.ranges/1`).
This one reads `occs/list.json` and writes one point per occurrence. Different
endpoint, different record shape, different snapshot; sharing a module would
mean one function with two disjoint halves. The conventions are deliberately
identical: a committed snapshot of the raw responses, a dataset file that is a
pure function of that snapshot and its spec entry, generated `filtering` /
`summary` / `review` blocks that cannot disagree with the rows, unknown keys
rejected, and the resolved taxon id checked against the clade the spec names.

**Why snapshots.** PBDB is edited continuously, so re-fetching never reproduces
a file. Each fetch stores the raw responses, gzipped, under
`analysis/data/pbdb/`, which makes `--check` offline and deterministic and a
failed build whenever the conversion or the spec changed and nobody rebuilt.
Changing a filter rebuilds from the same data (`--rebuild`) rather than quietly
also changing the data's vintage. `--drift` is the separate question of whether
PBDB has moved since.

**Why one request per continent.** PBDB assigns each collection a continent,
and asking for one continent at a time is what makes that assignment a recorded
fact per occurrence instead of something this tool infers from a country code.
PBDB splits Russia between ASI and EUR by location, which no country table can
do.

**What this does not do.** It computes no cells. A cell is a function of
`cell_degrees`, and `card.grid` owns that definition, so a dataset file
carrying cell counts would go stale whenever the grid changed. PBDB's field
names (`eag`, `lag`, `prc`, `tna`, `ids`, `rnk`, `cc2`, `oei`) appear in this
file and nowhere else, so the package never learns that PBDB exists.

Stdlib only.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
DATA = ANALYSIS / "data"
SPEC_NAME = "pbdb-occurrence-datasets.json"
SNAPSHOT_DIR = "pbdb"

API = "https://paleobiodb.org/data1.2"
SCHEMA = "card.occurrences/1"
SNAPSHOT_FORMAT = "pbdb-occ-snapshot/1"
# Deliberately generic: identifies the client without identifying who runs it.
USER_AGENT = "fetch_pbdb_occurrences.py (Python urllib)"
TIMEOUT_S = 300

#: PBDB's numeric rank codes a kept row may carry. A dataset at species rank
#: accepts subspecies too, since a subspecies identification is still a
#: species-level one for this purpose.
RANK_CODES = {"species": (2, 3), "genus": (5,)}

#: PBDB's continent codes. ATA/IOC/OCE hold no proboscideans but the tool is
#: not clade-specific, so they are listed and boxed like the rest.
CONTINENTS = ("AFR", "ASI", "ATA", "AUS", "EUR", "IOC", "NOA", "OCE", "SOA")

#: Coarse geographic bounds per continent, as (south, north, west, east) in
#: degrees. Three stated geographic facts, not derived from the data they
#: filter, and deliberately generous: the check they back catches wrong
#: hemispheres and transposed coordinates, which is the failure mode seen
#: (PBDB `occ:1601057`, a Pribilof Islands mammoth entered at 47.02N 7.13E),
#: and claims nothing finer. An occurrence outside the box of the continent it
#: was fetched under is corrupt, not unusual, so it is dropped and named.
CONTINENT_BOXES: Dict[str, Tuple[float, float, float, float]] = {
    "AFR": (-37.0, 38.0, -19.0, 52.0),
    "ASI": (-12.0, 82.0, 25.0, 180.0),
    "ATA": (-90.0, -58.0, -180.0, 180.0),
    "AUS": (-45.0, -9.0, 112.0, 154.0),
    "EUR": (34.0, 72.0, -32.0, 70.0),
    "IOC": (-60.0, 30.0, 20.0, 120.0),
    "NOA": (5.0, 84.0, -172.0, -52.0),
    "OCE": (-55.0, 30.0, 130.0, 180.0),
    "SOA": (-56.0, 13.0, -82.0, -34.0),
}

#: PBDB latlng_basis codes: the first character of `prc`. See
#: https://paleobiodb.org/data1.2/general/basis_precision_doc.html
BASIS_CODES = {
    "T": "stated in text",
    "L": "based on nearby landmark",
    "P": "based on political unit",
    "M": "estimated from map",
    "U": "unpublished field data",
}
#: What this tool writes where PBDB recorded no basis or no precision. A
#: missing basis is kept by default: it is absent metadata, not evidence of a
#: coarse coordinate, and dropping it would delete most of Africa.
UNKNOWN = "_"

#: The PBDB field holding the identification at a dataset's rank: `ids` is the
#: identified species epithet, `idg` the identified genus. The accepted name's
#: rank is not enough on its own -- a record identified as "? Serridentinus
#: sp." carries no species, however well its coordinates are known.
IDENT_FIELDS = {"species": "ids", "genus": "idg"}
#: Identification values that name nothing at that rank.
UNIDENTIFIED = frozenset({"sp.", "spp.", "indet.", "informal"})

SPEC_KEYS = {"label", "taxon_id", "taxon_name", "class", "rank", "continents",
             "basis_excluded", "cell_degrees"}
REQUIRED_SPEC_KEYS = SPEC_KEYS - {"class"}

#: Fields copied onto every output row, in output order.
ROW_FIELDS = ("id", "taxon_id", "taxon", "lat", "lng", "basis", "precision",
              "continent", "cc2", "early", "late", "interval")


class DatasetError(ValueError):
    """A spec, snapshot or response that cannot produce a trustworthy dataset."""


# --------------------------------------------------------------------- spec

def validate_spec(key: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    """Reject unknown keys and impossible values, the way `card.config` does."""
    unknown = set(spec) - SPEC_KEYS
    if unknown:
        raise DatasetError(f"{key}: unknown key(s) {sorted(unknown)}")
    missing = REQUIRED_SPEC_KEYS - set(spec)
    if missing:
        raise DatasetError(f"{key}: missing key(s) {sorted(missing)}")
    if not re.fullmatch(r"txn:\d+", str(spec["taxon_id"])):
        raise DatasetError(
            f"{key}: taxon_id must look like 'txn:43230', not {spec['taxon_id']!r}. "
            "Datasets are fetched by id because PBDB holds homonyms."
        )
    if spec["rank"] not in RANK_CODES:
        raise DatasetError(f"{key}: rank must be one of {sorted(RANK_CODES)}")
    continents = spec["continents"]
    if not isinstance(continents, list) or not continents:
        raise DatasetError(f"{key}: continents must be a non-empty list")
    bad = [c for c in continents if c not in CONTINENTS]
    if bad:
        raise DatasetError(
            f"{key}: unknown continent code(s) {bad}; PBDB uses {list(CONTINENTS)}")
    if sorted(continents) != continents:
        raise DatasetError(
            f"{key}: continents must be sorted, so the request order and the "
            f"snapshot cannot drift: {sorted(continents)}")
    if len(set(continents)) != len(continents):
        raise DatasetError(f"{key}: continents repeats a code")
    excluded = spec["basis_excluded"]
    if not isinstance(excluded, list):
        raise DatasetError(f"{key}: basis_excluded must be a list (possibly empty)")
    bad = [b for b in excluded if b not in BASIS_CODES]
    if bad:
        raise DatasetError(
            f"{key}: basis_excluded has unknown code(s) {bad}; PBDB uses "
            f"{sorted(BASIS_CODES)}. A record with no basis recorded cannot be "
            f"excluded here -- it is written as {UNKNOWN!r}, which is the "
            "absence of the field rather than a code, and it is always kept. "
            "See the spec file's comment for why.")
    degrees = spec["cell_degrees"]
    if not isinstance(degrees, (int, float)) or isinstance(degrees, bool) or degrees <= 0:
        raise DatasetError(f"{key}: cell_degrees must be a positive number")
    return spec


def load_spec(path: Path) -> Dict[str, Dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    unknown = set(doc) - {"$comment", "datasets"}
    if unknown:
        raise DatasetError(f"{path.name}: unknown key(s) {sorted(unknown)}")
    for key in doc["datasets"]:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            raise DatasetError(f"{path.name}: dataset key {key!r} must be lower_snake_case")
    return {k: validate_spec(k, v) for k, v in doc["datasets"].items()}


# ----------------------------------------------------------------- network

def _query(params: Dict[str, str]) -> str:
    return urllib.parse.urlencode(params, safe=":,")


def occs_url(spec: Dict[str, Any], continent: str) -> str:
    """Every occurrence of the clade on one continent, with coordinates.

    Rows are fetched unfiltered beyond the clade and the continent, and
    narrowed here rather than by PBDB, so the file can say how many were
    dropped and why. `datainfo` makes PBDB record its own license and access
    time in the response.
    """
    return f"{API}/occs/list.json?" + _query({
        "base_id": spec["taxon_id"], "continent": continent,
        "show": "coords,loc,class,ident,time", "limit": "all", "datainfo": "",
    }).rstrip("=")


def taxon_url(spec: Dict[str, Any]) -> str:
    """The clade itself, to confirm the id resolves to the clade the spec names."""
    return f"{API}/taxa/single.json?" + _query({
        "id": spec["taxon_id"], "show": "class", "datainfo": "",
    }).rstrip("=")


def _fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return response.read().decode("utf-8")
    except urllib.error.URLError as exc:
        raise DatasetError(f"could not fetch {url}: {exc}") from exc


def take_snapshot(spec: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Fetch the clade and one list per continent, keeping bodies verbatim."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "format": SNAPSHOT_FORMAT,
        "retrieved": stamp,
        "taxon_request": taxon_url(spec),
        "taxon_body": _fetch(taxon_url(spec)),
        "lists": {
            continent: {"request": occs_url(spec, continent),
                        "body": _fetch(occs_url(spec, continent))}
            for continent in spec["continents"]
        },
    }


def write_snapshot(path: Path, snapshot: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")
    # mtime=0 so the same snapshot always compresses to the same bytes.
    path.write_bytes(gzip.compress(payload, mtime=0))


def read_snapshot(path: Path) -> Dict[str, Any]:
    snapshot = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    if snapshot.get("format") != SNAPSHOT_FORMAT:
        raise DatasetError(f"{path.name}: not a {SNAPSHOT_FORMAT} file")
    return snapshot


# -------------------------------------------------------------- conversion

def _body(text: str, what: str) -> Dict[str, Any]:
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetError(f"{what}: PBDB did not return JSON ({exc})") from exc
    if "records" not in body:
        raise DatasetError(f"{what}: PBDB response has no records: {text[:200]}")
    return body


def verify_taxon(spec: Dict[str, Any], body: Dict[str, Any]) -> Dict[str, Any]:
    """The id must resolve to the clade the spec names, in the class it names.

    This is the homonym guard. `txn:43230` and `txn:328308` are both
    "Proboscidea"; only the class tells them apart, and the insect one has
    more occurrences, so a name query returns the wrong clade in silence.
    """
    records = body["records"]
    if len(records) != 1:
        raise DatasetError(
            f"{spec['taxon_id']}: expected one taxon, PBDB returned {len(records)}")
    taxon = records[0]
    if taxon.get("oid") != spec["taxon_id"] or taxon.get("nam") != spec["taxon_name"]:
        raise DatasetError(
            f"{spec['taxon_id']} resolves to {taxon.get('nam')!r} ({taxon.get('oid')}), "
            f"not {spec['taxon_name']!r}. Check the id."
        )
    if "class" in spec and taxon.get("cll") != spec["class"]:
        raise DatasetError(
            f"{spec['taxon_id']} ({taxon.get('nam')}) is in class {taxon.get('cll')!r}, "
            f"not {spec['class']!r}. PBDB holds homonyms; this is probably one."
        )
    return taxon


def _prc(record: Dict[str, Any]) -> Tuple[str, str]:
    """Split PBDB's two-character `prc` into (basis, precision).

    The first character is the basis and the second the precision; either may
    be absent. They are carried apart because the filter that matters acts on
    the basis alone, and a document that packed them could not express it.
    """
    code = str(record.get("prc") or "")
    basis = code[0:1] or UNKNOWN
    precision = code[1:2] or UNKNOWN
    return (basis if basis in BASIS_CODES else UNKNOWN), precision


def _coord(value: Any, what: str) -> float:
    """PBDB returns coordinates as strings; a non-numeric one is corrupt."""
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise DatasetError(f"{what}: coordinate {value!r} is not a number") from exc


def in_continent_box(continent: str, lat: float, lng: float) -> bool:
    """Is the point inside the coarse box for the continent it was fetched under?

    Unknown continents are not boxed, so a code this tool has no bounds for
    passes rather than silently emptying a dataset.
    """
    box = CONTINENT_BOXES.get(continent)
    if box is None:
        return True
    south, north, west, east = box
    return south <= lat <= north and west <= lng <= east


def convert(spec: Dict[str, Any], snapshot: Dict[str, Any],
            snapshot_ref: str) -> Dict[str, Any]:
    """Build the dataset document from a snapshot. Pure and deterministic."""
    taxon = verify_taxon(spec, _body(snapshot["taxon_body"], "taxon"))

    ranks = RANK_CODES[spec["rank"]]
    ident_field = IDENT_FIELDS[spec["rank"]]
    excluded = set(spec["basis_excluded"])
    dropped: Counter = Counter()
    outside_box: List[str] = []
    rows: List[Dict[str, Any]] = []
    licenses: set = set()
    records_seen = 0

    missing = [c for c in spec["continents"] if c not in snapshot.get("lists", {})]
    if missing:
        raise DatasetError(
            f"snapshot has no list for continent(s) {missing}; re-fetch it, "
            "a rebuild cannot add a request that was never made")

    for continent in spec["continents"]:
        entry = snapshot["lists"][continent]
        body = _body(entry["body"], f"{continent} list")
        if body.get("data_license"):
            licenses.add(body["data_license"])
        for record in body["records"]:
            records_seen += 1
            oid = record.get("oid")
            if record.get("rnk") not in ranks:
                dropped[f"accepted name not at {spec['rank']} rank"] += 1
                continue
            ident = record.get(ident_field)
            if not ident or str(ident) in UNIDENTIFIED:
                dropped[f"not identified to {spec['rank']}"] += 1
                continue
            basis, precision = _prc(record)
            if basis in excluded:
                dropped[f"coordinate basis {BASIS_CODES[basis]}"] += 1
                continue
            lat = _coord(record.get("lat"), str(oid))
            lng = _coord(record.get("lng"), str(oid))
            if not in_continent_box(continent, lat, lng):
                dropped["coordinates outside their continent"] += 1
                outside_box.append(f"{oid} ({record.get('cc2')} {lat:g},{lng:g})")
                continue
            early, late = float(record["eag"]), float(record["lag"])
            if not early >= late >= 0:
                dropped["age bracket runs backwards"] += 1
                continue
            rows.append({
                "id": oid,
                "taxon_id": record.get("tid"),
                "taxon": record.get("tna"),
                "lat": lat,
                "lng": lng,
                "basis": basis,
                "precision": precision,
                "continent": continent,
                "cc2": record.get("cc2"),
                "early": early,
                "late": late,
                "interval": record.get("oei"),
            })

    duplicate_ids = sorted(i for i, n in Counter(r["id"] for r in rows).items() if n > 1)
    if duplicate_ids:
        raise DatasetError(
            f"occurrence id(s) {duplicate_ids[:5]} appear in more than one "
            "continent's response; the continent is meant to partition them")

    rows.sort(key=lambda row: row["id"])
    taxa = sorted({row["taxon"] for row in rows})
    single_cc = Counter(row["cc2"] for row in rows)

    return {
        "$comment": [
            "Generated by analysis/tools/fetch_pbdb_occurrences.py from the",
            "snapshot named in `source`. Do not edit by hand:",
            "`fetch_pbdb_occurrences.py --check` fails when this file differs",
            "from what the tool builds from that snapshot.",
            "",
            "No cell-derived count appears here. A cell is a function of",
            "cell_degrees and card.grid owns that definition, so counts of",
            "cells or (taxon, cell) pairs would go stale whenever the grid",
            "changed. cell_degrees below is this dataset's declared intent.",
        ],
        "schema": SCHEMA,
        "label": spec["label"],
        "rank": spec["rank"],
        "unit": "Ma",
        "cell_degrees": spec["cell_degrees"],
        "source": {
            "name": "The Paleobiology Database",
            "url": "https://paleobiodb.org/",
            "license": sorted(licenses)[0] if licenses else None,
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "taxon_id": spec["taxon_id"],
            "taxon_name": spec["taxon_name"],
            "class": taxon.get("cll"),
            "requests": {c: occs_url(spec, c) for c in spec["continents"]},
            "retrieved": snapshot["retrieved"],
            "snapshot": snapshot_ref,
            "reviewed": False,
        },
        "filtering": {
            "records": records_seen,
            "continents": list(spec["continents"]),
            "basis_excluded": list(spec["basis_excluded"]),
            "dropped": dict(sorted(dropped.items())),
            "kept": len(rows),
        },
        "summary": {
            "taxa": len(taxa),
            "by_continent": dict(sorted(Counter(r["continent"] for r in rows).items())),
            "countries": len(single_cc),
            "basis": dict(sorted(Counter(r["basis"] for r in rows).items())),
            "precision": dict(sorted(Counter(r["precision"] for r in rows).items())),
            "oldest_early": max((r["early"] for r in rows), default=None),
            "youngest_late": min((r["late"] for r in rows), default=None),
            "lat_range": [min((r["lat"] for r in rows), default=None),
                          max((r["lat"] for r in rows), default=None)],
            "lng_range": [min((r["lng"] for r in rows), default=None),
                          max((r["lng"] for r in rows), default=None)],
        },
        "review": {
            # Dropped and named, the way fetch_pbdb.py names inconsistent
            # brackets: a coordinate outside its own continent is corrupt.
            "coordinates_outside_continent": sorted(outside_box),
            # The recommendation to keep these depends on how many there are,
            # so the count belongs in the file and not only in a plan.
            "unknown_basis": sum(1 for r in rows if r["basis"] == UNKNOWN),
            # A taxon in one country cannot show movement between countries,
            # which is the cheapest warning about what the data can support
            # that does not need a grid.
            "taxa_in_one_country": sum(
                1 for t in taxa
                if len({r["cc2"] for r in rows if r["taxon"] == t}) == 1),
            "taxa_on_two_or_more_continents": sorted(
                t for t in taxa
                if len({r["continent"] for r in rows if r["taxon"] == t}) >= 2),
        },
        "occurrences": [{k: row[k] for k in ROW_FIELDS} for row in rows],
    }


def render(doc: Dict[str, Any]) -> str:
    """Pretty header, then one occurrence per line so a re-fetch diffs by row."""
    head = {k: v for k, v in doc.items() if k != "occurrences"}
    text = json.dumps(head, indent=2, ensure_ascii=False)
    rows = doc["occurrences"]
    if not rows:
        return text[:-2] + ',\n  "occurrences": []\n}\n'
    body = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in rows)
    return text[:-2] + ',\n  "occurrences": [\n' + body + "\n  ]\n}\n"


# ---------------------------------------------------------------- the files

def paths_for(data_dir: Path, key: str) -> Tuple[Path, Path, str]:
    """Dataset file, snapshot file, and the snapshot as the dataset names it."""
    ref = f"{SNAPSHOT_DIR}/{key}-occs.snapshot.json.gz"
    return data_dir / f"{key}-occs.json", data_dir / ref, ref


def build(spec: Dict[str, Any], snapshot_path: Path, ref: str) -> str:
    snapshot = read_snapshot(snapshot_path)
    if snapshot["taxon_request"] != taxon_url(spec):
        raise DatasetError(
            f"{snapshot_path.name} was fetched with {snapshot['taxon_request']}, but "
            f"the spec now asks for {taxon_url(spec)}. Re-fetch it; a rebuild "
            "cannot change the request."
        )
    for continent in spec["continents"]:
        entry = snapshot.get("lists", {}).get(continent)
        if entry is None:
            raise DatasetError(
                f"{snapshot_path.name} has no list for {continent}; re-fetch it. "
                "A rebuild cannot add a request that was never made."
            )
        if entry["request"] != occs_url(spec, continent):
            raise DatasetError(
                f"{snapshot_path.name} fetched {continent} with {entry['request']}, "
                f"but the spec now asks for {occs_url(spec, continent)}. Re-fetch it."
            )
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
                f"{key}: {out.name} is missing; run fetch_pbdb_occurrences.py --rebuild")
        elif out.read_text(encoding="utf-8") != text:
            problems.append(
                f"{key}: {out.name} is stale; run fetch_pbdb_occurrences.py --rebuild")
    # Files nothing in the spec accounts for would ship without provenance.
    for path in sorted(data_dir.glob("*-occs.json")):
        if path.name[: -len("-occs.json")] not in specs:
            problems.append(f"{path.name}: not in {SPEC_NAME}")
    for path in sorted((data_dir / SNAPSHOT_DIR).glob("*-occs.snapshot.json.gz")):
        if path.name[: -len("-occs.snapshot.json.gz")] not in specs:
            problems.append(f"{SNAPSHOT_DIR}/{path.name}: not in {SPEC_NAME}")
    return problems


def report(key: str, doc: Dict[str, Any], limit: int = 6) -> str:
    """What was kept, what was dropped and why, and what needs a person."""
    f, s = doc["filtering"], doc["summary"]
    lines = [f"{key}: {f['kept']} of {f['records']} occurrences kept"
             f" ({doc['source']['taxon_id']}, {doc['source']['license']})"]
    for reason, n in f["dropped"].items():
        lines.append(f"    dropped {n:6d}  {reason}")
    lines.append(f"    {s['taxa']} {doc['rank']} in {s['countries']} countries; "
                 f"by continent {s['by_continent']}")
    lines.append(f"    {s['oldest_early']} to {s['youngest_late']} {doc['unit']}; "
                 f"lat {s['lat_range']}, lng {s['lng_range']}")
    lines.append(f"    basis {s['basis']}")
    for name, value in doc["review"].items():
        if isinstance(value, list) and value:
            shown = ", ".join(value[:limit])
            if len(value) > limit:
                shown += f", ... (+{len(value) - limit})"
            lines.append(f"    review: {name} ({len(value)}): {shown}")
        elif isinstance(value, int) and not isinstance(value, bool) and value:
            lines.append(f"    review: {name}: {value}")
    return "\n".join(lines)


def drift(old_text: str, new_doc: Dict[str, Any]) -> Dict[str, List[str]]:
    old = {row["id"]: row for row in json.loads(old_text)["occurrences"]}
    new = {row["id"]: row for row in new_doc["occurrences"]}

    def name(rows, i):
        return f"{rows[i]['id']} {rows[i]['taxon']}"

    return {
        "added": sorted(name(new, i) for i in new.keys() - old.keys()),
        "removed": sorted(name(old, i) for i in old.keys() - new.keys()),
        "changed": sorted(name(new, i) for i in new.keys() & old.keys()
                          if new[i] != old[i]),
    }


# ---------------------------------------------------------------------- CLI

def _adhoc_spec(args: argparse.Namespace, specs: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    if args.taxon_id:
        if not args.taxon_name:
            raise DatasetError("--taxon-id needs --taxon-name, which is checked against the id")
        spec: Dict[str, Any] = {
            "label": args.label or args.taxon_name,
            "taxon_id": args.taxon_id, "taxon_name": args.taxon_name,
            "rank": "species", "continents": ["AFR", "ASI", "NOA"],
            "basis_excluded": ["P"], "cell_degrees": 2,
        }
    elif len(args.datasets) == 1:
        spec = dict(specs[args.datasets[0]])
    else:
        raise DatasetError("--out needs exactly one dataset, or --taxon-id")
    for field in ("rank", "label"):
        if getattr(args, field):
            spec[field] = getattr(args, field)
    if args.continents is not None:
        spec["continents"] = sorted(c for c in args.continents.split(",") if c)
    if args.basis_excluded is not None:
        spec["basis_excluded"] = sorted(b for b in args.basis_excluded.split(",") if b)
    if args.cell_degrees is not None:
        spec["cell_degrees"] = args.cell_degrees
    return validate_spec("command line", spec)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("datasets", nargs="*",
                        help=f"keys from {SPEC_NAME} (default: all)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="offline; fail if any file is stale")
    mode.add_argument("--rebuild", action="store_true",
                      help="offline; rewrite files from snapshots")
    mode.add_argument("--drift", action="store_true",
                      help="fetch fresh and report changes; writes nothing")
    parser.add_argument("--out", type=Path,
                        help="write a variant here instead of analysis/data")
    parser.add_argument("--rank", choices=sorted(RANK_CODES))
    parser.add_argument("--continents",
                        help="comma-separated PBDB continent codes, e.g. AFR,ASI,EUR,NOA")
    parser.add_argument("--basis-excluded", dest="basis_excluded",
                        help="comma-separated latlng_basis codes to drop; "
                             "pass '' to keep every basis")
    parser.add_argument("--cell-degrees", dest="cell_degrees", type=float)
    parser.add_argument("--label")
    parser.add_argument("--taxon-id")
    parser.add_argument("--taxon-name")
    parser.add_argument("--data-dir", type=Path, default=DATA, help=argparse.SUPPRESS)
    parser.add_argument("--spec", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    spec_path = args.spec or (args.data_dir.parent / "tools" / SPEC_NAME)

    try:
        specs = load_spec(spec_path)
        unknown = [k for k in args.datasets if k not in specs]
        if unknown:
            raise DatasetError(f"not in {SPEC_NAME}: {', '.join(unknown)}")
        overriding = any((args.rank, args.continents is not None,
                          args.basis_excluded is not None, args.label,
                          args.cell_degrees is not None, args.taxon_id))

        if overriding and not args.out:
            raise DatasetError("a variant is not checked in: pass --out")
        if args.out:
            if args.check or args.rebuild or args.drift:
                raise DatasetError(
                    "--out fetches a variant; it does not combine with a mode")
            spec = _adhoc_spec(args, specs)
            snapshot = take_snapshot(spec)
            snap_path = args.out.with_name(
                args.out.name.removesuffix(".json") + ".snapshot.json.gz")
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
                print(f"{len(specs)} PBDB occurrence datasets match their snapshots")
            return 1 if problems else 0

        keys = args.datasets or list(specs)
        status = 0
        for key in keys:
            spec = specs[key]
            out, snap_path, ref = paths_for(args.data_dir, key)
            if args.rebuild:
                text = build(spec, snap_path, ref)
                out.write_text(text, encoding="utf-8")
                print(report(key, json.loads(text)))
                continue
            snapshot = take_snapshot(spec)
            doc = convert(spec, snapshot, ref)
            if args.drift:
                changes = drift(out.read_text(encoding="utf-8"), doc) if out.exists() else None
                if changes is None:
                    print(f"{key}: nothing checked in to compare against")
                    status = 1
                elif any(changes.values()):
                    status = 1
                    retrieved = json.loads(out.read_text())["source"]["retrieved"]
                    print(f"{key}: PBDB has changed since {retrieved}")
                    for kind, names in changes.items():
                        if names:
                            shown = ", ".join(names[:8])
                            print(f"    {kind} {len(names)}: {shown}"
                                  f"{' ...' if len(names) > 8 else ''}")
                else:
                    print(f"{key}: unchanged")
                continue
            write_snapshot(snap_path, snapshot)
            out.write_text(render(doc), encoding="utf-8")
            print(report(key, doc))
        return status
    except DatasetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
