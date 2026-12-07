#!/usr/bin/env python3
"""
Fetch fossil first/last-appearance data from the Paleobiology Database and
write it in the interchange format the CARD front end reads (`card.ranges/1`).

Run from anywhere:

    python web/tools/fetch_pbdb.py                  # fetch every dataset in the spec
    python web/tools/fetch_pbdb.py ammonoidea       # fetch one
    python web/tools/fetch_pbdb.py --check          # offline: fail if a file is stale
    python web/tools/fetch_pbdb.py --rebuild        # offline: rewrite files from snapshots
    python web/tools/fetch_pbdb.py --drift          # fetch fresh, report what PBDB changed

    # A variant that is not checked in -- species-rank ammonoids, say:
    python web/tools/fetch_pbdb.py ammonoidea --rank species --out /tmp/ammonoidea-species.json
    # Or a clade the spec does not know (take the id from a `taxa/list.json?match_name=` query):
    python web/tools/fetch_pbdb.py --taxon-id txn:36582 --taxon-name Crocodylia --out /tmp/croc.json

**Why snapshots.** PBDB is edited continuously, so re-fetching never
reproduces a file. Each fetch therefore stores the raw responses, gzipped,
under `web/data/pbdb/`, and every dataset file is a pure function of its
snapshot and its spec entry. That makes `--check` what
`generate_precomputed.py --check` is: offline, deterministic, and a failed
build whenever the conversion or the spec changed and nobody rebuilt. Changing
a filter rebuilds from the same data (`--rebuild`) instead of quietly also
changing the data's vintage. `--drift` is the separate question of whether
PBDB has moved since the snapshot was taken.

**What this does not do.** It chooses no range. The four bracket bounds are
copied verbatim, exactly as PBDB returned them, and the range policy belongs
to `card.ranges`. PBDB's field names (`fea`, `fla`, `lea`, `lla`, `tdf`, `ext`,
`noc`) appear in this file and nowhere else, so the package never learns that
PBDB exists, just as it knows nothing about the ICS chart.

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
WEB = HERE.parent
DATA = WEB / "data"
SPEC_NAME = "pbdb-datasets.json"
SNAPSHOT_DIR = "pbdb"

API = "https://paleobiodb.org/data1.2"
SCHEMA = "card.ranges/1"
SNAPSHOT_FORMAT = "pbdb-snapshot/1"
# Deliberately generic: identifies the client without identifying who runs it.
USER_AGENT = "fetch_pbdb.py (Python urllib)"
TIMEOUT_S = 300

#: PBDB's numeric rank codes for the ranks a dataset's rows may have.
RANK_CODES = {"species": 3, "genus": 5}
#: Rank a row can be grouped by, and the PBDB field naming that taxon.
GROUP_FIELDS = {"genus": "gnl", "family": "fml", "order": "odl", "class": "cll"}
#: Low to high, to check that a dataset groups by a rank above its rows'.
RANK_ORDER = ("species", "genus", "family", "order", "class")
#: What PBDB writes where a taxon has no assignment at that rank.
PLACEHOLDERS = frozenset({
    "NO_GENUS_SPECIFIED", "NO_FAMILY_SPECIFIED",
    "NO_ORDER_SPECIFIED", "NO_CLASS_SPECIFIED",
})
#: Base of the Quaternary, Ma. A row flagged extant whose last-appearance
#: bracket ends before this is listed for review. It is not corrected, because
#: the test cannot tell a bad flag from a living taxon with an older fossil record.
QUATERNARY_BASE_MA = 2.58

SPEC_KEYS = {"label", "taxon_id", "taxon_name", "class", "rank", "group_rank",
             "clade_extinct"}
REQUIRED_SPEC_KEYS = SPEC_KEYS - {"class"}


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
    if spec["group_rank"] not in GROUP_FIELDS:
        raise DatasetError(f"{key}: group_rank must be one of {sorted(GROUP_FIELDS)}")
    if RANK_ORDER.index(spec["group_rank"]) <= RANK_ORDER.index(spec["rank"]):
        raise DatasetError(
            f"{key}: group_rank {spec['group_rank']!r} must be above rank {spec['rank']!r}"
        )
    if not isinstance(spec["clade_extinct"], bool):
        raise DatasetError(f"{key}: clade_extinct must be true or false")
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


def list_url(spec: Dict[str, Any]) -> str:
    """Every name at the dataset's rank under the clade, synonyms included.

    Synonyms are fetched and dropped here rather than excluded by PBDB, so
    the file can say how many were dropped and why. `datainfo` makes PBDB
    record its own license and access time in the response.
    """
    return f"{API}/taxa/list.json?" + _query({
        "base_id": spec["taxon_id"], "rank": spec["rank"],
        "show": "app,class", "limit": "all", "datainfo": "",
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
    """Fetch both responses and keep their bodies verbatim, as text."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "format": SNAPSHOT_FORMAT,
        "retrieved": stamp,
        "taxon_request": taxon_url(spec),
        "taxon_body": _fetch(taxon_url(spec)),
        "list_request": list_url(spec),
        "list_body": _fetch(list_url(spec)),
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
    "Proboscidea"; only the class tells them apart.
    """
    records = body["records"]
    if len(records) != 1:
        raise DatasetError(f"{spec['taxon_id']}: expected one taxon, PBDB returned {len(records)}")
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


def _extant(flag: Any) -> Optional[bool]:
    return True if flag == "1" else False if flag == "0" else None


def _brackets_consistent(fea: float, fla: float, lea: float, lla: float) -> bool:
    """PBDB derives the brackets from occurrence ages so that all of these
    hold by construction. A row breaking one is corrupt, not unusual."""
    return fea >= fla >= lla >= 0 and fea >= lea >= lla


def convert(spec: Dict[str, Any], snapshot: Dict[str, Any],
            snapshot_ref: str) -> Dict[str, Any]:
    """Build the dataset document from a snapshot. Pure and deterministic."""
    taxon_body = _body(snapshot["taxon_body"], "taxon")
    taxon = verify_taxon(spec, taxon_body)
    list_body = _body(snapshot["list_body"], "list")
    records: List[Dict[str, Any]] = list_body["records"]

    rank_code = RANK_CODES[spec["rank"]]
    group_field = GROUP_FIELDS[spec["group_rank"]]
    dropped: Counter = Counter()
    overridden: List[str] = []
    inconsistent: List[str] = []
    rows: List[Dict[str, Any]] = []

    for r in records:
        if r.get("rnk") != rank_code:
            dropped[f"not at {spec['rank']} rank"] += 1
            continue
        if "tdf" in r:
            # Junior synonyms carry their senior name's dates exactly, so
            # keeping them would count one taxon twice. The other statuses
            # (nomen dubium and friends) are not valid taxa at all.
            dropped[r["tdf"]] += 1
            continue
        bounds = [r.get(k) for k in ("fea", "fla", "lea", "lla")]
        if any(b is None for b in bounds):
            dropped["no appearance data"] += 1
            continue
        if not _brackets_consistent(*(float(b) for b in bounds)):
            dropped["inconsistent appearance brackets"] += 1
            inconsistent.append(r["nam"])
            continue

        group = r.get(group_field)
        # A taxon placed directly in the clade has no group at a rank below
        # it, which PBDB reports as the clade's own name (15 ammonoid genera
        # have order "Ammonoidea").
        if not group or group in PLACEHOLDERS or group == spec["taxon_name"]:
            group = None

        extant = _extant(r.get("ext"))
        if spec["clade_extinct"]:
            if extant:
                overridden.append(r["nam"])
            extant = False

        rows.append({
            "id": r["oid"],
            "label": r["nam"],
            "group": group,
            # Verbatim: no range is chosen here, and no rounding happens.
            "fad_early": r["fea"],
            "fad_late": r["fla"],
            "lad_early": r["lea"],
            "lad_late": r["lla"],
            "occurrences": r.get("noc"),
            "extant": extant,
        })

    rows.sort(key=lambda row: (row["label"], row["id"]))
    labels = Counter(row["label"] for row in rows)

    return {
        "$comment": [
            "Generated by web/tools/fetch_pbdb.py from the snapshot named in",
            "`source`. Do not edit by hand: `fetch_pbdb.py --check` fails when",
            "this file differs from what the tool builds from that snapshot.",
            "",
            "Ages are secular AGEs in `unit`. Each row carries PBDB's",
            "first-appearance bracket (fad_early, fad_late) and last-appearance",
            "bracket (lad_early, lad_late) verbatim; no range has been chosen.",
            "`review` lists rows a person should look at before trusting them.",
        ],
        "schema": SCHEMA,
        "label": spec["label"],
        "rank": spec["rank"],
        "group_rank": spec["group_rank"],
        "clade_extinct": spec["clade_extinct"],
        "unit": "Ma",
        "source": {
            "name": list_body.get("data_provider", "The Paleobiology Database"),
            "url": "https://paleobiodb.org/",
            "license": list_body.get("data_license"),
            "license_url": list_body.get("license_url"),
            "taxon_id": spec["taxon_id"],
            "taxon_name": spec["taxon_name"],
            "class": taxon.get("cll"),
            "request": snapshot["list_request"],
            "retrieved": snapshot["retrieved"],
            "snapshot": snapshot_ref,
            "reviewed": False,
        },
        "filtering": {
            "records": len(records),
            "dropped": dict(sorted(dropped.items())),
            "kept": len(rows),
        },
        "summary": {
            "extant": sum(1 for row in rows if row["extant"] is True),
            "extinct": sum(1 for row in rows if row["extant"] is False),
            "extant_unknown": sum(1 for row in rows if row["extant"] is None),
            "single_occurrence": sum(1 for row in rows if row["occurrences"] == 1),
            # Both brackets identical: the taxon is known from one bin, so its
            # origination and extinction cannot be told apart.
            "one_bin": sum(1 for row in rows
                           if (row["fad_early"], row["fad_late"]) ==
                              (row["lad_early"], row["lad_late"])),
            "groups": len({row["group"] for row in rows if row["group"] is not None}),
            "ungrouped": sum(1 for row in rows if row["group"] is None),
            "oldest_fad_early": max((row["fad_early"] for row in rows), default=None),
            "youngest_lad_late": min((row["lad_late"] for row in rows), default=None),
        },
        "review": {
            # PBDB's own flag on the clade, overridden by clade_extinct.
            "clade_extant_overridden": bool(spec["clade_extinct"] and taxon.get("ext") == "1"),
            "extant_overridden": sorted(overridden),
            "extant_with_pre_quaternary_lad": sorted(
                row["label"] for row in rows
                if row["extant"] is True and float(row["lad_late"]) > QUATERNARY_BASE_MA),
            # The lla = 0 artifact: an extinct taxon whose last bin is open to
            # the present, which a maximum-extent range would carry to 0 Ma.
            "extinct_with_lad_open_to_present": sorted(
                row["label"] for row in rows
                if row["extant"] is False and float(row["lad_late"]) == 0.0),
            "duplicate_labels": sorted(label for label, n in labels.items() if n > 1),
            "inconsistent_brackets": sorted(inconsistent),
        },
        "intervals": rows,
    }


def render(doc: Dict[str, Any]) -> str:
    """Pretty header, then one interval per line so a re-fetch diffs by row."""
    head = {k: v for k, v in doc.items() if k != "intervals"}
    text = json.dumps(head, indent=2, ensure_ascii=False)
    rows = doc["intervals"]
    if not rows:
        return text[:-2] + ',\n  "intervals": []\n}\n'
    body = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in rows)
    return text[:-2] + ',\n  "intervals": [\n' + body + "\n  ]\n}\n"


# ---------------------------------------------------------------- the files

def paths_for(data_dir: Path, key: str) -> Tuple[Path, Path, str]:
    """Dataset file, snapshot file, and the snapshot as the dataset names it."""
    ref = f"{SNAPSHOT_DIR}/{key}.snapshot.json.gz"
    return data_dir / f"{key}-pbdb.json", data_dir / ref, ref


def build(spec: Dict[str, Any], snapshot_path: Path, ref: str) -> str:
    snapshot = read_snapshot(snapshot_path)
    for field, expected in (("list_request", list_url(spec)), ("taxon_request", taxon_url(spec))):
        if snapshot[field] != expected:
            raise DatasetError(
                f"{snapshot_path.name} was fetched with {snapshot[field]}, but the spec "
                f"now asks for {expected}. Re-fetch it; a rebuild cannot change the request."
            )
    return render(convert(spec, snapshot, ref))


def check(data_dir: Path) -> List[str]:
    """Every problem with the checked-in datasets, offline. Empty means current."""
    specs = load_spec(data_dir / SPEC_NAME)
    problems: List[str] = []
    for key, spec in specs.items():
        out, snap, ref = paths_for(data_dir, key)
        if not snap.exists():
            problems.append(f"{key}: no snapshot at {snap.relative_to(data_dir)}; fetch it")
            continue
        try:
            text = build(spec, snap, ref)
        except DatasetError as exc:
            problems.append(f"{key}: {exc}")
            continue
        if not out.exists():
            problems.append(f"{key}: {out.name} is missing; run fetch_pbdb.py --rebuild")
        elif out.read_text(encoding="utf-8") != text:
            problems.append(f"{key}: {out.name} is stale; run fetch_pbdb.py --rebuild")
    # Files nothing in the spec accounts for would ship without provenance.
    for path in sorted(data_dir.glob("*-pbdb.json")):
        if path.name[: -len("-pbdb.json")] not in specs:
            problems.append(f"{path.name}: not in {SPEC_NAME}")
    for path in sorted((data_dir / SNAPSHOT_DIR).glob("*.snapshot.json.gz")):
        if path.name[: -len(".snapshot.json.gz")] not in specs:
            problems.append(f"{SNAPSHOT_DIR}/{path.name}: not in {SPEC_NAME}")
    return problems


def report(key: str, doc: Dict[str, Any], limit: int = 6) -> str:
    """What was kept, what was dropped and why, and what needs a person."""
    f, s = doc["filtering"], doc["summary"]
    lines = [f"{key}: {f['kept']} of {f['records']} {doc['rank']} records kept"
             f" ({doc['source']['taxon_id']}, {doc['source']['license']})"]
    for reason, n in f["dropped"].items():
        lines.append(f"    dropped {n:6d}  {reason}")
    lines.append(f"    extant {s['extant']}, extinct {s['extinct']}, unknown {s['extant_unknown']}; "
                 f"one-bin {s['one_bin']}; single-occurrence {s['single_occurrence']}; "
                 f"{s['groups']} groups by {doc['group_rank']}, {s['ungrouped']} ungrouped")
    for name, value in doc["review"].items():
        if value is True:
            lines.append(f"    review: {name}")
        elif isinstance(value, list) and value:
            shown = ", ".join(value[:limit]) + (f", ... (+{len(value) - limit})" if len(value) > limit else "")
            lines.append(f"    review: {name} ({len(value)}): {shown}")
    return "\n".join(lines)


def drift(old_text: str, new_doc: Dict[str, Any]) -> Dict[str, List[str]]:
    old = {row["id"]: row for row in json.loads(old_text)["intervals"]}
    new = {row["id"]: row for row in new_doc["intervals"]}
    return {
        "added": sorted(new[i]["label"] for i in new.keys() - old.keys()),
        "removed": sorted(old[i]["label"] for i in old.keys() - new.keys()),
        "changed": sorted(new[i]["label"] for i in new.keys() & old.keys() if new[i] != old[i]),
    }


# ---------------------------------------------------------------------- CLI

def _adhoc_spec(args: argparse.Namespace, specs: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    if args.taxon_id:
        if not args.taxon_name:
            raise DatasetError("--taxon-id needs --taxon-name, which is checked against the id")
        spec: Dict[str, Any] = {
            "label": args.label or args.taxon_name, "taxon_id": args.taxon_id,
            "taxon_name": args.taxon_name, "rank": "species", "group_rank": "family",
            "clade_extinct": False,
        }
    elif len(args.datasets) == 1:
        spec = dict(specs[args.datasets[0]])
    else:
        raise DatasetError("--out needs exactly one dataset, or --taxon-id")
    for field in ("rank", "group_rank", "label"):
        if getattr(args, field):
            spec[field] = getattr(args, field)
    if args.clade_extinct:
        spec["clade_extinct"] = True
    return validate_spec("command line", spec)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("datasets", nargs="*", help="keys from pbdb-datasets.json (default: all)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="offline; fail if any file is stale")
    mode.add_argument("--rebuild", action="store_true", help="offline; rewrite files from snapshots")
    mode.add_argument("--drift", action="store_true", help="fetch fresh and report changes; writes nothing")
    parser.add_argument("--out", type=Path, help="write a variant here instead of web/data")
    parser.add_argument("--rank", choices=sorted(RANK_CODES))
    parser.add_argument("--group-rank", choices=sorted(GROUP_FIELDS))
    parser.add_argument("--label")
    parser.add_argument("--clade-extinct", action="store_true")
    parser.add_argument("--taxon-id")
    parser.add_argument("--taxon-name")
    parser.add_argument("--data-dir", type=Path, default=DATA, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        specs = load_spec(args.data_dir / SPEC_NAME)
        unknown = [k for k in args.datasets if k not in specs]
        if unknown:
            raise DatasetError(f"not in {SPEC_NAME}: {', '.join(unknown)}")
        overriding = any((args.rank, args.group_rank, args.label, args.clade_extinct, args.taxon_id))

        if overriding and not args.out:
            raise DatasetError("a variant is not checked in: pass --out")
        if args.out:
            if args.check or args.rebuild or args.drift:
                raise DatasetError("--out fetches a variant; it does not combine with a mode")
            spec = _adhoc_spec(args, specs)
            snapshot = take_snapshot(spec)
            snap_path = args.out.with_name(args.out.name.removesuffix(".json") + ".snapshot.json.gz")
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
                print(f"{len(specs)} PBDB datasets match their snapshots")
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
                    print(f"{key}: PBDB has changed since {json.loads(out.read_text())['source']['retrieved']}")
                    for kind, names in changes.items():
                        if names:
                            print(f"    {kind} {len(names)}: {', '.join(names[:8])}{' ...' if len(names) > 8 else ''}")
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
