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
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from statistics import median
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
DATA = ANALYSIS / "data"
SPEC_NAME = "pbdb-occurrence-datasets.json"
SNAPSHOT_DIR = "pbdb"

API = "https://paleobiodb.org/data1.2"
#: The GPlates Web Service, run by the EarthByte Group at the University of
#: Sydney. Its reconstructions are what place the occurrences, because the
#: coastlines drawn beside them come from the same service and the same
#: model: PBDB's own `scotese` and this service's `paleomap` are both
#: PALEOMAP, but they disagree by up to 10 degrees of latitude on the
#: Australian plate, which is five 2-degree cells. See `pbdb_crosscheck`.
GWS = "https://gws.gplates.org"
SCHEMA = "card.occurrences/1"
SNAPSHOT_FORMAT = "pbdb-occ-snapshot/1"
# Deliberately generic: identifies the client without identifying who runs it.
USER_AGENT = "fetch_pbdb_occurrences.py (Python urllib)"
TIMEOUT_S = 300

#: Attempts per request, and the pause before each retry. A worldwide fetch
#: makes several hundred requests against two services that are free to use;
#: a transient 502 part-way through used to discard the whole fetch. Backing
#: off is also the polite response to a service under load.
ATTEMPTS = 4
BACKOFF_S = (2.0, 8.0, 32.0)

#: HTTP statuses worth retrying: the server is busy or briefly broken, not
#: saying the request is wrong.
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})

#: PBDB's numeric rank codes a kept row may carry. A dataset at species rank
#: accepts subspecies too, since a subspecies identification is still a
#: species-level one for this purpose.
#: A dataset's rank is a FLOOR, not an exact match: "genus" means identified
#: at least to genus, which includes every species-rank name, because a
#: record identified to species is identified to its genus too. Reading it as
#: an exact match would have cut the sauropodomorph dataset from 1,635
#: occurrences to the few hundred whose accepted name stops at genus.
#: `IDENT_FIELDS` is what makes the floor real: it requires an identification
#: at the dataset's own rank, so a species-rank row with no genus epithet
#: still cannot slip through.
RANK_CODES = {"species": (2, 3), "genus": (2, 3, 5)}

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
#: A box whose `west` exceeds its `east` wraps the antimeridian: OCE holds
#: both Fiji at 178E and the Chatham Islands at 177W, and a box that could
#: not say so threw the Chathams away.
CONTINENT_BOXES: Dict[str, Tuple[float, float, float, float]] = {
    # West to -26: Cape Verde is African in PBDB and lies at 23W.
    "AFR": (-37.0, 38.0, -26.0, 52.0),
    "ASI": (-12.0, 82.0, 25.0, 180.0),
    # North to -53: PBDB files the sub-Antarctic islands here, and South
    # Georgia sits at 54.5S.
    "ATA": (-90.0, -53.0, -180.0, 180.0),
    "AUS": (-45.0, -9.0, 112.0, 154.0),
    # North to 82: Svalbard reaches 80N and Franz Josef Land 82N, and both
    # are European in PBDB.  692 Svalbard ammonoid occurrences were dropped
    # by a 72N bound.
    "EUR": (34.0, 82.0, -32.0, 70.0),
    "IOC": (-60.0, 30.0, 20.0, 120.0),
    # East to -11: Greenland is North American in PBDB and its east coast
    # reaches 11W, which a -52 bound put outside the continent -- 986
    # ammonoid occurrences, the largest single loss.
    "NOA": (5.0, 84.0, -172.0, -11.0),
    # Wraps: 130E eastward to 170W, so the Chatham Islands at 176.7W are in.
    "OCE": (-55.0, 30.0, 130.0, -170.0),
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
#: How a summary block names the group of occurrences PBDB files under no
#: continent. The occurrence's own `continent` stays null -- this is a label
#: for a count, so that a reader of the summary is not left with a JSON
#: "null" key to interpret.
NO_CONTINENT = "(none)"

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
             "basis_excluded", "cell_degrees", "paleomodel",
             "include_unplaced", "compress", "envtype", "min_age_ma",
             "record_kind"}
REQUIRED_SPEC_KEYS = SPEC_KEYS - {"class", "paleomodel", "include_unplaced",
                                  "compress", "envtype", "min_age_ma",
                                  "record_kind"}

#: PBDB's depositional-environment groups, for the `envtype` parameter. A
#: clade that lived on land still collects marine-hosted occurrences -- a
#: sauropod washed out to sea is a marine occurrence of a terrestrial animal
#: -- and for a dispersal question those are a different kind of evidence.
#: 647 of the 4,193 sauropodomorph occurrences are not terrestrial.
ENVTYPES = ("terrestrial", "marine", "unknown")

#: PBDB's paleogeographic model codes, from `config.json?show=pgmodels`. Only
#: used for the cross-check: the coordinates themselves come from GWS.
PALEOMODELS = ("gplates", "scotese", "seton")

#: What GWS returns for a point it cannot reconstruct -- a point not on any
#: plate polygon at that age. It is a sentinel, not an error, so it has to be
#: recognised or it would be read as a real position in the Pacific.
GWS_NO_POSITION = 999.99

#: Points per reconstruction request. GWS takes 5,000 in one POST in about
#: seven seconds; 2,000 keeps each request modest against someone else's
#: service while still making the whole pass a few hundred requests.
POINT_CHUNK = 2000

#: Keys a `paleomodel` spec entry may carry.
PALEOMODEL_KEYS = {"model", "anchor_plate", "pbdb_crosscheck"}

#: What PBDB's `flg` says an occurrence is, where a dataset asks for it.
#:
#: The distinction is physical, not taxonomic. A trackway records an animal
#: walking on a surface and a nest records eggs laid on one, so both require
#: that surface to have been exposed above water, however briefly. A bone
#: requires nothing of the sort: a carcass can be deposited under water and
#: can have travelled. For a Flood model that makes track and nest cells
#: evidence about water level, which is why they are worth separating and
#: why `record_kind` is opt-in rather than always on.
#:
#: `I` marks an ichnotaxon and `F` a form taxon. On the sauropodomorph
#: dataset the split is exact: all 214 ichnotaxa are footprint genera
#: (Brontopodus, Otozoum, Eosauropus ...) and all 198 form taxa are eggshell
#: genera, every one of them an `-oolithus`. `IF` is both and reads as a
#: track, since a footprint named parataxonomically is still a footprint.
KINDS = ("body", "track", "nest")


def fossil_kind(record: Dict[str, Any]) -> str:
    flags = str(record.get("flg") or "")
    if "I" in flags:
        return "track"
    if "F" in flags:
        return "nest"
    return "body"


#: Fields copied onto every output row, in output order.
ROW_FIELDS = ("id", "taxon_id", "taxon", "lat", "lng", "basis", "precision",
              "continent", "cc2", "early", "late", "interval")

#: The same, for a dataset that records what kind of evidence each row is.
KIND_ROW_FIELDS = ("id", "taxon_id", "taxon", "lat", "lng", "basis",
                   "precision", "kind", "continent", "cc2", "early", "late",
                   "interval")

#: The same, for a dataset with a paleomodel: `lat`/`lng` hold the
#: reconstructed position and the modern one travels beside it. card.grid
#: grids `lat`/`lng` only, so the order here is also the safety rule -- a
#: paleo dataset cannot be gridded on modern coordinates by accident.
PALEO_ROW_FIELDS = ("id", "taxon_id", "taxon", "lat", "lng",
                    "modern_lat", "modern_lng",
                    "basis", "precision", "continent", "cc2",
                    "early", "late", "interval")

#: How many occurrence ids to ask for in one `occ_id=` request when picking
#: up occurrences no continent pass reached. Keeps the URL well inside any
#: server limit; the count is a tool choice, not a PBDB one.
ID_CHUNK = 200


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
    model = spec.get("paleomodel")
    if model is not None:
        if not isinstance(model, dict):
            raise DatasetError(
                f"{key}: paleomodel must be an object naming a GWS model, "
                f"got {type(model).__name__}")
        unknown = sorted(set(model) - PALEOMODEL_KEYS)
        if unknown:
            raise DatasetError(
                f"{key}: paleomodel has unknown key(s) {', '.join(unknown)}; "
                f"allowed: {', '.join(sorted(PALEOMODEL_KEYS))}")
        if not isinstance(model.get("model"), str) or not model["model"]:
            raise DatasetError(f"{key}: paleomodel.model must name a GWS model")
        anchor = model.get("anchor_plate", 0)
        if not isinstance(anchor, int) or isinstance(anchor, bool):
            raise DatasetError(f"{key}: paleomodel.anchor_plate must be an integer")
        cross = model.get("pbdb_crosscheck")
        if cross is not None and cross not in PALEOMODELS:
            raise DatasetError(
                f"{key}: paleomodel.pbdb_crosscheck must be one of "
                f"{', '.join(PALEOMODELS)}, got {cross!r}")
    for flag in ("include_unplaced", "compress", "record_kind"):
        if flag in spec and not isinstance(spec[flag], bool):
            raise DatasetError(f"{key}: {flag} must be true or false")
    env = spec.get("envtype")
    if env is not None and env not in ENVTYPES:
        raise DatasetError(
            f"{key}: envtype must be one of {', '.join(ENVTYPES)}, got {env!r}")
    floor = spec.get("min_age_ma")
    if floor is not None:
        if isinstance(floor, bool) or not isinstance(floor, (int, float)) \
                or floor < 0:
            raise DatasetError(f"{key}: min_age_ma must be a number >= 0")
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


def _crosscheck(spec: Dict[str, Any]) -> Optional[str]:
    """The PBDB model this dataset compares its own coordinates against."""
    return (spec.get("paleomodel") or {}).get("pbdb_crosscheck")


def _show(spec: Dict[str, Any]) -> str:
    """The `show` blocks a dataset needs; `paleoloc` only for the cross-check."""
    blocks = ["coords", "loc", "class", "ident", "time"]
    if _crosscheck(spec):
        blocks.append("paleoloc")
    return ",".join(blocks)


def recon_age(record: Dict[str, Any]) -> float:
    """The age a record is reconstructed at: the midpoint of its bracket.

    PBDB reconstructs at the midpoint of an occurrence's stratigraphic
    bracket and this follows it, so the two are comparable. A widely
    bracketed occurrence is therefore placed where the model has it at a time
    that may be far from either bound -- the dataset says so in its
    `paleomodel` note, and the artifact repeats it.
    """
    return round((float(record["eag"]) + float(record["lag"])) / 2.0, 2)


def recon_key(lng: float, lat: float, age: float) -> str:
    """How a reconstructed position is looked up. Must agree between the
    fetch, which groups the points, and the build, which reads them back."""
    return f"{lng:.4f},{lat:.4f},{age:.2f}"


def reconstruct_request(spec: Dict[str, Any], age: float,
                        points: Sequence[Tuple[float, float]]) -> Tuple[str, Dict[str, str]]:
    """The GWS reconstruction call for one age: (url, form fields).

    Sent as a POST because the point list does not fit in a URL -- GWS
    answers 414 past about 400 points on a GET.
    """
    model = spec["paleomodel"]
    return f"{GWS}/reconstruct/reconstruct_points/", {
        "points": json.dumps([[lng, lat] for lng, lat in points]),
        "time": f"{age:.2f}",
        "model": model["model"],
        "anchor_plate_id": str(model.get("anchor_plate", 0)),
    }


def occs_url(spec: Dict[str, Any], continent: str) -> str:
    """Every occurrence of the clade on one continent, with coordinates.

    Rows are fetched unfiltered beyond the clade and the continent, and
    narrowed here rather than by PBDB, so the file can say how many were
    dropped and why. `datainfo` makes PBDB record its own license and access
    time in the response.
    """
    params = {
        "base_id": spec["taxon_id"], "continent": continent,
        "show": _show(spec), "limit": "all", "datainfo": "",
    }
    if spec.get("envtype"):
        params["envtype"] = spec["envtype"]
    if _crosscheck(spec):
        params["pgm"] = _crosscheck(spec)
    return f"{API}/occs/list.json?" + _query(params).rstrip("=")


def roster_url(spec: Dict[str, Any]) -> str:
    """Every occurrence id the clade has anywhere, with no `show` blocks.

    This is the completeness audit. The continent passes are what the dataset
    is built from, but PBDB holds occurrences with no continent code, and a
    per-continent fetch cannot see them. Asking for the whole clade with no
    output blocks is a fraction of the bytes of a second full fetch and
    settles two questions at once: how many occurrences exist, and which ones
    the continent passes never reached.
    """
    params = {"base_id": spec["taxon_id"], "limit": "all", "datainfo": ""}
    if spec.get("envtype"):
        # The roster must ask the same question as the continent passes, or
        # its audit would count occurrences those passes were never meant to
        # reach and then report them as unreachable.
        params["envtype"] = spec["envtype"]
    return f"{API}/occs/list.json?" + _query(params).rstrip("=")


def unplaced_url(spec: Dict[str, Any], ids: Sequence[str]) -> str:
    """Named occurrences, fetched by id with the dataset's usual fields."""
    params = {
        "occ_id": ",".join(ids), "show": _show(spec), "datainfo": "",
    }
    # No envtype here: these ids were already chosen by a roster that applied
    # it, and naming occurrences by id is not a search.
    if _crosscheck(spec):
        params["pgm"] = _crosscheck(spec)
    return f"{API}/occs/list.json?" + _query(params).rstrip("=")


def pgmodels_url() -> str:
    """PBDB's own descriptions of its paleogeographic models."""
    return f"{API}/config.json?" + _query({"show": "pgmodels"})


def taxon_url(spec: Dict[str, Any]) -> str:
    """The clade itself, to confirm the id resolves to the clade the spec names."""
    return f"{API}/taxa/single.json?" + _query({
        "id": spec["taxon_id"], "show": "class", "datainfo": "",
    }).rstrip("=")


def _retrying(request: urllib.request.Request, what: str) -> str:
    """Send a request, retrying the failures that mean "try again later"."""
    last = ""
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRY_STATUS:
                raise DatasetError(f"{what}: {exc}") from exc
            last = str(exc)
        except (urllib.error.URLError, TimeoutError) as exc:
            last = str(exc)
        if attempt < len(BACKOFF_S):
            print(f"    retrying after {last} ({what})", file=sys.stderr)
            time.sleep(BACKOFF_S[attempt])
    raise DatasetError(f"{what}: gave up after {ATTEMPTS} attempts, last {last}")


def _post(url: str, fields: Dict[str, str]) -> str:
    return _retrying(urllib.request.Request(
        url, data=urllib.parse.urlencode(fields).encode("utf-8"),
        headers={"User-Agent": USER_AGENT,
                 "Content-Type": "application/x-www-form-urlencoded"},
        method="POST"), f"could not post to {url}")


def _fetch(url: str) -> str:
    return _retrying(
        urllib.request.Request(url, headers={"User-Agent": USER_AGENT}),
        f"could not fetch {url}")


def _ids_in(body_text: str, what: str) -> List[str]:
    """The occurrence ids a response names, in the order PBDB returned them."""
    return [str(r.get("oid")) for r in _body(body_text, what)["records"]]


def take_snapshot(spec: Dict[str, Any], now: Optional[datetime] = None,
                  reuse: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Fetch the clade and one list per continent, keeping bodies verbatim.

    With `include_unplaced`, two more passes run: a roster of every
    occurrence id the clade has anywhere, and then a fetch by id of whatever
    the continent passes did not reach. The diff happens here, at fetch time,
    because it needs a request to be made; `convert` stays a pure function of
    what this returns.

    `reuse` is a previous snapshot to take unchanged responses from, for
    `--resume`. A body is only reused when its recorded request is byte-equal
    to the one the spec asks for now, so resuming can never mix answers to
    different questions. It exists because this fetch is tens of megabytes
    over several hundred requests: a failure in the last pass should not
    discard the first.
    """
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    kept = 0

    def body_for(url: str, recorded: Optional[str], previous: Optional[str]) -> str:
        nonlocal kept
        if previous is not None and recorded == url:
            kept += 1
            return previous
        return _fetch(url)

    old_lists = (reuse or {}).get("lists", {})
    snapshot: Dict[str, Any] = {
        "format": SNAPSHOT_FORMAT,
        "retrieved": stamp,
        "taxon_request": taxon_url(spec),
        "taxon_body": body_for(taxon_url(spec),
                               (reuse or {}).get("taxon_request"),
                               (reuse or {}).get("taxon_body")),
        "lists": {
            continent: {
                "request": occs_url(spec, continent),
                "body": body_for(occs_url(spec, continent),
                                 old_lists.get(continent, {}).get("request"),
                                 old_lists.get(continent, {}).get("body")),
            }
            for continent in spec["continents"]
        },
    }
    if reuse is not None:
        print(f"    resumed {kept} of {1 + len(spec['continents'])} "
              "PBDB responses", file=sys.stderr)
    if _crosscheck(spec):
        snapshot["pgmodels_request"] = pgmodels_url()
        snapshot["pgmodels_body"] = _fetch(pgmodels_url())
    if spec.get("paleomodel"):
        snapshot["reconstruction"] = reconstruct(spec, snapshot)
    if spec.get("include_unplaced"):
        roster = _fetch(roster_url(spec))
        snapshot["roster_request"] = roster_url(spec)
        snapshot["roster_body"] = roster
        reached = {oid for continent, entry in snapshot["lists"].items()
                   for oid in _ids_in(entry["body"], f"{continent} list")}
        missing = [oid for oid in dict.fromkeys(_ids_in(roster, "roster"))
                   if oid not in reached]
        snapshot["unplaced"] = [
            {"request": unplaced_url(spec, chunk),
             "body": _fetch(unplaced_url(spec, chunk))}
            for chunk in (missing[i:i + ID_CHUNK]
                          for i in range(0, len(missing), ID_CHUNK))
        ]
    return snapshot


def points_to_reconstruct(spec: Dict[str, Any],
                          snapshot: Dict[str, Any]) -> Dict[float, List[Tuple[float, float]]]:
    """Every distinct (longitude, latitude) to reconstruct, by age.

    Deliberately every record PBDB returned with a coordinate and a bracket,
    not just the ones that will survive filtering: what survives is
    `convert`'s business, and making the fetch depend on it would make the
    two halves circular.
    """
    by_age: Dict[float, List[Tuple[float, float]]] = {}
    for continent in sorted(snapshot.get("lists", {})):
        body = _body(snapshot["lists"][continent]["body"], f"{continent} list")
        for record in body["records"]:
            if record.get("lat") is None or record.get("eag") is None:
                continue
            age = recon_age(record)
            point = (round(_coord(record["lng"], "point"), 4),
                     round(_coord(record["lat"], "point"), 4))
            group = by_age.setdefault(age, [])
            if point not in group:
                group.append(point)
    return {age: by_age[age] for age in sorted(by_age)}


def reconstruct(spec: Dict[str, Any], snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Ask GWS to place every point, one request per age, chunked.

    The points sent are stored beside each response so that `convert` reads
    the answers back by position rather than trusting a re-derived order.
    """
    out: List[Dict[str, Any]] = []
    for age, points in points_to_reconstruct(spec, snapshot).items():
        for i in range(0, len(points), POINT_CHUNK):
            chunk = points[i:i + POINT_CHUNK]
            url, fields = reconstruct_request(spec, age, chunk)
            out.append({
                "request": url,
                "age": age,
                "model": fields["model"],
                "anchor_plate_id": fields["anchor_plate_id"],
                "points": [list(p) for p in chunk],
                "body": _post(url, fields),
            })
    return out


def reconstructed_positions(spec: Dict[str, Any],
                            snapshot: Dict[str, Any]) -> Dict[str, Tuple[float, float]]:
    """Reconstructed (lat, lng) by `recon_key`, read out of the snapshot.

    GWS answers a point it cannot place with a sentinel rather than an error;
    those are left out here, so a caller sees "no position" and not a
    plausible one in the Pacific.
    """
    placed: Dict[str, Tuple[float, float]] = {}
    for entry in snapshot.get("reconstruction", ()):
        what = f"reconstruction at {entry['age']} Ma"
        body = _json(entry["body"], what, "the GPlates Web Service")
        coordinates = body.get("coordinates")
        if not isinstance(coordinates, list) or len(coordinates) != len(entry["points"]):
            raise DatasetError(
                f"{what} returned {len(coordinates or [])} positions for "
                f"{len(entry['points'])} points; re-fetch it")
        for (lng, lat), position in zip(entry["points"], coordinates):
            p_lng, p_lat = float(position[0]), float(position[1])
            if abs(p_lng) >= GWS_NO_POSITION or abs(p_lat) >= GWS_NO_POSITION:
                continue
            placed[recon_key(float(lng), float(lat), float(entry["age"]))] = \
                (p_lat, p_lng)
    return placed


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

def _json(text: str, what: str, source: str) -> Dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise DatasetError(
            f"{what}: {source} did not return JSON ({exc})") from exc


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


def _arc_degrees(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle separation in degrees. Multiply by 111.2 for kilometres.

    Degrees of arc rather than a difference in latitude and longitude, which
    overstates separation near the poles and understates it on a meridian.
    """
    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_lng = math.radians(lng2 - lng1)
    cosine = (math.sin(p1) * math.sin(p2)
              + math.cos(p1) * math.cos(p2) * math.cos(d_lng))
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def _coord(value: Any, what: str) -> float:
    """PBDB returns coordinates as strings; a non-numeric one is corrupt."""
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise DatasetError(f"{what}: coordinate {value!r} is not a number") from exc


def in_continent_box(continent: Optional[str], lat: float, lng: float) -> bool:
    """Is the point inside the coarse box for the continent it was fetched under?

    Unknown continents are not boxed, so a code this tool has no bounds for
    passes rather than silently emptying a dataset. `None` -- an occurrence
    PBDB files under no continent -- is likewise unboxed.

    The coordinates are always the **modern** ones, even for a dataset whose
    output coordinates are reconstructed: the boxes are statements about
    present-day geography, and a Devonian occurrence's paleo-position is
    nowhere near the continent it is filed under.
    """
    if continent is None:
        return True
    box = CONTINENT_BOXES.get(continent)
    if box is None:
        return True
    south, north, west, east = box
    if not south <= lat <= north:
        return False
    if west <= east:
        return west <= lng <= east
    # A wrapped box: everything east of `west` or west of `east`.
    return lng >= west or lng <= east


def paleomodel_block(spec: Dict[str, Any], snapshot: Dict[str, Any],
                     gaps: Sequence[float]) -> Dict[str, Any]:
    """What the dataset records about the reconstruction behind its coordinates.

    The coordinates come from the GPlates Web Service, not from PBDB, because
    the coastlines the artifact draws beside them come from the same service
    and the same model. `pbdb_crosscheck` measures how far PBDB's own answer
    for the same model lies from this one, and that gap is the reason for the
    choice rather than a curiosity: see the comment on `GWS`.
    """
    model = spec["paleomodel"]
    described: Dict[str, Any] = {}
    cross = _crosscheck(spec)
    if cross:
        body = snapshot.get("pgmodels_body")
        if not body:
            raise DatasetError(
                "snapshot has no PBDB paleomodel descriptions; re-fetch it")
        for record in _body(body, "pgmodels")["records"]:
            if record.get("cod") == cross:
                described = record
                break
        if not described:
            raise DatasetError(
                f"snapshot has no PBDB description of paleomodel {cross!r}; "
                "re-fetch it")
    ages = sorted({float(e["age"]) for e in snapshot.get("reconstruction", ())})
    block: Dict[str, Any] = {
        "model": model["model"],
        "anchor_plate": model.get("anchor_plate", 0),
        "service": {
            "name": "GPlates Web Service",
            "url": GWS,
            "provider": "EarthByte Group, The University of Sydney",
            "license": "Creative Commons Attribution 3.0 Unported",
            "license_url": "https://creativecommons.org/licenses/by/3.0/",
            "cite": "Please cite the references listed at "
                    "https://www.earthbyte.org/gplates-2-4-software-and-data-sets/",
        },
        "reconstruction_age": "midpoint of each occurrence's bracket",
        "ages_requested": len(ages),
        "age_range": [min(ages), max(ages)] if ages else None,
    }
    if cross:
        block["pbdb_crosscheck"] = {
            "model": cross,
            "label": described.get("lbl"),
            "description": described.get("dsc"),
            "compared": len(gaps),
            "median_degrees": round(median(gaps), 3) if gaps else None,
            "max_degrees": round(max(gaps), 3) if gaps else None,
            "$note": [
                "PBDB publishes its own reconstruction under the same model",
                "name. These are the great-circle separations between that",
                "answer and this one, in degrees of arc -- multiply by 111.2",
                "for kilometres. They are NOT an error bar on either: both",
                "are the same published model, differing by version, and the",
                "disagreement is concentrated on particular plates.",
            ],
        }
    block["$note"] = [
        "`lat`/`lng` on every occurrence are RECONSTRUCTED positions from",
        "this model; `modern_lat`/`modern_lng` are the present-day ones.",
        "card.grid cells on lat/lng, so the grid is a paleo-grid.",
        "",
        "Each occurrence is placed at the midpoint of its own stratigraphic",
        "bracket. A widely bracketed occurrence is therefore placed where",
        "the model has it at a time that may be far from either bound.",
        "",
        "Published rotation models disagree by more than a grid cell, so",
        "anything drawn alongside these points -- coastlines above all --",
        "must come from this same model and the same service, or the points",
        "will sit in the wrong place. `pbdb_crosscheck` measures what that",
        "costs when the service differs but the model name does not.",
    ]
    return block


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

    model = spec.get("paleomodel")
    cross = _crosscheck(spec)
    placed = reconstructed_positions(spec, snapshot) if model else {}
    gaps: List[float] = []
    reached: set = set()
    recovered: set = set()

    # One flat list of (continent, record), so the continent passes and the
    # pass that picks up occurrences no continent reached are filtered by
    # exactly the same rules. A `None` continent means PBDB files the
    # occurrence under none.
    passes: List[Tuple[Optional[str], Dict[str, Any]]] = []
    for continent in spec["continents"]:
        entry = snapshot["lists"][continent]
        body = _body(entry["body"], f"{continent} list")
        if body.get("data_license"):
            licenses.add(body["data_license"])
        for record in body["records"]:
            reached.add(str(record.get("oid")))
            passes.append((continent, record))
    for i, entry in enumerate(snapshot.get("unplaced", ())):
        body = _body(entry["body"], f"unplaced request {i + 1}")
        if body.get("data_license"):
            licenses.add(body["data_license"])
        for record in body["records"]:
            recovered.add(str(record.get("oid")))
            passes.append((None, record))

    for continent, record in passes:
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
        floor = spec.get("min_age_ma")
        if floor is not None and (early + late) / 2.0 < float(floor):
            # On the midpoint, because the midpoint is what gets mapped. A
            # bracket that merely reaches past the floor is kept: its mapped
            # instant is still inside the window the dataset claims.
            dropped[f"midpoint younger than {floor:g} Ma"] += 1
            continue
        row = {
            "id": oid,
            "taxon_id": record.get("tid"),
            "taxon": record.get("tna"),
            "lat": lat,
            "lng": lng,
            "basis": basis,
            "precision": precision,
            **({"kind": fossil_kind(record)} if spec.get("record_kind") else {}),
            "continent": continent,
            "cc2": record.get("cc2"),
            "early": early,
            "late": late,
            "interval": record.get("oei"),
        }
        if model:
            age = recon_age(record)
            position = placed.get(recon_key(round(lng, 4), round(lat, 4), age))
            if position is None:
                dropped["no reconstructed position"] += 1
                continue
            # The reconstruction becomes the dataset's coordinate and the
            # modern position travels beside it.
            row["modern_lat"], row["modern_lng"] = lat, lng
            row["lat"], row["lng"] = position
            if cross:
                # PBDB echoes the model it used. A mismatch would make the
                # comparison meaningless, so it is fatal rather than ignored.
                used = record.get("pm1")
                if used is not None and used != cross:
                    raise DatasetError(
                        f"{oid}: asked PBDB to cross-check against {cross!r} "
                        f"but the response says {used!r}")
                if record.get("pln") is not None and record.get("pla") is not None:
                    gaps.append(_arc_degrees(
                        position[0], position[1],
                        _coord(record["pla"], f"{oid} pbdb paleo-lat"),
                        _coord(record["pln"], f"{oid} pbdb paleo-lng")))
        rows.append(row)

    duplicate_ids = sorted(i for i, n in Counter(r["id"] for r in rows).items() if n > 1)
    if duplicate_ids:
        raise DatasetError(
            f"occurrence id(s) {duplicate_ids[:5]} were kept more than once; "
            "the continent passes are meant to partition the clade, and the "
            "unplaced pass asks only for ids none of them reached")

    rows.sort(key=lambda row: row["id"])
    taxa = sorted({row["taxon"] for row in rows})
    single_cc = Counter(row["cc2"] for row in rows)

    # Grouped in one pass rather than scanned per taxon. The obvious
    # comprehension is O(taxa x rows), which is free for a few hundred taxa
    # and 620 million comparisons for a worldwide clade -- it was the whole
    # cost of --check on the ammonoid dataset.
    countries_of: Dict[str, set] = {}
    continents_of: Dict[str, set] = {}
    for row in rows:
        countries_of.setdefault(row["taxon"], set()).add(row["cc2"])
        continents_of.setdefault(row["taxon"], set()).add(row["continent"])

    # The completeness audit. A per-continent fetch cannot see an occurrence
    # PBDB files under no continent, so the roster pass asks for every id the
    # clade has and this compares the three sets. `unreachable` should be 0;
    # it is written down rather than asserted because a non-zero value is a
    # fact about the source worth seeing, not a reason to refuse to build.
    roster: Optional[Dict[str, Any]] = None
    if snapshot.get("roster_body"):
        roster_ids = set(_ids_in(snapshot["roster_body"], "roster"))
        roster = {
            "occurrences": len(roster_ids),
            "reached_by_continent": len(roster_ids & reached),
            "recovered_unplaced": len(roster_ids & recovered),
            "unreachable": sorted(roster_ids - reached - recovered),
        }

    paleo = paleomodel_block(spec, snapshot, gaps) if model else None
    fields = PALEO_ROW_FIELDS if model else ROW_FIELDS
    if spec.get("record_kind"):
        fields = tuple(f for f in fields if f != "kind")
        at = fields.index("precision") + 1
        fields = fields[:at] + ("kind",) + fields[at:]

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
        **({"paleomodel": paleo} if paleo else {}),
        "filtering": {
            "records": records_seen,
            "continents": list(spec["continents"]),
            # Only where they were asked for, so a dataset that uses neither
            # is byte-identical to one built before they existed.
            **({"envtype": spec["envtype"]} if spec.get("envtype") else {}),
            **({"min_age_ma": spec["min_age_ma"]}
               if spec.get("min_age_ma") is not None else {}),
            "basis_excluded": list(spec["basis_excluded"]),
            "dropped": dict(sorted(dropped.items())),
            "kept": len(rows),
            **({"roster": roster} if roster else {}),
        },
        "summary": {
            "taxa": len(taxa),
            "by_continent": dict(sorted(
                Counter(r["continent"] or NO_CONTINENT for r in rows).items())),
            "countries": len(single_cc),
            "basis": dict(sorted(Counter(r["basis"] for r in rows).items())),
            "precision": dict(sorted(Counter(r["precision"] for r in rows).items())),
            "oldest_early": max((r["early"] for r in rows), default=None),
            "youngest_late": min((r["late"] for r in rows), default=None),
            "lat_range": [min((r["lat"] for r in rows), default=None),
                          max((r["lat"] for r in rows), default=None)],
            "lng_range": [min((r["lng"] for r in rows), default=None),
                          max((r["lng"] for r in rows), default=None)],
            **({"modern_lat_range": [
                    min((r["modern_lat"] for r in rows), default=None),
                    max((r["modern_lat"] for r in rows), default=None)],
                "modern_lng_range": [
                    min((r["modern_lng"] for r in rows), default=None),
                    max((r["modern_lng"] for r in rows), default=None)],
                } if model else {}),
        },
        "review": {
            # Dropped and named, the way fetch_pbdb.py names inconsistent
            # brackets: a coordinate outside its own continent is corrupt.
            "coordinates_outside_continent": sorted(outside_box),
            # The recommendation to keep these depends on how many there are,
            # so the count belongs in the file and not only in a plan.
            "unknown_basis": sum(1 for r in rows if r["basis"] == UNKNOWN),
            # Track and nest cells are evidence that the ground was exposed;
            # a reader needs the mix before reading a map that marks them.
            **({"by_kind": dict(sorted(Counter(r["kind"] for r in rows).items()))}
               if spec.get("record_kind") else {}),
            # A taxon in one country cannot show movement between countries,
            # which is the cheapest warning about what the data can support
            # that does not need a grid.
            "taxa_in_one_country": sum(
                1 for t in taxa if len(countries_of[t]) == 1),
            "taxa_on_two_or_more_continents": sorted(
                t for t in taxa if len(continents_of[t]) >= 2),
        },
        "occurrences": [{k: row[k] for k in fields} for row in rows],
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

def paths_for(data_dir: Path, key: str,
              spec: Optional[Dict[str, Any]] = None) -> Tuple[Path, Path, str]:
    """Dataset file, snapshot file, and the snapshot as the dataset names it.

    A spec with `compress` gets a `.json.gz` dataset. A worldwide occurrence
    set is tens of thousands of rows, a dozen megabytes of JSON for one
    clade; `card.grid.load_occurrences` reads either by suffix, and the
    uncompressed document is identical.
    """
    ref = f"{SNAPSHOT_DIR}/{key}-occs.snapshot.json.gz"
    suffix = ".json.gz" if (spec or {}).get("compress") else ".json"
    return data_dir / f"{key}-occs{suffix}", data_dir / ref, ref


def write_dataset(path: Path, text: str) -> None:
    """Write a dataset, gzipping when the path says so."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.name.endswith(".gz"):
        # mtime=0 so identical content always gives identical bytes, which is
        # what lets --check compare them.
        path.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
    else:
        path.write_text(text, encoding="utf-8")


def read_dataset(path: Path) -> str:
    """Read a dataset written by `write_dataset`."""
    if path.name.endswith(".gz"):
        return gzip.decompress(path.read_bytes()).decode("utf-8")
    return path.read_text(encoding="utf-8")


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
    if spec.get("include_unplaced") and not snapshot.get("roster_body"):
        raise DatasetError(
            f"{snapshot_path.name} has no roster; the spec asks for unplaced "
            "occurrences, which needs one. Re-fetch it."
        )
    if snapshot.get("roster_body") and snapshot.get("roster_request") != roster_url(spec):
        raise DatasetError(
            f"{snapshot_path.name} fetched its roster with "
            f"{snapshot.get('roster_request')}, but the spec now asks for "
            f"{roster_url(spec)}. Re-fetch it."
        )
    if spec.get("paleomodel") and not snapshot.get("reconstruction"):
        raise DatasetError(
            f"{snapshot_path.name} has no reconstruction; the spec names a "
            "paleomodel, which needs one. Re-fetch it."
        )
    if _crosscheck(spec) and not snapshot.get("pgmodels_body"):
        raise DatasetError(
            f"{snapshot_path.name} has no paleomodel descriptions; the spec "
            "asks for a PBDB cross-check, which needs them. Re-fetch it."
        )
    for entry in snapshot.get("reconstruction", ()):
        url, fields = reconstruct_request(
            spec, float(entry["age"]),
            [(float(x), float(y)) for x, y in entry["points"]])
        if (entry["request"], entry.get("model"), entry.get("anchor_plate_id")) \
                != (url, fields["model"], fields["anchor_plate_id"]):
            raise DatasetError(
                f"{snapshot_path.name} reconstructed at {entry['age']} Ma "
                f"with model {entry.get('model')!r} anchor "
                f"{entry.get('anchor_plate_id')!r}, but the spec now asks for "
                f"{fields['model']!r} anchor {fields['anchor_plate_id']!r}. "
                "Re-fetch it."
            )
    return render(convert(spec, snapshot, ref))


def check(data_dir: Path) -> List[str]:
    """Every problem with the checked-in datasets, offline. Empty means current."""
    specs = load_spec(data_dir.parent / "tools" / SPEC_NAME)
    problems: List[str] = []
    for key, spec in specs.items():
        out, snap, ref = paths_for(data_dir, key, spec)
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
        elif read_dataset(out) != text:
            problems.append(
                f"{key}: {out.name} is stale; run fetch_pbdb_occurrences.py --rebuild")
    # Files nothing in the spec accounts for would ship without provenance.
    for pattern, tail in (("*-occs.json", "-occs.json"),
                          ("*-occs.json.gz", "-occs.json.gz")):
        for path in sorted(data_dir.glob(pattern)):
            if path.name[: -len(tail)] not in specs:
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
    parser.add_argument("--resume", action="store_true",
                        help="reuse responses from the existing snapshot whose "
                             "request is unchanged, instead of asking again")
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
                args.out.name.removesuffix(".gz").removesuffix(".json")
                + ".snapshot.json.gz")
            # Written before the conversion: the snapshot is the expensive,
            # irreplaceable half, and a bug in convert() must not cost a
            # re-fetch. See the same ordering below.
            write_snapshot(snap_path, snapshot)
            doc = convert(spec, snapshot, snap_path.name)
            write_dataset(args.out, render(doc))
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
            out, snap_path, ref = paths_for(args.data_dir, key, spec)
            if args.rebuild:
                text = build(spec, snap_path, ref)
                write_dataset(out, text)
                print(report(key, json.loads(text)))
                continue
            reuse = None
            if args.resume:
                if args.drift:
                    raise DatasetError("--resume does not combine with --drift")
                try:
                    reuse = read_snapshot(snap_path)
                except DatasetError:
                    reuse = None
            snapshot = take_snapshot(spec, reuse=reuse)
            if not args.drift:
                # Keep the bytes the moment they arrive. A worldwide fetch is
                # tens of megabytes over a dozen requests against someone
                # else's server, and convert() is pure -- so a failure there
                # should be a --rebuild away, not another download. --drift
                # deliberately writes nothing: it compares the live source
                # against what is checked in.
                write_snapshot(snap_path, snapshot)
            doc = convert(spec, snapshot, ref)
            if args.drift:
                changes = drift(read_dataset(out), doc) if out.exists() else None
                if changes is None:
                    print(f"{key}: nothing checked in to compare against")
                    status = 1
                elif any(changes.values()):
                    status = 1
                    retrieved = json.loads(read_dataset(out))["source"]["retrieved"]
                    print(f"{key}: PBDB has changed since {retrieved}")
                    for kind, names in changes.items():
                        if names:
                            shown = ", ".join(names[:8])
                            print(f"    {kind} {len(names)}: {shown}"
                                  f"{' ...' if len(names) > 8 else ''}")
                else:
                    print(f"{key}: unchanged")
                continue
            write_dataset(out, render(doc))
            print(report(key, doc))
        return status
    except DatasetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
