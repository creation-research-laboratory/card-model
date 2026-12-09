"""
Point occurrences with coordinates, gridded into equal-angle cells, reduced to
one bracketed first appearance per (taxon, cell).

This is the layer above `card.ranges` and below any map.  The observation that
makes it small: *a (taxon, cell) pair's first appearance is a labelled
secular-age interval with a bracket on each end*, which is exactly
`card.ranges.Interval`.  So this module grids and aggregates, and everything
downstream -- the mapping into young-earth time, the boundary rules at the
Flood, `in_range`, the window and the rate bins -- is `card.ranges`, unchanged.

Two steps, one function each:

* `cell_for` places a coordinate in a cell.
* `intervals_for_cells` groups a dataset's occurrences by (taxon, cell) and
  turns each group into one `Interval`.

`card` knows nothing about where occurrences come from.  The interchange
format (`SCHEMA`, read by `parse_occurrences`) is generic, and the PaleobioDB
field names appear only in ``analysis/tools/fetch_pbdb_occurrences.py``, which
writes it.

**Conventions.**  Every age here is an AGE (years before present), following
the package's naming rule, and secular until `card.ranges` maps it.
Coordinates are degrees: latitude -90 to 90, longitude -180 to 180, as the
source databases give them and *not* rotated to any paleogeographic
reconstruction -- see `proboscidea_migration_plan.md` section 8.3 for why that
is a deliberate choice and where it is weakest.

**Cell edges.**  A cell owns its southern and western edges and not its
northern or eastern ones, so the grid is an exact partition and a point on an
edge lands deterministically rather than wherever the floating-point divide
puts it.  Latitude 90 is the one exception: there is no cell north of it, so
it is clamped into the northernmost row.  Occurrences sit on round
coordinates often enough for this to matter -- PBDB holds points at exactly
161.0 and 0.0 degrees.

**First and last appearance from a group.**  An occurrence is dated to a
bracket, not an instant, so the earliest appearance in a cell is bounded by
the oldest bracket's two bounds::

    fad_early = max(early)    fad_late = max(late)
    lad_early = min(early)    lad_late = min(late)

which is how PaleobioDB itself derives a taxon's `fea`/`fla`/`lea`/`lla`, so
a cell holding the whole record of a taxon reproduces that taxon's own range.

**Error contract**, as in `card.models` and `card.ranges`: invalid input
raises `ValueError` with prose a front end can show.  Coordinates off the
globe and non-positive cell sizes are invalid.  An occurrence older than a
calibration reaches is *not* invalid -- that is `card.ranges`' business, and
it reports it with ``in_range=False`` rather than dropping it.

**Stdlib only**, like `models.py`, `ranges.py` and `series.py`.
"""

import json
import math
import os
from collections import defaultdict
from dataclasses import dataclass
from numbers import Real
from typing import (Any, Dict, Iterable, List, Mapping, Optional, Sequence,
                    Tuple)

from .ranges import UNITS, Interval

__all__ = [
    "SCHEMA",
    "DEFAULT_CELL_DEGREES",
    "Occurrence",
    "Cell",
    "OccurrenceDataset",
    "cell_for",
    "parse_occurrences",
    "load_occurrences",
    "intervals_for_cells",
]

#: The interchange format this module reads, and
#: ``analysis/tools/fetch_pbdb_occurrences.py`` writes.
SCHEMA = "card.occurrences/1"

#: Cell size used when neither the caller nor the dataset names one.  Two
#: degrees follows Kurt Wise's NLSSS definition of a "local" area, which is
#: where the figure comes from; see the plan's section 1.1 for what that does
#: and does not borrow.
DEFAULT_CELL_DEGREES = 2.0

_OCC_KEYS = frozenset({
    "id", "taxon", "taxon_id", "lat", "lng", "early", "late", "label",
    # Written by the fetch tool for review, carried through unread.
    "basis", "precision", "continent", "cc2", "interval",
})
_REQUIRED_OCC_KEYS = ("id", "taxon", "lat", "lng", "early", "late")
_DATASET_KEYS = frozenset({
    "$comment", "schema", "label", "rank", "unit", "cell_degrees", "source",
    "filtering", "summary", "review", "occurrences",
})
_REQUIRED_DATASET_KEYS = ("schema", "label", "unit", "occurrences")

#: Which occurrence field becomes `Occurrence.label`, the region tag the
#: arrival tables group by.  The format calls it ``label``; the fetch tool
#: writes ``continent``, which is the same thing for its datasets, so both are
#: accepted and ``label`` wins.
_LABEL_KEYS = ("label", "continent")


# --------------------------------------------------------------------- input

def _real(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{what} must be a number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{what} must be finite, got {value!r}")
    return value


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} must be a non-empty string, got {value!r}")
    return value


def _optional_text(value: Any, what: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ValueError(
            f"{what} must be a non-empty string or null, got {value!r}")
    return value


def _degrees(value: Any, what: str = "cell_degrees") -> float:
    size = _real(value, what)
    if size <= 0.0:
        raise ValueError(f"{what} must be positive, got {size!r}")
    if size > 180.0:
        raise ValueError(
            f"{what} must be at most 180 -- a cell wider than that is not a "
            f"grid -- got {size!r}")
    return size


@dataclass(frozen=True, kw_only=True)
class Occurrence:
    """
    One fossil occurrence: a point, and the bracket its age is known to.

    Neither bound is a date.  `early` is the oldest the occurrence could be
    and `late` the youngest, and for PaleobioDB data those are the edges of
    the stratigraphic bin it was collected from.  A point observation sets
    them equal, which real data almost never does -- no PBDB proboscidean
    occurrence has a zero-width bracket.

    Attributes:
        id: Stable identifier, unique within a dataset.
        taxon: The name this occurrence is grouped by.  The *accepted* name
            after the source's own reconciliation, not the one printed on the
            specimen, so that synonyms do not become separate arrivals.
        lat: Latitude in degrees, -90 to 90.
        lng: Longitude in degrees, -180 to 180.
        early: Oldest the occurrence could be, secular years.
        late: Youngest it could be.
        taxon_id: The source's id for `taxon`, if it has one.  Labels are not
            unique between databases and sometimes not within one.
        label: A region tag carried through to the arrival tables, such as a
            continent.  Not read by this module beyond grouping.
    """

    id: str
    taxon: str
    lat: float
    lng: float
    early: float
    late: float
    taxon_id: Optional[str] = None
    label: Optional[str] = None

    def __post_init__(self):
        where = f"occurrence {self.id!r}" if isinstance(self.id, str) \
            else "an occurrence"
        object.__setattr__(self, "id", _text(self.id, f"{where}: id"))
        object.__setattr__(self, "taxon",
                           _text(self.taxon, f"{where}: taxon"))
        lat = _real(self.lat, f"{where}: lat")
        lng = _real(self.lng, f"{where}: lng")
        if not -90.0 <= lat <= 90.0:
            raise ValueError(
                f"{where}: lat must be between -90 and 90 degrees, got {lat!r}")
        if not -180.0 <= lng <= 180.0:
            raise ValueError(
                f"{where}: lng must be between -180 and 180 degrees, got "
                f"{lng!r}")
        object.__setattr__(self, "lat", lat)
        object.__setattr__(self, "lng", lng)
        early = _real(self.early, f"{where}: early")
        late = _real(self.late, f"{where}: late")
        if late < 0.0:
            raise ValueError(
                f"{where}: late must be >= 0 -- it is an AGE, in secular "
                f"years before present -- got {late!r}")
        if early < late:
            raise ValueError(
                f"{where}: early ({early:g}) is younger than late ({late:g}). "
                f"The early bound is the older one.")
        object.__setattr__(self, "early", early)
        object.__setattr__(self, "late", late)
        object.__setattr__(self, "taxon_id",
                           _optional_text(self.taxon_id, f"{where}: taxon_id"))
        object.__setattr__(self, "label",
                           _optional_text(self.label, f"{where}: label"))

    def cell(self, degrees: float = DEFAULT_CELL_DEGREES) -> "Cell":
        """The cell this occurrence falls in."""
        return cell_for(self.lat, self.lng, degrees)


@dataclass(frozen=True, order=True)
class Cell:
    """
    One equal-angle grid cell, named by the corner it owns.

    Ordered south to north then west to east, so a list of cells has a
    reproducible order without a key function.

    Attributes:
        lat: Southern edge in degrees, a multiple of `degrees`.
        lng: Western edge in degrees, a multiple of `degrees`.
        degrees: Side length in degrees.
    """

    lat: float
    lng: float
    degrees: float

    @property
    def north(self) -> float:
        """Northern edge, which the cell does not own."""
        return self.lat + self.degrees

    @property
    def east(self) -> float:
        """Eastern edge, which the cell does not own."""
        return self.lng + self.degrees

    @property
    def center(self) -> Tuple[float, float]:
        """(lat, lng) of the middle, for drawing a marker."""
        half = self.degrees / 2.0
        return (self.lat + half, self.lng + half)

    @property
    def key(self) -> str:
        """A short stable name, as a (taxon, cell) interval id uses it."""
        return f"{self.lat:g}_{self.lng:g}"

    def width_km(self, radius_km: float = 6371.0088) -> float:
        """
        East-west extent at the cell's middle latitude, in kilometres.

        A reminder that equal-angle cells are not equal-area: at 2 degrees
        the cell on the equator is about 222 km wide and the one at 74-76
        degrees about 58 km, so cell counts are not comparable across
        latitude.  The plan's section 5.3 requires the page to say so.
        """
        lat, _ = self.center
        return (math.radians(self.degrees) * radius_km
                * math.cos(math.radians(lat)))


def cell_for(lat: float, lng: float,
             degrees: float = DEFAULT_CELL_DEGREES) -> Cell:
    """
    Place a coordinate in a cell of the grid anchored at (0, 0).

    A cell owns its southern and western edges and not its northern or
    eastern ones, so the grid partitions the globe exactly.  Latitude 90 is
    clamped into the northernmost row, there being nothing above it; longitude
    needs no such rule, because -180 and 180 are the same meridian and 180 is
    folded onto -180.

    Args:
        lat: Latitude in degrees, -90 to 90.
        lng: Longitude in degrees, -180 to 180.
        degrees: Cell size.

    Returns:
        The cell containing the point.

    Raises:
        ValueError: If the coordinate is off the globe or `degrees` is not a
            positive number of at most 180.
    """
    size = _degrees(degrees)
    lat = _real(lat, "lat")
    lng = _real(lng, "lng")
    if not -90.0 <= lat <= 90.0:
        raise ValueError(f"lat must be between -90 and 90 degrees, got {lat!r}")
    if not -180.0 <= lng <= 180.0:
        raise ValueError(
            f"lng must be between -180 and 180 degrees, got {lng!r}")
    if lng == 180.0:
        lng = -180.0
    row = math.floor(lat / size)
    # The pole has no cell above it; clamp it into the top row instead of
    # inventing a row that is half outside the globe.
    top = math.ceil(90.0 / size) - 1
    row = min(row, top)
    col = math.floor(lng / size)
    return Cell(lat=row * size, lng=col * size, degrees=size)


@dataclass(frozen=True)
class OccurrenceDataset:
    """
    A set of occurrences and what is known about them as a whole.

    Occurrence ages are always in years; `unit` records what the source file
    was in.

    Attributes:
        label: Display name of the dataset, e.g. the clade.
        occurrences: The points, in secular years.
        rank: Taxonomic rank of `Occurrence.taxon` ("species", "genus"), if
            the rows have one.  Arrivals of genera are not arrivals of
            species, and a chart comparing datasets of different rank should
            say so.
        cell_degrees: The cell size the dataset was built for.  Declared
            intent, not a constraint: `intervals_for_cells` takes whatever it
            is given, and no cell-derived count is stored in the file, so
            re-gridding never needs a re-fetch.
        unit: The unit the source file was in, one of `card.ranges.UNITS`.
        source: Provenance, carried through unread.
    """

    label: str
    occurrences: Tuple[Occurrence, ...]
    rank: Optional[str] = None
    cell_degrees: float = DEFAULT_CELL_DEGREES
    unit: str = "yr"
    source: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        object.__setattr__(self, "label", _text(self.label, "label"))
        occurrences = tuple(self.occurrences)
        if not occurrences:
            raise ValueError(
                f"dataset {self.label!r} has no occurrences.")
        for i, occurrence in enumerate(occurrences):
            if not isinstance(occurrence, Occurrence):
                raise ValueError(
                    f"occurrences[{i}] must be an Occurrence, got "
                    f"{type(occurrence).__name__}")
        seen: Dict[str, str] = {}
        for occurrence in occurrences:
            if occurrence.id in seen:
                raise ValueError(
                    f"id {occurrence.id!r} is used twice "
                    f"({seen[occurrence.id]!r} and {occurrence.taxon!r}); "
                    f"ids must be unique.")
            seen[occurrence.id] = occurrence.taxon
        object.__setattr__(self, "occurrences", occurrences)
        object.__setattr__(self, "rank", _optional_text(self.rank, "rank"))
        object.__setattr__(self, "cell_degrees", _degrees(self.cell_degrees))
        if not isinstance(self.unit, str) or self.unit not in UNITS:
            raise ValueError(
                f"unit must be one of {', '.join(map(repr, UNITS))}; "
                f"got {self.unit!r}")
        if self.source is not None and not isinstance(self.source, dict):
            raise ValueError(
                f"source must be an object or null, got "
                f"{type(self.source).__name__}")

    @property
    def taxa(self) -> Tuple[str, ...]:
        """Every taxon present, sorted."""
        return tuple(sorted({o.taxon for o in self.occurrences}))

    @property
    def labels(self) -> Tuple[str, ...]:
        """Every region tag present, sorted; the empty tuple if none."""
        return tuple(sorted({o.label for o in self.occurrences
                             if o.label is not None}))

    def cells(self, degrees: Optional[float] = None) -> Tuple[Cell, ...]:
        """Every occupied cell, sorted."""
        size = self.cell_degrees if degrees is None else degrees
        return tuple(sorted({o.cell(size) for o in self.occurrences}))


def parse_occurrences(doc: Mapping[str, Any]) -> OccurrenceDataset:
    """
    Validate a dataset in the interchange format and convert it to years.

    The format is what ``analysis/tools/fetch_pbdb_occurrences.py`` writes.
    Unknown keys are rejected rather than ignored, at both levels, because a
    misspelt ``late`` silently dropped is a wrong map.  ``filtering``,
    ``summary`` and ``review`` are the fetch tool's generated reports; they
    are allowed and not read.

    Args:
        doc: The parsed JSON object.

    Returns:
        The dataset, with every age in secular years.

    Raises:
        ValueError: On any structural or value problem, naming the row.
    """
    if not isinstance(doc, Mapping):
        raise ValueError(
            f"a dataset must be a JSON object, got {type(doc).__name__}")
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
    unit = doc["unit"]
    if not isinstance(unit, str) or unit not in UNITS:
        raise ValueError(
            f"unit must be one of {', '.join(map(repr, UNITS))}; "
            f"got {unit!r}")
    scale = UNITS[unit]

    rows = doc["occurrences"]
    if not isinstance(rows, list):
        raise ValueError(
            f"occurrences must be a list, got {type(rows).__name__}")
    occurrences: List[Occurrence] = []
    for i, row in enumerate(rows):
        where = f"occurrences[{i}]"
        if not isinstance(row, Mapping):
            raise ValueError(
                f"{where} must be an object, got {type(row).__name__}")
        extra = sorted(set(row) - _OCC_KEYS)
        if extra:
            raise ValueError(
                f"{where}: unknown key(s) {', '.join(extra)}.  Allowed: "
                f"{', '.join(sorted(_OCC_KEYS))}.")
        absent = [key for key in _REQUIRED_OCC_KEYS if key not in row]
        if absent:
            raise ValueError(f"{where} is missing {', '.join(absent)}.")
        label = None
        for key in _LABEL_KEYS:
            if row.get(key) is not None:
                label = row[key]
                break
        occurrences.append(Occurrence(
            id=row["id"],
            taxon=row["taxon"],
            taxon_id=row.get("taxon_id"),
            lat=_real(row["lat"], f"{where}: lat"),
            lng=_real(row["lng"], f"{where}: lng"),
            early=_real(row["early"], f"{where}: early") * scale,
            late=_real(row["late"], f"{where}: late") * scale,
            label=label,
        ))

    return OccurrenceDataset(
        label=doc["label"],
        occurrences=tuple(occurrences),
        rank=doc.get("rank"),
        cell_degrees=doc.get("cell_degrees", DEFAULT_CELL_DEGREES),
        unit=unit,
        source=dict(doc["source"]) if isinstance(doc.get("source"), Mapping)
        else None,
    )


def load_occurrences(path: "str | os.PathLike[str]") -> OccurrenceDataset:
    """
    Read a ``card.occurrences/1`` JSON file.

    Args:
        path: The file.

    Returns:
        The validated dataset, in years.
    """
    with open(os.fspath(path), encoding="utf-8") as handle:
        return parse_occurrences(json.load(handle))


# --------------------------------------------------------------- aggregation

def _interval_for(taxon: str, cell: Cell, group: Iterable[Occurrence],
                  taxon_id: Optional[str]) -> Interval:
    """One (taxon, cell) group as an `Interval`.  See the module docstring."""
    rows = list(group)
    earlies = [o.early for o in rows]
    lates = [o.late for o in rows]
    labels = sorted({o.label for o in rows if o.label is not None})
    key = taxon_id or taxon
    return Interval(
        id=f"{key}@{cell.key}",
        label=f"{taxon} @ {cell.lat:g},{cell.lng:g}",
        group=taxon,
        # The first appearance lies in the oldest bracket, so it is no older
        # than the largest early bound and no younger than the largest late
        # bound.  The last appearance is the same statement at the other end.
        fad_early=max(earlies),
        fad_late=max(lates),
        lad_early=min(earlies),
        lad_late=min(lates),
        occurrences=len(rows),
        # A cell's arrival is an event, not a living population: whether the
        # taxon survives somewhere says nothing about when it reached here,
        # and clamping the LAD to the present would run every extant species'
        # bar to 0 in every cell it was ever found in.
        extant=False,
    )


def intervals_for_cells(
    dataset: OccurrenceDataset,
    degrees: Optional[float] = None,
    min_occurrences: int = 1,
    label: Optional[str] = None,
) -> Tuple[Interval, ...]:
    """
    Group a dataset's occurrences by (taxon, cell) and bracket each group.

    This is the whole bridge to `card.ranges`: the result goes straight to
    `map_intervals`, so the mapping, the boundary rules at the Flood,
    `in_range`, `window_for` and `rate_bins` all apply with nothing added.
    Each interval's `group` is the taxon, so a chart can collapse a taxon's
    cells into one row.

    Args:
        dataset: The occurrences.
        degrees: Cell size; the dataset's `cell_degrees` if omitted.
        min_occurrences: Drop (taxon, cell) pairs with fewer occurrences than
            this.  1 keeps everything, which is the default because a
            single-occurrence cell is weak evidence rather than no evidence
            and `card.ranges` carries the count through for a chart to show.
        label: Keep only occurrences carrying this region tag.

    Returns:
        One interval per kept (taxon, cell) pair, sorted by id.

    Raises:
        ValueError: If `degrees` is not a positive number of at most 180,
            `min_occurrences` is not a positive integer, or no pair survives
            the filters.
    """
    size = dataset.cell_degrees if degrees is None else _degrees(degrees)
    if (isinstance(min_occurrences, bool)
            or not isinstance(min_occurrences, int) or min_occurrences < 1):
        raise ValueError(
            f"min_occurrences must be a positive integer, got "
            f"{min_occurrences!r}")
    if label is not None:
        label = _text(label, "label")
        if label not in dataset.labels:
            raise ValueError(
                f"no occurrence carries the label {label!r}; this dataset has "
                f"{', '.join(map(repr, dataset.labels)) or 'none'}.")

    groups: Dict[Tuple[str, Cell], List[Occurrence]] = defaultdict(list)
    for occurrence in dataset.occurrences:
        if label is not None and occurrence.label != label:
            continue
        groups[(occurrence.taxon, occurrence.cell(size))].append(occurrence)

    intervals: List[Interval] = []
    for (taxon, cell), rows in groups.items():
        if len(rows) < min_occurrences:
            continue
        # Ids differ between sources for the same name only if the source is
        # inconsistent; take the first and let a conflict surface as a
        # duplicate interval id rather than silently picking one.
        taxon_id = next((o.taxon_id for o in rows if o.taxon_id), None)
        intervals.append(_interval_for(taxon, cell, rows, taxon_id))

    if not intervals:
        raise ValueError(
            f"dataset {dataset.label!r} has no (taxon, cell) pair with at "
            f"least {min_occurrences} occurrence(s)"
            + (f" labelled {label!r}" if label else "") + ".")
    intervals.sort(key=lambda interval: interval.id)
    seen: Dict[str, str] = {}
    for interval in intervals:
        if interval.id in seen:
            raise ValueError(
                f"two (taxon, cell) pairs share the id {interval.id!r} "
                f"({seen[interval.id]!r} and {interval.label!r}); a taxon "
                f"name with two ids in one dataset causes this.")
        seen[interval.id] = interval.label
    return tuple(intervals)
