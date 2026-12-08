"""
Labelled secular-age intervals -- fossil ranges, or anything shaped like them
-- mapped through a calibrated model into young-earth time.

Three steps, one function each:

* `map_intervals` converts each interval's first and last appearance (FAD and
  LAD) from secular years to true AGEs, under a stated range policy.
* `window_for` finds the part of the timeline the data occupies and how to lay
  it out.  The layout is read off the data, because at the shipped
  calibrations one clade sits wholly after the Flood, another wholly inside
  its one year, and a third on both sides of its end, and no single axis
  serves all three.
* `rate_bins` counts originations and extinctions in bins fixed relative to
  the Flood -- days after its onset inside it, years after its end beyond it
  -- so that curves drawn under different calibrations can be compared.  Rates
  are per day inside the Flood and per year after it, and nothing here
  converts one into the other: an in-Flood count annualised is a number
  quoted without its denominator.

`card` knows nothing about where intervals come from.  The interchange format
(`SCHEMA`, read by `parse_dataset`) is generic, and the PaleobioDB field names
appear only in ``web/tools/fetch_pbdb.py``, which writes it.

**Conventions.**  Every age here is an AGE (years before present), secular or
true, following the package's naming rule.  The Flood's position comes from
the *chronology*, not from the model's ``t_F``/``t_F2``, so a bin means the
same stretch of time under every calibration of one chronology.  A day is a
Julian day, a 365.25th of a year (`DAYS_PER_YEAR`, which must agree with the
web front end's constant of the same name).

**Boundaries.**  An instant exactly on a boundary belongs to the side the
range occupies: a FAD on the Flood's end starts a post-Flood range, and a LAD
on it ends an in-Flood one.  That matters more than it sounds.  Fossil ranges
begin and end on stratigraphic bin boundaries, and at the shipped
calibrations those include the calibration anchors themselves -- a
Maastrichtian ammonite's maximum-extent LAD is 66 Ma, which at K/Pg *is* the
Flood's end.  Which side the root finder put it on would otherwise be decided
by its last bit, so a secular age within `BOUNDARY_RTOL` of the Flood's onset
or end maps to it exactly.  A range of zero length is one instant, and its
origination and extinction are both classified by it.

**Error contract**, as in `card.models`: invalid input raises `ValueError`
with prose a front end can show.  An interval older than the calibration
reaches (``model.max_secular_age()``) is not invalid; it is reported with
``in_range=False`` rather than dropped, so a chart can say the record runs off
the end of the calibration.

**Stdlib only**, like `models.py` and `series.py`: this runs inside Pyodide.
"""

import json
import math
import os
import re
from dataclasses import dataclass, replace
from numbers import Real
from statistics import median
from typing import (Any, Dict, Iterable, List, Mapping, Optional, Sequence,
                    Tuple)

from .chronology import Chronology
from .models import DecayModel

__all__ = [
    "SCHEMA",
    "UNITS",
    "POLICIES",
    "EXTENTS",
    "LAYOUTS",
    "PANELS",
    "DAYS_PER_YEAR",
    "FLOOD_BINS",
    "POST_FLOOD_BINS",
    "BOUNDARY_RTOL",
    "Interval",
    "IntervalDataset",
    "MappedInterval",
    "Window",
    "RateBin",
    "parse_dataset",
    "csv_document",
    "parse_csv",
    "load_dataset",
    "map_intervals",
    "window_for",
    "suggest_scale",
    "rate_bins",
    "days_after_onset",
    "years_after_flood",
    "CSV_TABLES",
    "BIN_COLUMNS",
    "RANGE_COLUMNS",
    "to_csv",
]

#: The interchange format this module reads, and ``fetch_pbdb.py`` writes.
SCHEMA = "card.ranges/1"

#: Units a dataset may declare, in years.  Paleontological data is natively
#: Ma and the package works in years, so the conversion happens once, here.
UNITS: Dict[str, float] = {"Ma": 1e6, "ka": 1e3, "yr": 1.0}

#: How a range is read off its two brackets; see `Interval.range_for`.  The
#: first is the default.
POLICIES: Tuple[str, ...] = ("midpoint", "maximum", "minimum")

#: What `window_for` covers: the data, the whole timeline, or the Flood year.
EXTENTS: Tuple[str, ...] = ("data", "full", "flood")

#: How a window is drawn.  ``split`` is two panels sharing rows, the Flood in
#: days and the post-Flood period in years, broken at the Flood's end.
LAYOUTS: Tuple[str, ...] = ("post_flood", "flood", "split", "full")

#: The two panels a layout can hold.
PANELS: Tuple[str, ...] = ("flood", "post_flood")

#: Julian year.  The web front end's ``DAYS_PER_YEAR`` must match, or a bar
#: reading "69 days" lands on the wrong side of a marker reading "70 days".
DAYS_PER_YEAR = 365.25

#: Bin edges inside the Flood, in days after its onset.  Roughly doubling,
#: because the onset is where the crush is: at K/Pg every Paleozoic ammonoid
#: falls in days 12-36, which an equal 30-day grid would put in one bin.  The
#: edges are deliberately neutral -- not the Flood account's days 40 and 150
#: -- because bins aligned to narrative events make any count look like a
#: response to them.  The last edge is the Flood's length.
FLOOD_BINS: Tuple[float, ...] = (
    0.0, 1.0, 3.0, 7.0, 14.0, 30.0, 60.0, 120.0, 240.0, 365.25,
)

#: Bins after the Flood, in years after its end.  ``None`` runs to the
#: present.  A bin starting after the present is dropped, and the one holding
#: it is cut there, so a short chronology simply has fewer bins.
POST_FLOOD_BINS: Tuple[Tuple[float, Optional[float]], ...] = (
    (0.0, 1.0),
    (1.0, 10.0),
    (10.0, 100.0),
    (100.0, 500.0),
    (500.0, 1000.0),
    (1000.0, 2000.0),
    (2000.0, None),
)

#: Relative distance in secular age within which a value is taken to sit
#: exactly on the Flood's onset or end.  Calibration residuals are ~1e-14 and
#: the root finder's tolerance is 1e-10 true years; this absorbs both and
#: nothing else.  At the K/Pg Flood's end it is 6.6e-5 secular years, about
#: half an hour, against data quoted to the nearest ten thousand years.
BOUNDARY_RTOL = 1e-12

#: `suggest_scale`'s test: log when more than this share of a panel's FADs
#: sit in this fraction of it nearest the Flood.
_LOG_SHARE = 0.5
_LOG_FRACTION = 0.1

_BOUNDS = ("fad_early", "fad_late", "lad_early", "lad_late")
_ROW_KEYS = frozenset(
    {"id", "label", "group", "occurrences", "extant", *_BOUNDS})
_REQUIRED_ROW_KEYS = ("label", *_BOUNDS)
_DATASET_KEYS = frozenset({
    "$comment", "schema", "label", "rank", "group_rank", "clade_extinct",
    "unit", "source", "filtering", "summary", "review", "intervals",
})
_REQUIRED_DATASET_KEYS = ("schema", "label", "unit", "intervals")


# --------------------------------------------------------------------- input

def _real(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{what} must be a number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{what} must be finite, got {value!r}")
    return value


def _choice(value: Any, options: Sequence[str], what: str) -> str:
    if not isinstance(value, str) or value not in options:
        raise ValueError(
            f"{what} must be one of {', '.join(map(repr, options))}; "
            f"got {value!r}")
    return value


def _optional_text(value: Any, what: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} must be a non-empty string or null, "
                         f"got {value!r}")
    return value


@dataclass(frozen=True, kw_only=True)
class Interval:
    """
    One taxon's range, as two bracketed observations in secular years.

    Neither appearance is a date.  Each is known to a bracket, its *early*
    bound the oldest it could be and its *late* bound the youngest, and for
    PaleobioDB data those are the edges of stratigraphic bins.  A point
    observation sets early equal to late.

    The brackets must nest the obvious way: each runs from older to younger,
    and the FAD bracket is no younger than the LAD bracket at either end.
    They may overlap -- for most PBDB taxa they do -- which is what the
    ``minimum`` policy has to handle.

    Attributes:
        label: Display name.  Not necessarily unique; `id` is.
        fad_early: Oldest the first appearance could be, secular years.
        fad_late: Youngest the first appearance could be.
        lad_early: Oldest the last appearance could be.
        lad_late: Youngest the last appearance could be.
        group: The row a chart collapses this into, or None if unassigned.
        occurrences: Number of fossil occurrences behind the range, if known.
        extant: True if the taxon is living, in which case its LAD is the
            present whatever its bracket says; False if extinct; None if
            unknown, which is treated as extinct.
        id: Stable identifier, unique within a dataset, if the source has one.
    """

    label: str
    fad_early: float
    fad_late: float
    lad_early: float
    lad_late: float
    group: Optional[str] = None
    occurrences: Optional[int] = None
    extant: Optional[bool] = None
    id: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.label, str) or not self.label:
            raise ValueError(
                f"label must be a non-empty string, got {self.label!r}")
        name = f"interval {self.label!r}"
        for field_name in _BOUNDS:
            value = _real(getattr(self, field_name), f"{name}: {field_name}")
            if value < 0.0:
                raise ValueError(
                    f"{name}: {field_name} must be >= 0 -- it is an AGE, in "
                    f"secular years before present -- got {value!r}")
            object.__setattr__(self, field_name, value)

        fe, fl, le, ll = (self.fad_early, self.fad_late,
                          self.lad_early, self.lad_late)
        if fe < fl:
            raise ValueError(
                f"{name}: fad_early ({fe:g}) is younger than fad_late "
                f"({fl:g}).  The early bound is the older one.")
        if le < ll:
            raise ValueError(
                f"{name}: lad_early ({le:g}) is younger than lad_late "
                f"({ll:g}).  The early bound is the older one.")
        if fe < le:
            raise ValueError(
                f"{name}: the first appearance cannot be younger than the "
                f"last (fad_early {fe:g} < lad_early {le:g}).")
        if fl < ll:
            raise ValueError(
                f"{name}: the first appearance cannot be younger than the "
                f"last (fad_late {fl:g} < lad_late {ll:g}).")

        object.__setattr__(self, "group",
                           _optional_text(self.group, f"{name}: group"))
        object.__setattr__(self, "id", _optional_text(self.id, f"{name}: id"))
        occ = self.occurrences
        if occ is not None and (isinstance(occ, bool)
                                or not isinstance(occ, int) or occ < 0):
            raise ValueError(f"{name}: occurrences must be a non-negative "
                             f"integer or null, got {occ!r}")
        if self.extant is not None and not isinstance(self.extant, bool):
            raise ValueError(f"{name}: extant must be true, false or null, "
                             f"got {self.extant!r}")

    def range_for(self, policy: str = "midpoint") -> Tuple[float, float]:
        """
        The (FAD, LAD) this interval stands for under a range policy.

        | policy     | FAD              | LAD              | meaning              |
        | ---------- | ---------------- | ---------------- | -------------------- |
        | `maximum`  | `fad_early`      | `lad_late`       | longest defensible   |
        | `minimum`  | `fad_late`       | `lad_early`      | shortest defensible  |
        | `midpoint` | bracket midpoint | bracket midpoint | the usual compromise |

        Under ``minimum``, overlapping brackets would make the range run
        backwards.  The shortest defensible range is then none at all, and it
        is placed in the middle of the overlap.  The other two policies cannot
        invert, because the brackets nest.

        Whatever the policy, a living taxon's LAD is the present.  Without
        that, the midpoint of a Holocene bracket kills every living species
        thousands of secular years ago.

        Args:
            policy: One of `POLICIES`.

        Returns:
            ``(fad, lad)`` in secular years before present, ``fad >= lad``.
        """
        _choice(policy, POLICIES, "policy")
        if policy == "maximum":
            fad, lad = self.fad_early, self.lad_late
        elif policy == "minimum":
            fad, lad = self.fad_late, self.lad_early
            if fad < lad:
                fad = lad = (self.fad_late + self.lad_early) / 2.0
        else:
            fad = (self.fad_early + self.fad_late) / 2.0
            lad = (self.lad_early + self.lad_late) / 2.0
        if self.extant is True:
            lad = 0.0
        return fad, lad


@dataclass(frozen=True)
class IntervalDataset:
    """
    A set of intervals and what is known about them as a whole.

    Intervals are always in years; `unit` records what the source file was in.

    Attributes:
        label: Display name of the dataset, e.g. the clade.
        intervals: The ranges, in secular years.
        rank: Taxonomic rank of the rows ("species", "genus"), if they have
            one.  A curve of originating genera is not a speciation curve, and
            a chart comparing datasets of different rank should say so.
        group_rank: The rank `Interval.group` names ("family", "order").
        clade_extinct: The whole clade is extinct.  Overrides every row's
            `Interval.extant`, which source databases get wrong: PBDB marks a
            Jurassic ammonite genus as living.
        unit: The unit the source file was in, one of `UNITS`.
        source: Provenance, carried through unread.
    """

    label: str
    intervals: Tuple[Interval, ...]
    rank: Optional[str] = None
    group_rank: Optional[str] = None
    clade_extinct: bool = False
    unit: str = "yr"
    source: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        if not isinstance(self.label, str) or not self.label:
            raise ValueError(
                f"label must be a non-empty string, got {self.label!r}")
        intervals = tuple(self.intervals)
        if not intervals:
            raise ValueError(f"dataset {self.label!r} has no intervals.")
        for i, interval in enumerate(intervals):
            if not isinstance(interval, Interval):
                raise ValueError(f"intervals[{i}] must be an Interval, got "
                                 f"{type(interval).__name__}")
        if not isinstance(self.clade_extinct, bool):
            raise ValueError(f"clade_extinct must be true or false, got "
                             f"{self.clade_extinct!r}")
        if self.clade_extinct:
            intervals = tuple(
                replace(iv, extant=False) if iv.extant else iv
                for iv in intervals)
        seen: Dict[str, str] = {}
        for interval in intervals:
            if interval.id is None:
                continue
            if interval.id in seen:
                raise ValueError(
                    f"id {interval.id!r} is used twice ({seen[interval.id]!r} "
                    f"and {interval.label!r}); ids must be unique.")
            seen[interval.id] = interval.label
        object.__setattr__(self, "intervals", intervals)
        object.__setattr__(self, "rank",
                           _optional_text(self.rank, "rank"))
        object.__setattr__(self, "group_rank",
                           _optional_text(self.group_rank, "group_rank"))
        _choice(self.unit, tuple(UNITS), "unit")
        if self.source is not None and not isinstance(self.source, dict):
            raise ValueError(f"source must be an object or null, got "
                             f"{type(self.source).__name__}")


def parse_dataset(doc: Mapping[str, Any]) -> IntervalDataset:
    """
    Validate a dataset in the interchange format and convert it to years.

    The format is what ``web/tools/fetch_pbdb.py`` writes and what the upload
    control accepts.  Unknown keys are rejected rather than ignored, at both
    levels, because a misspelt ``lad_late`` silently dropped is a wrong chart.
    ``filtering``, ``summary`` and ``review`` are the fetch tool's generated
    reports; they are allowed and not read.

    Args:
        doc: The parsed JSON object.

    Returns:
        The dataset, with every bound in secular years.

    Raises:
        ValueError: On any structural or value problem, naming the row.
    """
    if not isinstance(doc, Mapping):
        raise ValueError(f"a dataset must be a JSON object, got "
                         f"{type(doc).__name__}")
    unknown = sorted(set(doc) - _DATASET_KEYS)
    if unknown:
        raise ValueError(
            f"unknown dataset key(s): {', '.join(unknown)}.  Allowed: "
            f"{', '.join(sorted(_DATASET_KEYS))}.")
    missing = [key for key in _REQUIRED_DATASET_KEYS if key not in doc]
    if missing:
        raise ValueError(f"dataset is missing {', '.join(missing)}.")
    if doc["schema"] != SCHEMA:
        raise ValueError(f"schema must be {SCHEMA!r}, got {doc['schema']!r}.")
    unit = _choice(doc["unit"], tuple(UNITS), "unit")
    scale = UNITS[unit]

    rows = doc["intervals"]
    if not isinstance(rows, list):
        raise ValueError(f"intervals must be a list, got "
                         f"{type(rows).__name__}")
    intervals: List[Interval] = []
    for i, row in enumerate(rows):
        where = f"intervals[{i}]"
        if not isinstance(row, Mapping):
            raise ValueError(f"{where} must be an object, got "
                             f"{type(row).__name__}")
        bad = sorted(set(row) - _ROW_KEYS)
        if bad:
            raise ValueError(
                f"{where}: unknown key(s) {', '.join(bad)}.  Allowed: "
                f"{', '.join(sorted(_ROW_KEYS))}.")
        absent = [key for key in _REQUIRED_ROW_KEYS if key not in row]
        if absent:
            raise ValueError(f"{where} is missing {', '.join(absent)}.")
        try:
            bounds = {key: _real(row[key], key) * scale for key in _BOUNDS}
            intervals.append(Interval(
                label=row["label"],
                group=row.get("group"),
                occurrences=row.get("occurrences"),
                extant=row.get("extant"),
                id=row.get("id"),
                **bounds,
            ))
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from None

    source = doc.get("source")
    return IntervalDataset(
        label=doc["label"],
        intervals=tuple(intervals),
        rank=doc.get("rank"),
        group_rank=doc.get("group_rank"),
        clade_extinct=doc.get("clade_extinct", False),
        unit=unit,
        source=dict(source) if isinstance(source, Mapping) else source,
    )


# ----------------------------------------------------------------------- csv
#
# A CSV is the same dataset spelled the way a spreadsheet writes it, and is
# read by translating it into the JSON document and handing that to
# `parse_dataset`, so every rule lives in one place.  This layer only knows
# CSV: where the header ends, what the columns are called, and how a cell
# becomes a number.  The web front end ports it line for line
# (``web/src/model/ranges.ts``), and both are pinned to the same cases in
# ``tests/data/ranges_csv/``, so the parser is written out rather than taken
# from the `csv` module, whose handling of malformed quoting has no
# counterpart in the browser.

#: The suffix on a bound column names its unit: ``fad_early_ma`` is in Ma.
_CSV_UNITS = {"ma": "Ma", "ka": "ka", "yr": "yr"}
_CSV_TEXT_COLUMNS = ("id", "label", "group")
_CSV_COLUMNS = ("id", "label", "group", *(f"{b}_<unit>" for b in _BOUNDS),
                "occurrences", "extant")
_CSV_HEADER_KEYS = ("label", "rank", "group_rank", "clade_extinct", "source")
_CSV_BOUND = re.compile(r"(fad_early|fad_late|lad_early|lad_late)_([a-z]+)")
#: ``key: value``.  Not ``key://``, so a comment may start with a URL.
_CSV_HEADER_FIELD = re.compile(
    r"([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?)\s*:(?!//)(.*)")
#: A plain decimal.  Narrower than ``float()``, which would also take
#: ``inf``, ``nan`` and ``1_000``, and than JavaScript's ``Number()``, which
#: would take ``0x10`` -- so a cell means the same number on both sides.
_CSV_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_CSV_WHOLE = re.compile(r"\d+")
_CSV_ROW_INDEX = re.compile(r"intervals\[(\d+)\]")


def _csv_records(text: str, line: int) -> List[Tuple[int, List[str]]]:
    """Split CSV text into (first line, cells) records, RFC 4180 quoting."""
    records: List[Tuple[int, List[str]]] = []
    i, n = 0, len(text)
    while i < n:
        start, row = line, []
        while True:
            j = i
            while j < n and text[j] in " \t":
                j += 1
            if j < n and text[j] == '"':
                opened, i, parts = line, j + 1, []
                while True:
                    if i >= n:
                        raise ValueError(
                            f"line {opened}: a quoted value is never closed.")
                    c = text[i]
                    if c == '"':
                        if i + 1 < n and text[i + 1] == '"':
                            parts.append('"')
                            i += 2
                            continue
                        i += 1
                        break
                    if c == "\n" or (c == "\r" and text[i + 1:i + 2] != "\n"):
                        line += 1
                    parts.append(c)
                    i += 1
                while i < n and text[i] in " \t":
                    i += 1
                if i < n and text[i] not in ",\r\n":
                    raise ValueError(
                        f"line {line}: a quoted value must be followed by a "
                        f"comma or the end of the line.")
                row.append("".join(parts))
            else:
                while j < n and text[j] not in ",\r\n":
                    j += 1
                row.append(text[i:j])
                i = j
            if i < n and text[i] == ",":
                i += 1
                continue
            break
        if i < n:
            i += 2 if text[i:i + 2] == "\r\n" else 1
            line += 1
        records.append((start, row))
    return records


def _csv_header(text: str) -> Tuple[Dict[str, Any], List[str], int, int]:
    """
    Read the leading ``#`` lines.  Returns the fields, the comments, where
    the column names begin (offset), and that line's number.
    """
    fields: Dict[str, Any] = {}
    comments: List[str] = []
    pos, line, n = 0, 1, len(text)
    while pos < n:
        end = pos
        while end < n and text[end] not in "\r\n":
            end += 1
        content = text[pos:end].strip()
        if content and not content.startswith("#"):
            break
        pos = end + (2 if text[end:end + 2] == "\r\n" else 1)
        here, line = line, line + 1
        content = content[1:].strip()
        match = _CSV_HEADER_FIELD.fullmatch(content)
        if not match:
            if content:
                comments.append(content)
            continue
        key, value = match.group(1), match.group(2).strip()
        if key == "unit":
            raise ValueError(
                f"line {here}: the unit goes in the column names, not the "
                f"header -- fad_early_ma, fad_early_ka or fad_early_yr.")
        if not (key in _CSV_HEADER_KEYS or key.startswith("source.")):
            raise ValueError(
                f"line {here}: unknown header key '{key}'.  Allowed: "
                f"{', '.join(sorted(_CSV_HEADER_KEYS))}, source.<field>.  A "
                f"'#' line that does not begin 'key:' is a comment.")
        # `source` is the source's name; the rest of it is `source.<field>`.
        canonical = "source.name" if key == "source" else key
        if canonical in fields:
            raise ValueError(f"line {here}: '{key}' is given twice.")
        if not value:
            raise ValueError(f"line {here}: '{key}' has no value.")
        if key == "clade_extinct":
            if value.lower() not in ("true", "false"):
                raise ValueError(
                    f"line {here}: clade_extinct must be true or false, "
                    f"got '{value}'.")
            fields[canonical] = value.lower() == "true"
        else:
            fields[canonical] = value
    return fields, comments, pos, line


def _csv_columns(names: List[str], line: int) -> Tuple[List[str], str]:
    """Map column names to document keys; returns the keys and the unit."""
    if len(names) == 1:
        for sep, called in ((";", "semicolons"), ("\t", "tabs")):
            if sep in names[0]:
                raise ValueError(
                    f"line {line}: the column names are separated by "
                    f"{called}.  Save the file as comma-separated values.")
    keys: List[str] = []
    units: List[str] = []
    unknown: List[str] = []
    for raw in names:
        name = raw.strip().lower()
        match = _CSV_BOUND.fullmatch(name)
        if name in _BOUNDS:
            raise ValueError(
                f"line {line}: column '{name}' needs its unit: {name}_ma, "
                f"{name}_ka or {name}_yr.")
        if match and match.group(2) in _CSV_UNITS:
            key = match.group(1)
            units.append(match.group(2))
        elif name in _CSV_TEXT_COLUMNS or name in ("occurrences", "extant"):
            key = name
        elif name == "":
            key = ""
        else:
            unknown.append(f"'{raw.strip()}'")
            continue
        if key and key in keys:
            raise ValueError(f"line {line}: column '{name}' appears twice.")
        keys.append(key)
    if unknown:
        raise ValueError(
            f"line {line}: unknown column(s) {', '.join(unknown)}.  Allowed: "
            f"{', '.join(_CSV_COLUMNS)}, where <unit> is ma, ka or yr.")
    if len(set(units)) > 1:
        raise ValueError(
            f"line {line}: the bound columns mix units "
            f"({', '.join(sorted(set(units)))}); use one.")
    unit = units[0] if units else "<unit>"
    missing = [k if k == "label" else f"{k}_{unit}"
               for k in ("label", *_BOUNDS) if k not in keys]
    if missing:
        raise ValueError(
            f"line {line}: missing column(s) {', '.join(missing)}.")
    return keys, unit


def _csv_cell(key: str, column: str, cell: str, line: int) -> Any:
    if key in _BOUNDS:
        if not cell:
            raise ValueError(f"line {line}: {column} is empty.")
        if not _CSV_NUMBER.fullmatch(cell):
            raise ValueError(
                f"line {line}: {column} must be a number, got '{cell}'.")
        return float(cell)
    if key == "occurrences":
        if not _CSV_WHOLE.fullmatch(cell):
            raise ValueError(
                f"line {line}: occurrences must be a whole number, got "
                f"'{cell}'.")
        return int(cell)
    if key == "extant":
        if cell.lower() not in ("true", "false"):
            raise ValueError(
                f"line {line}: extant must be true, false or empty, got "
                f"'{cell}'.")
        return cell.lower() == "true"
    return cell


def _csv_parse(text: str, label: Optional[str]
               ) -> Tuple[Dict[str, Any], List[int]]:
    if text.startswith("\ufeff"):
        text = text[1:]
    fields, comments, offset, first = _csv_header(text)
    records = [(line, cells) for line, cells in _csv_records(text[offset:], first)
               if any(c.strip() for c in cells)]
    if not records:
        raise ValueError("the file has no column names.")
    head_line, names = records[0]
    keys, unit = _csv_columns(names, head_line)
    columns = [name.strip() for name in names]

    rows: List[Dict[str, Any]] = []
    lines: List[int] = []
    for line, cells in records[1:]:
        if cells[0].strip().startswith("#"):
            raise ValueError(
                f"line {line}: '#' lines belong above the column names.")
        if len(cells) > len(keys):
            if any(c.strip() for c in cells[len(keys):]):
                raise ValueError(
                    f"line {line}: {len(cells)} values, but only "
                    f"{len(keys)} columns.")
            cells = cells[:len(keys)]
        row: Dict[str, Any] = {}
        for index, key in enumerate(keys):
            cell = cells[index].strip() if index < len(cells) else ""
            if not key:
                if cell:
                    raise ValueError(
                        f"line {line}: a value sits under a column with no "
                        f"name.")
                continue
            if not cell and key not in _BOUNDS:
                continue
            row[key] = _csv_cell(key, columns[index], cell, line)
        rows.append(row)
        lines.append(line)

    doc: Dict[str, Any] = {}
    if comments:
        doc["$comment"] = comments
    doc["schema"] = SCHEMA
    name = fields.pop("label", None) or label
    if not name:
        raise ValueError(
            "the file has no label: add a '# label: <name>' line above the "
            "column names.")
    doc["label"] = name
    for key in ("rank", "group_rank", "clade_extinct"):
        if key in fields:
            doc[key] = fields.pop(key)
    source = {key[len("source."):]: value for key, value in fields.items()}
    if source:
        doc["source"] = source
    doc["unit"] = _CSV_UNITS[unit]
    doc["intervals"] = rows
    return doc, lines


def csv_document(text: str, label: Optional[str] = None) -> Dict[str, Any]:
    """
    Translate a CSV into the interchange document, without validating it.

    The layout, which is what a spreadsheet writes::

        # label: Hand-entered turtles
        # rank: species
        # source: Smith (2020), table 3
        label,group,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma
        Emys orbicularis,Emydidae,5.3,3.6,0.0117,0

    Column names say the unit, as ``_age``/``_date`` say a convention in the
    rest of the package: ``fad_early_ma``, ``_ka`` or ``_yr``, one unit for
    all four.  ``label`` and the four bounds are required; ``id``, ``group``,
    ``occurrences`` and ``extant`` may be added, and an empty cell in them is
    null.  Leading ``# key: value`` lines set ``label``, ``rank``,
    ``group_rank``, ``clade_extinct``, ``source`` (the source's name) and
    ``source.<field>``; any other ``#`` line is a comment, kept in
    ``$comment``.

    Args:
        text: The file's contents.
        label: The dataset's label when the file has no ``# label:`` line --
            a front end passes the file name.

    Returns:
        The document `parse_dataset` takes.

    Raises:
        ValueError: On a problem the CSV layer can see, naming the line.
    """
    return _csv_parse(text, label)[0]


def parse_csv(text: str, label: Optional[str] = None) -> IntervalDataset:
    """
    Read a CSV dataset: `csv_document`, then `parse_dataset`.

    A row error from `parse_dataset` names the file line, not the
    ``intervals[i]`` index, which means nothing to someone holding a CSV.

    Raises:
        ValueError: On any problem, naming the line.
    """
    doc, lines = _csv_parse(text, label)
    try:
        return parse_dataset(doc)
    except ValueError as exc:
        message = str(exc)
        match = _CSV_ROW_INDEX.match(message)
        if not match:
            raise
        raise ValueError(f"line {lines[int(match.group(1))]}"
                         f"{message[match.end():]}") from None


def load_dataset(path: "str | os.PathLike[str]") -> IntervalDataset:
    """
    Read a dataset file: ``card.ranges/1`` JSON, or a CSV (`csv_document`).

    Args:
        path: The file.  A ``.csv`` suffix selects the CSV reader, whose
            dataset label defaults to the file's name.

    Returns:
        The validated dataset, in years.
    """
    name = os.fspath(path)
    with open(name, encoding="utf-8") as handle:
        if name.lower().endswith(".csv"):
            stem = os.path.splitext(os.path.basename(name))[0]
            return parse_csv(handle.read(), label=stem)
        return parse_dataset(json.load(handle))


# ------------------------------------------------------------------- mapping

@dataclass(frozen=True)
class MappedInterval:
    """
    One interval in young-earth time.

    Every age is an AGE.  `in_range` describes the FAD: when it is False the
    record starts before anything the calibration can date, `fad_true_age` is
    None, and a chart draws the bar running off its old end.  The LAD is
    still mapped if it is in range.

    Attributes:
        label: As on the `Interval`.
        group: As on the `Interval`.
        id: As on the `Interval`.
        extant: As on the `Interval`, after any `IntervalDataset.clade_extinct`
            override.
        occurrences: As on the `Interval`.
        fad_secular_age: FAD under the policy, secular years.
        lad_secular_age: LAD under the policy; 0 for a living taxon.
        in_range: The FAD is no older than the model's maximum secular age.
        fad_true_age: FAD in true years before present, or None if out of
            range.
        lad_true_age: LAD in true years before present, or None if out of
            range.
        fad_bracket_true: The FAD bracket, mapped: (early, late) true AGEs,
            each None if past the calibration.  The whisker a chart draws.
        lad_bracket_true: The LAD bracket, mapped likewise; None for a living
            taxon, whose LAD is the present by assertion, not observation.
        duration_true: True years from FAD to LAD; 0 for a zero-length range;
            None unless both ends are in range.
        acceleration: Secular years per true year across the range; None
            unless the range has positive true duration.
    """

    label: str
    group: Optional[str]
    id: Optional[str]
    extant: Optional[bool]
    occurrences: Optional[int]
    fad_secular_age: float
    lad_secular_age: float
    in_range: bool
    fad_true_age: Optional[float]
    lad_true_age: Optional[float]
    fad_bracket_true: Tuple[Optional[float], Optional[float]]
    lad_bracket_true: Optional[Tuple[Optional[float], Optional[float]]]
    duration_true: Optional[float]
    acceleration: Optional[float]

    @property
    def zero_length(self) -> bool:
        """The FAD and LAD are the same instant: one stratigraphic bin."""
        return self.fad_secular_age == self.lad_secular_age


class _TrueAges:
    """
    Secular AGE -> true AGE for one model, cached, with the boundary snap.

    Cached because fossil bounds are stratigraphic bin edges and repeat
    heavily: 2,836 ammonoid genera have 126 distinct bounds, so the cache
    turns 17,016 root finds into a few hundred.
    """

    def __init__(self, model: DecayModel, chronology: Chronology):
        if not isinstance(model, DecayModel):
            raise ValueError(f"model must be a DecayModel, got "
                             f"{type(model).__name__}")
        if not isinstance(chronology, Chronology):
            raise ValueError(f"chronology must be a Chronology, got "
                             f"{type(chronology).__name__}")
        self._model = model
        self._present = chronology.present_date
        self.max_secular_age = model.max_secular_age(self._present)
        self._anchors = tuple(
            (model.forward_age(age, self._present), age)
            for age in (chronology.flood_start_age, chronology.flood_end_age))
        self._cache: Dict[float, float] = {0.0: 0.0}

    def __call__(self, secular_age: float) -> Optional[float]:
        if secular_age > self.max_secular_age:
            return None
        true_age = self._cache.get(secular_age)
        if true_age is None:
            for anchor_secular, anchor_age in self._anchors:
                if math.isclose(secular_age, anchor_secular,
                                rel_tol=BOUNDARY_RTOL):
                    true_age = anchor_age
                    break
            else:
                true_age = self._model.inverse_age(secular_age, self._present)
            self._cache[secular_age] = true_age
        return true_age


def map_intervals(
    model: DecayModel,
    chronology: Chronology,
    intervals: Iterable[Interval],
    policy: str = "midpoint",
) -> Tuple[MappedInterval, ...]:
    """
    Map each interval's FAD, LAD and brackets into true years before present.

    Args:
        model: A calibrated model.
        chronology: Supplies the present and the Flood.  It should be the one
            the model was calibrated against.
        intervals: The ranges, in secular years -- typically
            ``dataset.intervals``.
        policy: One of `POLICIES`; see `Interval.range_for`.

    Returns:
        One `MappedInterval` per input, in input order.
    """
    _choice(policy, POLICIES, "policy")
    intervals = tuple(intervals)
    for i, interval in enumerate(intervals):
        if not isinstance(interval, Interval):
            raise ValueError(f"intervals[{i}] must be an Interval, got "
                             f"{type(interval).__name__}")
    true_age = _TrueAges(model, chronology)

    mapped = []
    for interval in intervals:
        fad_secular, lad_secular = interval.range_for(policy)
        fad_true, lad_true = true_age(fad_secular), true_age(lad_secular)
        duration = acceleration = None
        if fad_true is not None and lad_true is not None:
            # Inversion is monotone, so this is >= 0 except for root-finder
            # noise between two secular ages a fraction of a year apart.
            duration = max(0.0, fad_true - lad_true)
            if duration > 0.0:
                acceleration = (fad_secular - lad_secular) / duration
        mapped.append(MappedInterval(
            label=interval.label,
            group=interval.group,
            id=interval.id,
            extant=interval.extant,
            occurrences=interval.occurrences,
            fad_secular_age=fad_secular,
            lad_secular_age=lad_secular,
            in_range=fad_true is not None,
            fad_true_age=fad_true,
            lad_true_age=lad_true,
            fad_bracket_true=(true_age(interval.fad_early),
                              true_age(interval.fad_late)),
            lad_bracket_true=(None if interval.extant is True else
                              (true_age(interval.lad_early),
                               true_age(interval.lad_late))),
            duration_true=duration,
            acceleration=acceleration,
        ))
    return tuple(mapped)


def days_after_onset(true_age: float, chronology: Chronology) -> float:
    """
    Days since the Flood's onset at a true AGE; negative before it.

    Args:
        true_age: True years before present.
        chronology: Supplies the Flood's onset.

    Returns:
        Julian days (`DAYS_PER_YEAR` to the year).
    """
    return (chronology.flood_start_age - true_age) * DAYS_PER_YEAR


def years_after_flood(true_age: float, chronology: Chronology) -> float:
    """
    Years since the Flood's end at a true AGE; negative before it.

    Args:
        true_age: True years before present.
        chronology: Supplies the Flood's end.

    Returns:
        True years.
    """
    return chronology.flood_end_age - true_age


# -------------------------------------------------------------------- window

@dataclass(frozen=True)
class _Span:
    """One mapped interval as DATEs, which is the direction time runs."""

    fad: float          # -inf when older than the calibration reaches
    lad: float          # -inf when the whole range is
    point: bool
    extant: bool


def _spans(mapped: Sequence[MappedInterval],
           chronology: Chronology) -> Tuple[_Span, ...]:
    if not isinstance(chronology, Chronology):
        raise ValueError(f"chronology must be a Chronology, got "
                         f"{type(chronology).__name__}")
    mapped = tuple(mapped)
    if not mapped:
        raise ValueError("there are no intervals to place.")
    spans = []
    for i, row in enumerate(mapped):
        if not isinstance(row, MappedInterval):
            raise ValueError(f"mapped[{i}] must be a MappedInterval, got "
                             f"{type(row).__name__}")
        fad = (-math.inf if row.fad_true_age is None
               else chronology.age_to_date(row.fad_true_age))
        lad = (-math.inf if row.lad_true_age is None
               else chronology.age_to_date(row.lad_true_age))
        spans.append(_Span(fad, lad, row.zero_length, row.extant is True))
    return tuple(spans)


def _in_flood(span: _Span, start: float, end: float) -> bool:
    """Any part of the range lies inside the Flood, by the boundary rule."""
    if span.point:
        return start <= span.fad < end
    return span.fad < end and span.lad > start


def _after_flood(span: _Span, end: float) -> bool:
    """Any part of the range lies after the Flood, by the boundary rule."""
    if span.point:
        return span.fad >= end
    return span.lad > end


def _visible(span: _Span, old: float, young: float) -> bool:
    if span.point:
        return old <= span.fad <= young
    return span.fad < young and span.lad > old


@dataclass(frozen=True)
class Window:
    """
    The part of the timeline to draw, and how.

    The FAD census (`out_of_range` + `pre_flood` + `in_flood` + `post_flood`)
    always sums to the number of intervals, whatever the extent, so a chart
    can report where the record is even when the window hides some of it.

    Attributes:
        extent: The `EXTENTS` value asked for.
        layout: One of `LAYOUTS`.  ``post_flood`` when no range reaches into
            the Flood, ``flood`` when none reaches past it, ``split`` when
            both, and ``full`` for the whole-timeline extent, which is one
            linear axis.
        true_age_span: (oldest, youngest) true AGE the window covers.
        flood_days: (first, last) day after onset the Flood panel covers, or
            None when the layout has no Flood panel.
        post_flood_years: (first, last) year after the Flood's end the
            post-Flood panel covers, or None.
        flood_scale: Suggested scale for the Flood panel, "linear" or "log".
        post_flood_scale: Suggested scale for the post-Flood panel.  A log
            axis needs a positive floor, which a ``split`` panel starting at
            year 0 does not have; choosing it is the chart's business.
        visible: Intervals with any part inside the window.
        clipped_old: Intervals reaching past the window's old edge, including
            every out-of-range one.
        clipped_young: Intervals reaching past its young edge.
        out_of_range: FADs older than the calibration reaches.
        pre_flood: FADs before the Flood's onset.
        in_flood: FADs inside the Flood: at or after its onset, before its
            end.
        post_flood: FADs at or after the Flood's end.
    """

    extent: str
    layout: str
    true_age_span: Tuple[float, float]
    flood_days: Optional[Tuple[float, float]]
    post_flood_years: Optional[Tuple[float, float]]
    flood_scale: str
    post_flood_scale: str
    visible: int
    clipped_old: int
    clipped_young: int
    out_of_range: int
    pre_flood: int
    in_flood: int
    post_flood: int


def _scale(spans: Sequence[_Span], lo: float, hi: float,
           phase: str, start: float, end: float) -> str:
    """Log when most of a panel's FADs crowd the end nearest the Flood."""
    fads = [s.fad for s in spans if lo <= s.fad <= hi
            and (start <= s.fad < end if phase == "flood" else s.fad >= end)]
    if not fads or hi <= lo:
        return "linear"
    edge = lo + _LOG_FRACTION * (hi - lo)
    crowded = sum(1 for fad in fads if fad <= edge)
    return "log" if crowded > _LOG_SHARE * len(fads) else "linear"


def window_for(
    mapped: Sequence[MappedInterval],
    chronology: Chronology,
    extent: str = "data",
) -> Window:
    """
    Where the data is, and how to lay it out.

    ``data`` reads the layout off the ranges: the Flood panel runs from the
    oldest FAD inside the Flood to the youngest LAD there (or to its end, if
    ranges continue past it), and the post-Flood panel from the Flood's end
    (or the oldest FAD, if nothing is inside the Flood) to the youngest LAD.
    ``flood`` is the whole Flood year, whatever the data.  ``full`` is the
    whole timeline, Creation to the present.

    Args:
        mapped: Output of `map_intervals`.
        chronology: The one the intervals were mapped under.
        extent: One of `EXTENTS`.

    Returns:
        The `Window`.

    Raises:
        ValueError: For the ``data`` extent when no range reaches the Flood
            or anything after it, and for the ``flood`` extent under an
            instantaneous Flood, which has no year to show.
    """
    _choice(extent, EXTENTS, "extent")
    spans = _spans(mapped, chronology)
    start, end = chronology.flood_start_date, chronology.flood_end_date
    present = chronology.present_date

    def day(date: float) -> float:
        return (date - start) * DAYS_PER_YEAR

    flood_days = post_years = None
    if extent == "full":
        layout, old, young = "full", 0.0, present
    elif extent == "flood":
        if end <= start:
            raise ValueError("an instantaneous Flood has no year to show; "
                             "use the 'data' or 'full' extent.")
        layout, old, young = "flood", start, end
        flood_days = (0.0, day(end))
    else:
        inside = [s for s in spans if _in_flood(s, start, end)]
        after = [s for s in spans if _after_flood(s, end)]
        if not inside and not after:
            raise ValueError(
                "no interval reaches the Flood or anything after it, so "
                "there is no data extent to show: every range is older than "
                "the calibration reaches, or ends before the Flood.")
        if inside:
            old = min(max(s.fad, start) for s in inside)
        else:
            old = min(s.fad for s in after)
        if after:
            young = max(s.lad for s in after)
        else:
            young = max(min(s.lad, end) for s in inside)
        if inside and after:
            layout = "split"
            flood_days = (day(old), day(end))
            post_years = (0.0, young - end)
        elif inside:
            layout = "flood"
            flood_days = (day(old), day(young))
        else:
            layout = "post_flood"
            post_years = (old - end, young - end)

    flood_scale = post_scale = "linear"
    if flood_days is not None:
        flood_scale = _scale(spans, max(old, start), min(young, end),
                             "flood", start, end)
    if post_years is not None:
        post_scale = _scale(spans, max(old, end), young,
                            "post_flood", start, end)

    census = {"out_of_range": 0, "pre_flood": 0, "in_flood": 0,
              "post_flood": 0}
    for s in spans:
        if s.fad == -math.inf:
            census["out_of_range"] += 1
        elif s.fad < start:
            census["pre_flood"] += 1
        elif s.fad < end:
            census["in_flood"] += 1
        else:
            census["post_flood"] += 1

    return Window(
        extent=extent,
        layout=layout,
        true_age_span=(chronology.date_to_age(old),
                       chronology.date_to_age(young)),
        flood_days=flood_days,
        post_flood_years=post_years,
        flood_scale=flood_scale,
        post_flood_scale=post_scale,
        visible=sum(1 for s in spans if _visible(s, old, young)),
        clipped_old=sum(1 for s in spans if s.fad < old),
        clipped_young=sum(1 for s in spans if s.lad > young),
        **census,
    )


def suggest_scale(
    mapped: Sequence[MappedInterval],
    chronology: Chronology,
    panel: str,
    extent: str = "data",
) -> str:
    """
    Linear or log for one panel of a window.

    Log when more than half the panel's FADs sit in the tenth of it nearest
    the Flood.  Proboscidea's post-Flood panel at K/Pg is the case that needs
    it: the first 36 Myr of its record land in 197 years of a 4,400-year
    window.  A panel the window does not have, or one with no FADs, is
    "linear".

    Args:
        mapped: Output of `map_intervals`.
        chronology: The one the intervals were mapped under.
        panel: One of `PANELS`.
        extent: One of `EXTENTS`; the panel's span depends on it.

    Returns:
        "linear" or "log".
    """
    _choice(panel, PANELS, "panel")
    window = window_for(mapped, chronology, extent)
    return window.flood_scale if panel == "flood" else window.post_flood_scale


# --------------------------------------------------------------------- rates

@dataclass(frozen=True)
class RateBin:
    """
    Originations and extinctions in one bin.

    Inside the Flood, `lo`/`hi` are days after its onset and the rates are
    per day; after it, years after its end and per year.  They are never
    converted into each other.

    A FAD is counted in the bin where its range begins and a LAD where it
    ends, so a range starting on an edge belongs to the later bin and one
    ending on an edge to the earlier.  Ranges of zero length count both in
    the bin holding their one instant.  A living taxon's LAD is not an
    extinction.  FADs before the Flood's onset, or older than the calibration
    reaches, fall in no bin.

    Attributes:
        phase: "flood" or "post_flood".
        lo: Bin start, in the phase's unit.
        hi: Bin end.  The bin holding the present is cut there.
        originations: FADs in the bin.
        extinctions: LADs of non-living taxa in the bin.
        origination_rate: originations / (hi - lo), per day or per year.
        extinction_rate: extinctions / (hi - lo).
        standing_diversity: Ranges present at any time in the bin.
        median_duration: Median duration of the ranges originating here, in
            the phase's unit; None if none originate.
        turnover_resolved: False when that median is shorter than the bin.
            Most taxa then start and end in the same bin, origination and
            extinction counts coincide by construction, and their difference
            means nothing.
    """

    phase: str
    lo: float
    hi: float
    originations: int
    extinctions: int
    origination_rate: float
    extinction_rate: float
    standing_diversity: int
    median_duration: Optional[float]
    turnover_resolved: bool

    @property
    def unit(self) -> str:
        """The unit of `lo` and `hi`: "day" inside the Flood, "year" after."""
        return "day" if self.phase == "flood" else "year"


def _flood_edges(flood_bins: Sequence[float],
                 chronology: Chronology) -> Tuple[float, ...]:
    edges = tuple(_real(edge, "flood_bins edge") for edge in flood_bins)
    length = chronology.flood_duration * DAYS_PER_YEAR
    if not edges:
        return edges
    if length <= 0.0:
        raise ValueError("an instantaneous Flood has no days to bin; pass "
                         "flood_bins=().")
    if len(edges) < 2 or any(b <= a for a, b in zip(edges, edges[1:])):
        raise ValueError(f"flood_bins must be at least two strictly "
                         f"increasing edges, got {flood_bins!r}")
    if edges[0] != 0.0 or not math.isclose(edges[-1], length, rel_tol=1e-9):
        raise ValueError(
            f"flood_bins must run from day 0 to the Flood's length, "
            f"{length:g} days; got {edges[0]:g} to {edges[-1]:g}.")
    return edges


def _post_flood_edges(
    post_flood_bins: Sequence[Tuple[float, Optional[float]]],
) -> Tuple[Tuple[float, Optional[float]], ...]:
    bins = []
    for i, pair in enumerate(post_flood_bins):
        try:
            lo, hi = pair
        except (TypeError, ValueError):
            raise ValueError(f"post_flood_bins[{i}] must be a (lo, hi) pair, "
                             f"got {pair!r}") from None
        lo = _real(lo, f"post_flood_bins[{i}] lo")
        if hi is None:
            if i != len(post_flood_bins) - 1:
                raise ValueError("only the last post_flood_bins entry may "
                                 "run to the present (hi=None).")
        else:
            hi = _real(hi, f"post_flood_bins[{i}] hi")
            if hi <= lo:
                raise ValueError(f"post_flood_bins[{i}] is empty or "
                                 f"reversed: {pair!r}")
        if not bins and lo != 0.0:
            raise ValueError("post_flood_bins must start at year 0, the "
                             "Flood's end.")
        if bins and bins[-1][1] != lo:
            raise ValueError(f"post_flood_bins must be contiguous; entry {i} "
                             f"starts at {lo:g}, not {bins[-1][1]:g}.")
        bins.append((lo, hi))
    return tuple(bins)


def rate_bins(
    mapped: Sequence[MappedInterval],
    chronology: Chronology,
    flood_bins: Sequence[float] = FLOOD_BINS,
    post_flood_bins: Sequence[Tuple[float, Optional[float]]] = POST_FLOOD_BINS,
) -> Tuple[RateBin, ...]:
    """
    Origination and extinction counts in bins fixed relative to the Flood.

    The bins are anchored to the chronology's Flood, which no calibration
    moves, so the same bins hold under every preset of a chronology and their
    curves can be laid side by side.  That is the point: the aggregate rate,
    ranges divided by window length, comes out flat across calibrations,
    because both ends of the window are pinned by things the calibration
    cannot move.  What moves is where inside the window the ranges fall.

    Args:
        mapped: Output of `map_intervals`.
        chronology: The one the intervals were mapped under.
        flood_bins: Edges in days after the Flood's onset, from 0 to its
            length.  Empty for no Flood bins, which an instantaneous Flood
            requires.
        post_flood_bins: Contiguous (lo, hi) years after the Flood's end,
            from 0; the last hi may be None, meaning the present.

    Returns:
        The Flood's bins, then the post-Flood ones, in time order.
    """
    spans = _spans(mapped, chronology)
    start, end = chronology.flood_start_date, chronology.flood_end_date
    present = chronology.present_date

    # (phase, lo, hi, first DATE, last DATE, closed at last DATE)
    edges = _flood_edges(flood_bins, chronology)
    layout = []
    for i, (lo, hi) in enumerate(zip(edges, edges[1:])):
        last = i == len(edges) - 2
        layout.append(("flood", lo, hi, start + lo / DAYS_PER_YEAR,
                       end if last else start + hi / DAYS_PER_YEAR, False))
    to_present = present - end
    for lo, hi in _post_flood_edges(post_flood_bins):
        if lo >= to_present:
            break
        if hi is None or hi >= to_present:
            layout.append(("post_flood", lo, to_present, end + lo, present,
                           True))
            break
        layout.append(("post_flood", lo, hi, end + lo, end + hi, False))

    bins = []
    for phase, lo, hi, first, last, closed in layout:
        def holds(date: float) -> bool:
            return first <= date < last or (closed and date == last)

        unit = DAYS_PER_YEAR if phase == "flood" else 1.0
        born = [s for s in spans if holds(s.fad)]
        died = sum(1 for s in spans if not s.extant and (
            holds(s.lad) if s.point else first < s.lad <= last))
        standing = sum(1 for s in spans if (
            holds(s.fad) if s.point else s.fad < last and s.lad > first))
        width = hi - lo
        mid = median((s.lad - s.fad) * unit for s in born) if born else None
        bins.append(RateBin(
            phase=phase,
            lo=lo,
            hi=hi,
            originations=len(born),
            extinctions=died,
            origination_rate=len(born) / width,
            extinction_rate=died / width,
            standing_diversity=standing,
            median_duration=mid,
            turnover_resolved=mid is None or mid >= width,
        ))
    return tuple(bins)


# ------------------------------------------------------------------- csv out

#: What `to_csv` can write: the rate bins, or every range as mapped.
CSV_TABLES: Tuple[str, ...] = ("bins", "ranges")

#: Columns of the ``bins`` table.  `unit` is on every row because ``lo``,
#: ``hi``, the rates and ``median_duration`` are in days inside the Flood and
#: years after it, and a file that left the unit in a header would be
#: misread by the first person to sort it.
BIN_COLUMNS: Tuple[str, ...] = (
    "phase", "lo", "hi", "unit", "originations", "extinctions",
    "origination_rate", "extinction_rate", "standing_diversity",
    "median_duration", "turnover_resolved",
)

#: Columns of the ``ranges`` table, one row per interval in input order.  The
#: ``_flood_day`` and ``_years_after_flood`` pairs are the same instant in the
#: unit of the side it lies on; the other of each pair is empty, never
#: converted.
RANGE_COLUMNS: Tuple[str, ...] = (
    "label", "group", "id", "extant", "occurrences",
    "fad_secular_age_yr", "lad_secular_age_yr", "in_range",
    "fad_true_age_ybp", "lad_true_age_ybp",
    "fad_phase", "lad_phase",
    "fad_flood_day", "lad_flood_day",
    "fad_years_after_flood", "lad_years_after_flood",
    "duration_true_yr", "acceleration",
)

_POLICY_TEXT = {
    "midpoint": "each appearance at its bracket's midpoint",
    "maximum": "oldest possible first appearance to youngest possible last",
    "minimum": ("youngest possible first appearance to oldest possible last, "
                "a point where the brackets overlap"),
}

#: Section 7 of fossil_series_plan.md, carried by every file, because the
#: number will travel further than the method.
_CAVEATS = (
    "first appearances in young-earth time under an assumed calibration, not "
    "a measured speciation rate. The model was fitted to the constraints "
    "above; the ranges were mapped through it and are not evidence for it.",
    "a first appearance is a sampling statistic. A taxon known from one "
    "occurrence originates and dies out in one observation, so the curve is "
    "partly a curve of collection effort.",
    "bracket bounds are stratigraphic bin edges, not dates. Ranges sharing an "
    "edge share an instant once mapped, so one bin's spike can be a single "
    "tie, and the worst ties sit on a calibration anchor.",
    "whether the clustering exceeds what the calibration's own time-warping "
    "produces needs a null model, which this file does not provide.",
)


def _cell(value: Any) -> str:
    """One cell: shortest round-trip floats, bare ints, lowercase booleans."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    text = str(value)
    # Quoted when it would split a row, or when pandas' comment='#' would cut
    # it short.
    if any(ch in text for ch in ',"\r\n#'):
        return '"' + text.replace('"', '""') + '"'
    return text


def _real_or_none(value: Optional[float]) -> Optional[float]:
    """A float, so ``0`` and ``0.0`` cannot both reach the file."""
    return None if value is None else float(value)


def _one_line(text: str) -> str:
    """Text for a ``#`` header line, which a newline would end early."""
    return " ".join(str(text).split())


def _phase(span: _Span, start: float, end: float, last: bool) -> str:
    """Which side of the Flood one end of a range is on, by the boundary rule."""
    date = span.lad if last else span.fad
    if date == -math.inf:
        return "out_of_range"
    if last and not span.point:
        # A LAD on a boundary ends the range on the side it occupies.
        if date <= start:
            return "pre_flood"
        return "flood" if date <= end else "post_flood"
    if date < start:
        return "pre_flood"
    return "flood" if date < end else "post_flood"


def _dataset_lines(dataset: IntervalDataset) -> List[str]:
    n = len(dataset.intervals)
    parts = [f"{n} interval{'' if n == 1 else 's'}"]
    parts.append(f"rank {dataset.rank}" if dataset.rank else "rank not stated")
    if dataset.group_rank:
        parts.append(f"grouped by {dataset.group_rank}")
    if dataset.clade_extinct:
        parts.append("clade extinct")
    lines = [_one_line(f"# dataset: {dataset.label}: {', '.join(parts)}")]
    source = dataset.source or {}
    # Only the text fields: `source` is carried through unread, and a number
    # in it could come back from a browser's JSON round trip spelled
    # differently.
    cited = [f"{prefix}{source[k]}" for k, prefix in (
        ("name", ""), ("url", ""), ("taxon_id", ""), ("retrieved", "retrieved "))
        if isinstance(source.get(k), str) and source[k]]
    if source.get("reviewed") is False:
        cited.append("not yet reviewed")
    if cited:
        lines.append(_one_line(f"# dataset source: {', '.join(cited)}"))
    return lines


def to_csv(
    model: DecayModel,
    chronology: Chronology,
    dataset: IntervalDataset,
    *,
    policy: str = "midpoint",
    table: str = "bins",
    constraints: Sequence[Any] = (),
    description: str = "custom parameters",
    generated: Optional[Any] = None,
    version: Optional[str] = None,
) -> str:
    """
    A dataset mapped through a model, as the CSV a reader can take away.

    The one function behind ``card ranges`` and the web app's download, like
    `card.series.to_csv`, so the two give identical bytes for the same
    model, dataset and timestamp; the live suite asserts it.  It maps the
    dataset itself, from the inputs, rather than accepting mapped rows, so
    nothing upstream of the bytes can differ between the two callers.

    The header carries the series file's provenance -- chronology, every
    parameter, each constraint's residual -- then the dataset, the policy,
    the FAD census, the aggregate post-Flood rate with its insensitivity
    stated, and the caveats of fossil_series_plan.md section 7.

    Args:
        model: A calibrated `GeneralModel`.
        chronology: The chronology it was calibrated against; it places the
            Flood the bins are anchored to.
        dataset: The intervals, as `load_dataset` or `parse_dataset` returns.
        policy: One of `POLICIES`.
        table: ``"bins"`` for `rate_bins`, ``"ranges"`` for one row per
            interval (`CSV_TABLES`).
        constraints: `card.series.SeriesConstraint` values, for the header.
        description: What produced the model.
        generated: Timestamp for the header, a `datetime`; defaults to now in
            UTC.  Pass it for a deterministic file.
        version: Package version for the header; defaults to the installed
            one.

    Returns:
        CSV text with ``\\n`` line endings and a trailing newline.
    """
    from .series import header_lines

    _choice(policy, POLICIES, "policy")
    _choice(table, CSV_TABLES, "table")
    if not isinstance(dataset, IntervalDataset):
        raise ValueError(f"dataset must be an IntervalDataset, got "
                         f"{type(dataset).__name__}")

    mapped = map_intervals(model, chronology, dataset.intervals, policy)
    # Only the census is read, and it is the same for every extent; "full"
    # is the one that cannot fail for want of anything to show.
    window = window_for(mapped, chronology, "full")
    spans = _spans(mapped, chronology)
    start, end = chronology.flood_start_date, chronology.flood_end_date
    on_end = sum(1 for m in mapped if m.fad_true_age is not None
                 and m.fad_true_age == chronology.flood_end_age)
    years = chronology.present_date - end

    title = ("rate bins" if table == "bins" else "mapped ranges")
    lines = [
        f"# CARD fossil ranges: {title}",
        *header_lines(model, chronology, constraints=constraints,
                      description=_one_line(description),
                      generated=generated, version=version),
        *_dataset_lines(dataset),
        f"# range policy: {policy} ({_POLICY_TEXT[policy]})",
        f"# census: of {len(mapped)} first appearances, "
        f"{window.out_of_range} are older than the calibration reaches, "
        f"{window.pre_flood} fall before the Flood, {window.in_flood} inside "
        f"it and {window.post_flood} after it; {on_end} of those sit exactly "
        "on its end",
        f"# post-Flood rate: {window.post_flood} first appearances in "
        f"{_cell(float(years))} years, {_cell(window.post_flood / years)} per "
        "year. The chronology fixes both ends of that span, so this moves "
        "only as ranges cross the Flood's end; the bins show what the "
        "calibration does",
    ]
    lines.extend(f"# caveat: {c}" for c in _CAVEATS)
    if dataset.rank != "species":
        what = (f"taxa at rank {dataset.rank}" if dataset.rank
                else "taxa of unstated rank")
        lines.append(_one_line(
            f"# caveat: the rows are {what}, not species, so this is not a "
            "speciation rate even in the sense above."))

    if table == "bins":
        lines.append(
            "# caveat: inside the Flood, lo, hi and median_duration are days "
            "after its onset and the rates are per day; after it, years after "
            "its end and per year. Never convert one into the other.")
        lines.append(
            "# caveat: where turnover_resolved is false, the ranges "
            "originating in a bin are shorter than the bin, so its "
            "originations and extinctions coincide by construction and their "
            "difference means nothing.")
        lines.append(",".join(BIN_COLUMNS))
        bins = rate_bins(mapped, chronology,
                         flood_bins=(FLOOD_BINS if chronology.flood_duration > 0
                                     else ()))
        for b in bins:
            lines.append(",".join(_cell(v) for v in (
                b.phase, float(b.lo), float(b.hi), b.unit, b.originations,
                b.extinctions, float(b.origination_rate),
                float(b.extinction_rate), b.standing_diversity,
                None if b.median_duration is None else float(b.median_duration),
                b.turnover_resolved)))
    else:
        lines.append(
            "# caveat: the _flood_day columns are days after the Flood's "
            "onset and the _years_after_flood columns years after its end; "
            "each is empty on the other side, never converted.")
        lines.append(",".join(RANGE_COLUMNS))
        for m, span in zip(mapped, spans):
            fad_phase = _phase(span, start, end, last=False)
            lad_phase = (fad_phase if span.point
                         else _phase(span, start, end, last=True))

            def day(age, phase):
                return (float(days_after_onset(age, chronology))
                        if phase == "flood" else None)

            def after(age, phase):
                return (float(years_after_flood(age, chronology))
                        if phase == "post_flood" else None)

            lines.append(",".join(_cell(v) for v in (
                m.label, m.group, m.id, m.extant, m.occurrences,
                float(m.fad_secular_age), float(m.lad_secular_age),
                m.in_range, _real_or_none(m.fad_true_age),
                _real_or_none(m.lad_true_age),
                fad_phase, lad_phase,
                day(m.fad_true_age, fad_phase), day(m.lad_true_age, lad_phase),
                after(m.fad_true_age, fad_phase),
                after(m.lad_true_age, lad_phase),
                _real_or_none(m.duration_true),
                _real_or_none(m.acceleration))))

    return "\n".join(lines) + "\n"
