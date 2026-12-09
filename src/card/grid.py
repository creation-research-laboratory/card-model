"""
Point occurrences with coordinates, gridded into equal-angle cells, reduced to
one bracketed first appearance per (taxon, cell).

This is the layer above `card.ranges` and below any map.  The observation that
makes it small: *a (taxon, cell) pair's first appearance is a labelled
secular-age interval with a bracket on each end*, which is exactly
`card.ranges.Interval`.  So this module grids and aggregates, and everything
downstream -- the mapping into young-earth time, the boundary rules at the
Flood, `in_range`, the window and the rate bins -- is `card.ranges`, unchanged.

Four steps, one function each:

* `cell_for` places a coordinate in a cell.
* `intervals_for_cells` groups a dataset's occurrences by (taxon, cell) and
  turns each group into one `Interval`.
* `map_arrivals` sends those through `card.ranges.map_intervals` and zips the
  result back onto cells.
* `cell_frames` reduces the arrivals to the *distinct instants* at which some
  cell is first occupied, which is the only honest time axis for a map of
  them: the occurrences behind a cell share a stratigraphic bin with the
  occurrences behind many other cells, so 334 cells carry 61 instants and two
  of those carry 106 and 102 pairs.  `arrival_bins` and
  `first_arrival_by_label` are the two summaries the artifact reports.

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
from statistics import median
from typing import (Any, Dict, Iterable, List, Mapping, Optional, Sequence,
                    Tuple)

from .chronology import Chronology
from .models import DecayModel
from .ranges import (FLOOD_BINS, POLICIES, UNITS, Interval, MappedInterval,
                     RateBin, map_intervals, rate_bins, years_after_flood)

__all__ = [
    "SCHEMA",
    "DEFAULT_CELL_DEGREES",
    "ARRIVAL_BINS",
    "Occurrence",
    "Cell",
    "OccurrenceDataset",
    "CellArrival",
    "Frame",
    "RegionArrivals",
    "cell_for",
    "parse_occurrences",
    "load_occurrences",
    "intervals_for_cells",
    "map_arrivals",
    "cell_frames",
    "arrival_bins",
    "first_arrival_by_label",
    "CSV_TABLES",
    "ARRIVAL_COLUMNS",
    "REGION_COLUMNS",
    "to_csv",
]

#: The interchange format this module reads, and
#: ``analysis/tools/fetch_pbdb_occurrences.py`` writes.
SCHEMA = "card.occurrences/1"

#: Cell size used when neither the caller nor the dataset names one.  Two
#: degrees follows Kurt Wise's NLSSS definition of a "local" area, which is
#: where the figure comes from; see the plan's section 1.1 for what that does
#: and does not borrow.
DEFAULT_CELL_DEGREES = 2.0

#: Post-Flood bins for `arrival_bins`, as ``(lo, hi)`` years after the
#: Flood's end.  Fifty-year bins to year 2,100, then everything after.
#:
#: `card.ranges.POST_FLOOD_BINS` is far too coarse for this: the proboscidean
#: record occupies years 28 to 2,050 after the Flood at K/Pg, so four of those
#: bins hold every arrival.  These are anchored to the Flood and not to the
#: data, so a curve drawn under one calibration can be laid over another --
#: the whole argument of `fossil_series_plan.md` section 2.5.
ARRIVAL_BINS: Tuple[Tuple[float, Optional[float]], ...] = tuple(
    [(float(lo), float(lo + 50)) for lo in range(0, 2100, 50)]
    + [(2100.0, None)])

_OCC_KEYS = frozenset({
    "id", "taxon", "taxon_id", "lat", "lng", "early", "late", "label",
    # Written by the fetch tool for review, carried through unread.
    # `kind` is body / track / nest.  This module does not read it, but the
    # distinction is physical rather than taxonomic: a trackway or a nest
    # needs the ground to have been exposed above water, and a bone does not.
    "basis", "precision", "kind", "continent", "cc2", "interval",
    # Present when the dataset's coordinates are reconstructed: `lat`/`lng`
    # are then the paleo-position and these the modern one.  This module
    # grids `lat`/`lng` and never reads these, so a paleo dataset cannot be
    # gridded on modern coordinates by accident.
    "modern_lat", "modern_lng",
})
_REQUIRED_OCC_KEYS = ("id", "taxon", "lat", "lng", "early", "late")
_DATASET_KEYS = frozenset({
    "$comment", "schema", "label", "rank", "unit", "cell_degrees", "source",
    "filtering", "summary", "review", "occurrences", "paleomodel",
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
        modern_lat: Present-day latitude, when `lat` is a reconstructed
            paleo-latitude.  Carried for provenance and never gridded -- see
            `cell_for`, which reads `lat`/`lng` only.
        modern_lng: Present-day longitude, under the same rule.
    """

    id: str
    taxon: str
    lat: float
    lng: float
    early: float
    late: float
    taxon_id: Optional[str] = None
    label: Optional[str] = None
    modern_lat: Optional[float] = None
    modern_lng: Optional[float] = None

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
        if (self.modern_lat is None) != (self.modern_lng is None):
            raise ValueError(
                f"{where}: modern_lat and modern_lng must be given together "
                f"or both left out, got {self.modern_lat!r} and "
                f"{self.modern_lng!r}")
        if self.modern_lat is not None:
            m_lat = _real(self.modern_lat, f"{where}: modern_lat")
            m_lng = _real(self.modern_lng, f"{where}: modern_lng")
            if not -90.0 <= m_lat <= 90.0:
                raise ValueError(
                    f"{where}: modern_lat must be between -90 and 90 "
                    f"degrees, got {m_lat!r}")
            if not -180.0 <= m_lng <= 180.0:
                raise ValueError(
                    f"{where}: modern_lng must be between -180 and 180 "
                    f"degrees, got {m_lng!r}")
            object.__setattr__(self, "modern_lat", m_lat)
            object.__setattr__(self, "modern_lng", m_lng)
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
        paleomodel: The rotation model behind the coordinates, when they are
            reconstructed rather than present-day.  Carried through unread,
            but *required* if any occurrence has a `modern_lat`: a reader
            must never be handed reconstructed positions without being told
            which model produced them, since published models disagree by
            more than a grid cell.
    """

    label: str
    occurrences: Tuple[Occurrence, ...]
    rank: Optional[str] = None
    cell_degrees: float = DEFAULT_CELL_DEGREES
    unit: str = "yr"
    source: Optional[Dict[str, Any]] = None
    paleomodel: Optional[Dict[str, Any]] = None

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
        if self.paleomodel is not None and not isinstance(self.paleomodel, dict):
            raise ValueError(
                f"paleomodel must be an object or null, got "
                f"{type(self.paleomodel).__name__}")
        if self.paleomodel is None:
            reconstructed = [o.id for o in occurrences
                             if o.modern_lat is not None]
            if reconstructed:
                raise ValueError(
                    f"dataset {self.label!r} has reconstructed coordinates "
                    f"({len(reconstructed)} occurrence(s), first "
                    f"{reconstructed[0]!r}) but declares no paleomodel; "
                    "published rotation models disagree by more than a grid "
                    "cell, so the model has to be stated.")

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
            modern_lat=row.get("modern_lat"),
            modern_lng=row.get("modern_lng"),
        ))

    return OccurrenceDataset(
        label=doc["label"],
        occurrences=tuple(occurrences),
        rank=doc.get("rank"),
        cell_degrees=doc.get("cell_degrees", DEFAULT_CELL_DEGREES),
        unit=unit,
        source=dict(doc["source"]) if isinstance(doc.get("source"), Mapping)
        else None,
        paleomodel=dict(doc["paleomodel"])
        if isinstance(doc.get("paleomodel"), Mapping) else None,
    )


def load_occurrences(path: "str | os.PathLike[str]") -> OccurrenceDataset:
    """
    Read a ``card.occurrences/1`` JSON file, plain or gzipped.

    A ``.gz`` suffix is read through gzip.  Worldwide occurrence sets run to
    tens of thousands of rows, which is a dozen megabytes of JSON for one
    clade, so the larger datasets are committed compressed.  The uncompressed
    document is identical either way.

    Args:
        path: The file.  ``.gz`` selects gzip by suffix, nothing else.

    Returns:
        The validated dataset, in years.
    """
    name = os.fspath(path)
    if str(name).endswith(".gz"):
        import gzip
        with gzip.open(name, "rt", encoding="utf-8") as handle:
            return parse_occurrences(json.load(handle))
    with open(name, encoding="utf-8") as handle:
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


# ------------------------------------------------------------------ mapping

@dataclass(frozen=True)
class CellArrival:
    """
    One (taxon, cell) pair in young-earth time.

    The mapping itself is `card.ranges.MappedInterval`, carried whole and
    unmodified: `arrival.fad_true_age` is when the taxon first appears in the
    cell, `arrival.fad_bracket_true` the bracket around it, `arrival.in_range`
    whether the calibration reaches that far back at all.

    Attributes:
        cell: Where.
        taxon: What.
        arrival: The mapped interval, from `card.ranges`.
        occurrences: How many occurrences the pair rests on.  One is weak
            evidence rather than none, and 458 of the 675 proboscidean pairs
            rest on one.
        label: The region tag the occurrences carried, or None if they carried
            none or disagreed.
    """

    cell: Cell
    taxon: str
    arrival: MappedInterval
    occurrences: int
    label: Optional[str] = None

    @property
    def true_age(self) -> Optional[float]:
        """When the taxon first appears here, as an AGE, or None if the
        calibration does not reach it."""
        return self.arrival.fad_true_age

    @property
    def in_range(self) -> bool:
        return self.arrival.in_range

    @property
    def bracket(self) -> Optional[Tuple[Optional[float], Optional[float]]]:
        """The arrival's bracket in young-earth years, as mapped."""
        return self.arrival.fad_bracket_true

    @property
    def bracket_width(self) -> Optional[float]:
        """How wide the bracket is, in young-earth years, or None if either
        bound is past the calibration.  The median proboscidean arrival's is
        377 years on a 2,021-year axis, so a marker drawn without it asserts
        a precision the data does not have."""
        pair = self.arrival.fad_bracket_true
        if pair is None or pair[0] is None or pair[1] is None:
            return None
        return abs(pair[0] - pair[1])


def map_arrivals(
    model: DecayModel,
    chronology: Chronology,
    dataset: OccurrenceDataset,
    policy: str = POLICIES[0],
    degrees: Optional[float] = None,
    min_occurrences: int = 1,
    label: Optional[str] = None,
) -> Tuple[CellArrival, ...]:
    """
    Grid a dataset, aggregate it and map every (taxon, cell) pair.

    One call to `card.ranges.map_intervals`, whose result is zipped back onto
    cells: there is no second root-finding path, so the boundary rules at the
    Flood, the mapping cache and the `in_range` contract are the ones
    `card.ranges` is tested for.

    Args:
        model: The calibrated model.
        chronology: The chronology it was calibrated under.
        dataset: The occurrences.
        policy: How a range is read off its brackets; see
            `card.ranges.POLICIES`.
        degrees: Cell size; the dataset's `cell_degrees` if omitted.
        min_occurrences: Drop pairs resting on fewer occurrences than this.
        label: Keep only occurrences carrying this region tag.

    Returns:
        One arrival per (taxon, cell) pair, in the order
        `intervals_for_cells` produced them.

    Raises:
        ValueError: As `intervals_for_cells` and `card.ranges.map_intervals`
            do; invalid input is never a NaN or a plausible number.
    """
    intervals = intervals_for_cells(
        dataset, degrees=degrees, min_occurrences=min_occurrences, label=label)
    size = dataset.cell_degrees if degrees is None else _degrees(degrees)

    # Rebuild the (taxon, cell) key from the occurrences rather than parsing
    # it back out of the interval id: the id exists for card.ranges, and
    # re-deriving data from a display string is how the two drift apart.
    cells: Dict[str, Cell] = {}
    labels: Dict[str, Optional[str]] = {}
    tags: Dict[str, set] = defaultdict(set)
    for occurrence in dataset.occurrences:
        if label is not None and occurrence.label != label:
            continue
        cell = occurrence.cell(size)
        key = f"{occurrence.taxon_id or occurrence.taxon}@{cell.key}"
        cells[key] = cell
        if occurrence.label is not None:
            tags[key].add(occurrence.label)
    for key, seen in tags.items():
        labels[key] = seen.pop() if len(seen) == 1 else None

    mapped = map_intervals(model, chronology, intervals, policy)
    arrivals = []
    for interval, row in zip(intervals, mapped):
        arrivals.append(CellArrival(
            cell=cells[interval.id],
            taxon=interval.group or interval.label,
            arrival=row,
            occurrences=interval.occurrences or 0,
            label=labels.get(interval.id),
        ))
    return tuple(arrivals)


# --------------------------------------------------------------- reductions

@dataclass(frozen=True)
class Frame:
    """
    One instant at which some cell is first occupied, and what it adds.

    A frame is not a time step of equal length; it is a value the data
    actually takes.  The map advances frame by frame because a continuous
    slider would imply resolution the record does not have: the proboscidean
    record's 334 cells are first occupied at only 61 distinct instants, and
    the two largest of those light up 60 and 59 cells at once, because the
    occurrences behind them share a PaleobioDB stratigraphic bin.

    Attributes:
        true_age: The instant, as an AGE.
        secular_age: The secular age it was mapped from.
        entered: The cells first occupied at this instant, sorted.  ``len`` of
            it is what the map draws, and the number to put on the step.
        ties: How many (taxon, cell) pairs share this instant, which is at
            least ``len(entered)`` and usually more, since a cell already
            occupied can receive another taxon at the same instant.  Summed
            over the frames it need not reach the pair count: a pair whose
            instant is no cell's *first* occupation gets no frame.  For the
            proboscidean record that is 11 pairs at 5 of its 66 instants.
        occupied: How many cells are occupied at and before it, cumulative.
        labels: Which region tags the entering cells carry, sorted.
    """

    true_age: float
    secular_age: float
    entered: Tuple[Cell, ...]
    ties: int
    occupied: int
    labels: Tuple[str, ...] = ()


def cell_frames(arrivals: Sequence[CellArrival]) -> Tuple[Frame, ...]:
    """
    The distinct instants at which cells are first occupied, oldest first.

    A cell's arrival is its *earliest* (taxon, cell) arrival: the map shows
    when the clade reaches a place, not when each species does.  Pairs whose
    FAD the calibration cannot reach (`in_range` false) are counted in `ties`
    of no frame and occupy no cell -- they are reported by `map_arrivals`, not
    dropped, and a page should say how many there are.

    Args:
        arrivals: Output of `map_arrivals`.

    Returns:
        One frame per distinct instant.  Empty if no arrival is in range.
    """
    first: Dict[Cell, Tuple[float, float]] = {}
    ties: Dict[float, int] = defaultdict(int)
    for arrival in arrivals:
        age = arrival.true_age
        if age is None:
            continue
        ties[age] += 1
        current = first.get(arrival.cell)
        if current is None or age > current[0]:
            first[arrival.cell] = (age, arrival.arrival.fad_secular_age)

    by_age: Dict[float, List[Cell]] = defaultdict(list)
    secular: Dict[float, float] = {}
    tags: Dict[float, set] = defaultdict(set)
    label_of = {a.cell: a.label for a in arrivals if a.label is not None}
    for cell, (age, secular_age) in first.items():
        by_age[age].append(cell)
        secular[age] = secular_age
        if cell in label_of:
            tags[age].add(label_of[cell])

    frames = []
    occupied = 0
    for age in sorted(by_age, reverse=True):
        entered = tuple(sorted(by_age[age]))
        occupied += len(entered)
        frames.append(Frame(
            true_age=age,
            secular_age=secular[age],
            entered=entered,
            ties=ties[age],
            occupied=occupied,
            labels=tuple(sorted(tags[age])),
        ))
    return tuple(frames)


def arrival_bins(
    arrivals: Sequence[CellArrival],
    chronology: Chronology,
    flood_bins: Sequence[float] = FLOOD_BINS,
    post_flood_bins: Sequence[Tuple[float, Optional[float]]] = ARRIVAL_BINS,
) -> Tuple[RateBin, ...]:
    """
    Arrivals per young-earth year, in bins fixed relative to the Flood.

    `card.ranges.rate_bins` with `ARRIVAL_BINS`, so an "origination" here is a
    (taxon, cell) pair first appearing and an "extinction" is one last
    appearing.  Rates are per day inside the Flood and per year after it, and
    nothing converts one into the other.

    Args:
        arrivals: Output of `map_arrivals`.
        chronology: The one they were mapped under.
        flood_bins: Edges in days after the Flood's onset.
        post_flood_bins: Contiguous ``(lo, hi)`` years after its end.

    Returns:
        The Flood's bins, then the post-Flood ones, in time order.
    """
    return rate_bins([a.arrival for a in arrivals], chronology,
                     flood_bins, post_flood_bins)


@dataclass(frozen=True)
class RegionArrivals:
    """
    When one region's cells are first occupied.

    `earliest` is the leading edge and the figure to report: across the three
    filter pools measured for the proboscidean artifact it is identical for
    Africa and Asia and moves 36 years for North America, while `middle` moves
    by up to a factor of six.  Both are stated together because each is
    smaller than the bracket on a single arrival.

    Attributes:
        label: The region tag.
        cells: How many of its cells are occupied.
        earliest: AGE of the first, or None if none is in range.
        middle: Median AGE of them, or None.
        latest: AGE of the last, or None.
        out_of_range: Pairs whose FAD the calibration cannot reach.
    """

    label: str
    cells: int
    earliest: Optional[float]
    middle: Optional[float]
    latest: Optional[float]
    out_of_range: int = 0


def first_arrival_by_label(
    arrivals: Sequence[CellArrival],
) -> Tuple[RegionArrivals, ...]:
    """
    Per region: how many cells, and when the first and median are occupied.

    This is the artifact's headline result, so it lives in the package and is
    pinned by a test rather than computed in a build script. A cell counts
    once, at its earliest arrival, under the label its occurrences carry.

    Args:
        arrivals: Output of `map_arrivals`.

    Returns:
        One entry per region tag, ordered by `earliest`, oldest first;
        regions with no in-range arrival come last, by label.

    Raises:
        ValueError: If no arrival carries a label, which means the dataset has
            no region tag and the question cannot be asked of it.
    """
    if not any(a.label is not None for a in arrivals):
        raise ValueError(
            "no arrival carries a region label, so there is nothing to group "
            "by; the dataset's occurrences need a `label` (or `continent`).")

    first: Dict[Tuple[str, Cell], float] = {}
    out_of_range: Dict[str, int] = defaultdict(int)
    labels = set()
    for arrival in arrivals:
        if arrival.label is None:
            continue
        labels.add(arrival.label)
        if arrival.true_age is None:
            out_of_range[arrival.label] += 1
            continue
        key = (arrival.label, arrival.cell)
        if key not in first or arrival.true_age > first[key]:
            first[key] = arrival.true_age

    rows = []
    for label in labels:
        ages = sorted((age for (tag, _), age in first.items() if tag == label),
                      reverse=True)
        rows.append(RegionArrivals(
            label=label,
            cells=len(ages),
            earliest=ages[0] if ages else None,
            middle=median(ages) if ages else None,
            latest=ages[-1] if ages else None,
            out_of_range=out_of_range[label],
        ))
    rows.sort(key=lambda row: (row.earliest is None,
                               -(row.earliest or 0.0), row.label))
    return tuple(rows)


# ---------------------------------------------------------------------- CSV

#: The tables `to_csv` can write.  The first is the default.
CSV_TABLES: Tuple[str, ...] = ("arrivals", "bins", "regions")

ARRIVAL_COLUMNS: Tuple[str, ...] = (
    "taxon", "region", "cell_lat", "cell_lng", "cell_degrees",
    "occurrences", "fad_secular_age", "in_range", "arrival_true_age",
    "arrival_bracket_old", "arrival_bracket_young", "bracket_width_years",
    "cell_width_km",
)
REGION_COLUMNS: Tuple[str, ...] = (
    "region", "cells", "earliest_true_age", "median_true_age",
    "latest_true_age", "out_of_range",
)

#: Carried in the file, not only in the write-up, because the number travels
#: further than the method.  proboscidea_migration_plan.md section 7.
_GRID_CAVEATS = (
    "the calibration is fitted to radiometric date pairs and the occurrences "
    "are mapped through it. Nothing here is evidence for the decay model, and "
    "no migration rate is measured.",
    "a cell's arrival is a first appearance, which is a sampling statistic. "
    "Where a cell rests on one occurrence, arrival and disappearance are one "
    "observation.",
    "arrival instants are stratigraphic bin midpoints, so many cells share "
    "one. A smooth animation of these would imply a resolution the record "
    "does not have; step through the distinct instants instead.",
    "the bracket on a single arrival is comparable to the differences between "
    "regions. Read the ordering, not the spacing.",
    "equal-angle cells are not equal-area: at 2 degrees a cell is about "
    "222 km wide on the equator and 58 km at 74-76 degrees, so cell counts "
    "are not comparable across latitude.",
    "coordinates are modern and are not rotated to any paleogeographic "
    "reconstruction. Where arrivals fall inside the Flood year this is at its "
    "weakest, since that is the one interval a catastrophic-plate-tectonics "
    "account puts large motion in.",
)


def to_csv(
    model: DecayModel,
    chronology: Chronology,
    dataset: OccurrenceDataset,
    *,
    policy: str = POLICIES[0],
    table: str = CSV_TABLES[0],
    degrees: Optional[float] = None,
    min_occurrences: int = 1,
    constraints: Sequence[Any] = (),
    description: str = "custom parameters",
    generated: Optional[Any] = None,
    version: Optional[str] = None,
) -> str:
    """
    A gridded dataset mapped through a model, as the CSV a reader can take away.

    The one function behind ``card grid`` and the static page, as
    `card.ranges.to_csv` is behind ``card ranges`` and the web app's download,
    so the two cannot diverge.  It grids and maps the dataset itself, from the
    inputs, rather than accepting mapped rows, so nothing upstream of the
    bytes can differ between callers.

    The header carries the series file's provenance -- chronology, every
    parameter, each constraint's residual -- then the dataset, the grid, the
    census, the region ordering, and the caveats of
    ``proboscidea_migration_plan.md`` section 7.

    Args:
        model: A calibrated model.
        chronology: The chronology it was calibrated against; it places the
            Flood the bins are anchored to.
        dataset: The occurrences, as `load_occurrences` returns them.
        policy: One of `card.ranges.POLICIES`.
        table: ``"arrivals"`` for one row per (taxon, cell) pair, ``"bins"``
            for `arrival_bins`, ``"regions"`` for `first_arrival_by_label`
            (`CSV_TABLES`).
        degrees: Cell size; the dataset's `cell_degrees` if omitted.
        min_occurrences: Drop pairs resting on fewer occurrences than this.
        constraints: `card.series.SeriesConstraint` values, for the header.
        description: What produced the model.
        generated: Timestamp for the header, a `datetime`; defaults to now in
            UTC.  Pass it for a deterministic file.
        version: Package version for the header; defaults to the installed one.

    Returns:
        CSV text with ``\\n`` line endings and a trailing newline.

    Raises:
        ValueError: On an unknown policy or table, or anything
            `map_arrivals` rejects.
    """
    from .ranges import _cell, _choice, _one_line, _real_or_none
    from .series import header_lines

    _choice(policy, POLICIES, "policy")
    _choice(table, CSV_TABLES, "table")
    if not isinstance(dataset, OccurrenceDataset):
        raise ValueError(f"dataset must be an OccurrenceDataset, got "
                         f"{type(dataset).__name__}")

    size = dataset.cell_degrees if degrees is None else _degrees(degrees)
    arrivals = map_arrivals(model, chronology, dataset, policy=policy,
                            degrees=size, min_occurrences=min_occurrences)
    frames = cell_frames(arrivals)
    in_flood = sum(1 for a in arrivals if a.true_age is not None
                   and a.true_age >= chronology.flood_end_age)
    out_of_range = sum(1 for a in arrivals if not a.in_range)
    cells = len({a.cell for a in arrivals})
    widest = max((len(f.entered) for f in frames), default=0)

    titles = {"arrivals": "cell arrivals", "bins": "arrival rate bins",
              "regions": "first arrival by region"}
    lines = [
        f"# CARD gridded occurrences: {titles[table]}",
        *header_lines(model, chronology, constraints=constraints,
                      description=_one_line(description),
                      generated=generated, version=version),
        f"# dataset: {_one_line(dataset.label)}"
        + (f", rank {dataset.rank}" if dataset.rank else "")
        + f", {len(dataset.occurrences)} occurrences, unit {dataset.unit}",
        f"# grid: {_cell(size)} degree cells anchored at the equator and the "
        f"prime meridian; a cell owns its southern and western edges",
        # Without this line a reader of the CSV would take reconstructed
        # coordinates for modern ones, which for a clade spanning hundreds of
        # millions of years is tens of degrees out.
        *([f"# coordinates: RECONSTRUCTED by "
           f"{_one_line(str((dataset.paleomodel.get('service') or {}).get('name', 'an unnamed service')))}"
           f" under model {_one_line(str(dataset.paleomodel.get('model')))}"
           f", at {_one_line(str(dataset.paleomodel.get('reconstruction_age', 'an unstated age')))}"
           f"; a cell is a place on the globe as it then was, not a modern one"]
          if dataset.paleomodel else []),
        f"# range policy: {policy}",
        f"# census: {len(arrivals)} (taxon, cell) pairs in {cells} cells; "
        f"{out_of_range} are older than the calibration reaches and "
        f"{in_flood} fall inside the Flood year",
        f"# steps: the cells are first occupied at {len(frames)} distinct "
        f"instants, the largest of which fills {widest} of them at once",
    ]
    if dataset.source:
        for key in ("name", "license", "taxon_id", "retrieved"):
            if dataset.source.get(key):
                lines.append(f"# source {key}: "
                             f"{_one_line(str(dataset.source[key]))}")
    regions = [r for r in first_arrival_by_label(arrivals)] \
        if any(a.label is not None for a in arrivals) else []
    if regions:
        order = " then ".join(
            f"{r.label} {r.earliest:.1f}" if r.earliest is not None
            else f"{r.label} (none in range)" for r in regions)
        lines.append(f"# region ordering, earliest cell occupied: {order} BP")
    lines.extend(f"# caveat: {c}" for c in _GRID_CAVEATS)
    if dataset.rank != "species":
        what = (f"taxa at rank {dataset.rank}" if dataset.rank
                else "taxa of unstated rank")
        lines.append(_one_line(
            f"# caveat: the rows are {what}, not species."))

    if table == "arrivals":
        lines.append(",".join(ARRIVAL_COLUMNS))
        for a in arrivals:
            bracket = a.bracket or (None, None)
            lines.append(",".join(_cell(v) for v in (
                a.taxon, a.label, float(a.cell.lat), float(a.cell.lng),
                float(a.cell.degrees), a.occurrences,
                float(a.arrival.fad_secular_age), a.in_range,
                _real_or_none(a.true_age),
                _real_or_none(bracket[0]), _real_or_none(bracket[1]),
                _real_or_none(a.bracket_width), float(a.cell.width_km()))))
    elif table == "bins":
        from .ranges import BIN_COLUMNS
        lines.append(
            "# caveat: inside the Flood, lo and hi are days after its onset "
            "and the rates are per day; after it, years after its end and per "
            "year. Never convert one into the other.")
        lines.append(",".join(BIN_COLUMNS))
        bins = arrival_bins(
            arrivals, chronology,
            flood_bins=FLOOD_BINS if chronology.flood_duration > 0 else ())
        for b in bins:
            lines.append(",".join(_cell(v) for v in (
                b.phase, float(b.lo), float(b.hi), b.unit, b.originations,
                b.extinctions, float(b.origination_rate),
                float(b.extinction_rate), b.standing_diversity,
                None if b.median_duration is None
                else float(b.median_duration),
                b.turnover_resolved)))
    else:
        if not regions:
            raise ValueError(
                "the regions table needs a region label on the occurrences; "
                "this dataset has none.")
        lines.append(",".join(REGION_COLUMNS))
        for r in regions:
            lines.append(",".join(_cell(v) for v in (
                r.label, r.cells, _real_or_none(r.earliest),
                _real_or_none(r.middle), _real_or_none(r.latest),
                r.out_of_range)))

    return "\n".join(lines) + "\n"
