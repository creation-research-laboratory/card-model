"""
card.grid: point occurrences in, one bracketed `Interval` per (taxon, cell) out.

The division of labour follows `test_ranges.py`: hand-placed occurrences here,
where every coordinate and bracket is visible in the test, and the real
dataset in `test_characterization.py`, where the plan's counts are pinned.

Two rules carry most of the weight and most of the tests. A cell owns its
southern and western edges and not its northern or eastern ones, so the grid
is an exact partition — real data sits on round coordinates, and PBDB holds
proboscidean points at exactly 161.0 and 0.0 degrees. And a (taxon, cell)
group's first appearance is bracketed by the oldest occurrence's two bounds,
which is how PaleobioDB derives a taxon's own range, so a cell holding a
taxon's whole record reproduces it.
"""

import json
import math

import pytest

from card.chronology import Chronology
from card.calibrate import solve_flood_rate
from card.grid import (DEFAULT_CELL_DEGREES, SCHEMA, Cell, Occurrence,
                       OccurrenceDataset, cell_for, intervals_for_cells,
                       load_occurrences, parse_occurrences)
from card.ranges import Interval, map_intervals, rate_bins, window_for


def occ(oid, taxon="Aa one", lat=0.5, lng=20.5, early=20.0, late=15.0,
        **fields):
    return Occurrence(id=oid, taxon=taxon, lat=lat, lng=lng,
                      early=early, late=late, **fields)


def dataset(*occurrences, **fields):
    fields.setdefault("label", "Testclade")
    fields.setdefault("cell_degrees", 2.0)
    return OccurrenceDataset(occurrences=tuple(occurrences), **fields)


# --------------------------------------------------------- cell arithmetic

@pytest.mark.parametrize("lat, lng, expected", [
    (0.5, 20.5, (0.0, 20.0)),
    (25.016666, 102.066666, (24.0, 102.0)),
    (-0.5, -0.5, (-2.0, -2.0)),
    (-34.583302, 18.0, (-36.0, 18.0)),
    (57.1775, -170.344727, (56.0, -172.0)),
])
def test_cell_for_floors_to_the_grid(lat, lng, expected):
    cell = cell_for(lat, lng)
    assert (cell.lat, cell.lng) == expected
    assert cell.degrees == DEFAULT_CELL_DEGREES


@pytest.mark.parametrize("lat, lng, expected", [
    # A cell owns its southern and western edges...
    (0.0, 0.0, (0.0, 0.0)),
    (2.0, 2.0, (2.0, 2.0)),
    (-2.0, -2.0, (-2.0, -2.0)),
    # ...and not its northern or eastern ones, so a point on a shared edge
    # belongs to exactly one cell rather than to whichever the divide picks.
    (1.999999, 1.999999, (0.0, 0.0)),
    (161.0 - 161.0, 161.0, (0.0, 160.0)),
])
def test_a_point_on_an_edge_belongs_to_the_cell_above_and_right(
        lat, lng, expected):
    cell = cell_for(lat, lng)
    assert (cell.lat, cell.lng) == expected


def test_the_grid_partitions_every_edge_it_is_handed():
    """No point lands in two cells and none lands in none."""
    for i in range(-90, 91, 2):
        for j in range(-180, 181, 2):
            cell = cell_for(float(i), float(j))
            assert cell.lat <= i < cell.north or i == 90.0
            assert cell.lng <= j < cell.east or j == 180.0


def test_latitude_90_is_clamped_into_the_northernmost_row():
    """There is no cell north of the pole; inventing one would make a cell
    half outside the globe holding a single point."""
    assert cell_for(90.0, 0.0) == Cell(lat=88.0, lng=0.0, degrees=2.0)
    assert cell_for(89.999, 0.0).lat == 88.0


def test_longitude_180_folds_onto_minus_180():
    """They are the same meridian, so they must be the same cell."""
    assert cell_for(0.0, 180.0) == cell_for(0.0, -180.0)
    assert cell_for(0.0, 180.0).lng == -180.0


def test_latitude_minus_90_needs_no_clamp():
    assert cell_for(-90.0, 0.0) == Cell(lat=-90.0, lng=0.0, degrees=2.0)


@pytest.mark.parametrize("degrees", [0.5, 1.0, 2.0, 5.0, 10.0, 180.0])
def test_other_cell_sizes_still_partition(degrees):
    for lat in (-90.0, -45.3, -0.0, 0.0, 17.6, 89.9, 90.0):
        for lng in (-180.0, -91.4, 0.0, 45.0, 179.99, 180.0):
            cell = cell_for(lat, lng, degrees)
            folded = -180.0 if lng == 180.0 else lng
            assert cell.degrees == degrees
            assert cell.lat <= lat <= cell.north
            assert cell.lng <= folded < cell.east


@pytest.mark.parametrize("lat, lng, message", [
    (91.0, 0.0, "lat must be between"),
    (-90.1, 0.0, "lat must be between"),
    (0.0, 181.0, "lng must be between"),
    (0.0, -180.5, "lng must be between"),
    (float("nan"), 0.0, "must be finite"),
    (0.0, float("inf"), "must be finite"),
    ("north", 0.0, "must be a number"),
])
def test_a_coordinate_off_the_globe_raises(lat, lng, message):
    with pytest.raises(ValueError, match=message):
        cell_for(lat, lng)


@pytest.mark.parametrize("degrees, message", [
    (0.0, "must be positive"),
    (-2.0, "must be positive"),
    (181.0, "at most 180"),
    (True, "must be a number"),
])
def test_an_impossible_cell_size_raises(degrees, message):
    with pytest.raises(ValueError, match=message):
        cell_for(0.0, 0.0, degrees)


def test_cell_geometry():
    cell = Cell(lat=24.0, lng=102.0, degrees=2.0)
    assert (cell.north, cell.east) == (26.0, 104.0)
    assert cell.center == (25.0, 103.0)
    assert cell.key == "24_102"
    assert Cell(lat=-36.0, lng=-4.0, degrees=2.0).key == "-36_-4"


def test_cells_sort_south_to_north_then_west_to_east():
    cells = sorted([Cell(2.0, 4.0, 2.0), Cell(0.0, 6.0, 2.0),
                    Cell(2.0, 0.0, 2.0)])
    assert [(c.lat, c.lng) for c in cells] == [(0.0, 6.0), (2.0, 0.0), (2.0, 4.0)]


def test_equal_angle_cells_are_not_equal_area():
    """The plan's section 5.3 makes the page say so; the number comes from here."""
    equator = Cell(lat=0.0, lng=0.0, degrees=2.0).width_km()
    north = Cell(lat=74.0, lng=0.0, degrees=2.0).width_km()
    assert round(equator) == 222
    assert round(north) == 58
    assert north < equator / 3


# --------------------------------------------------------- the Occurrence

def test_an_occurrence_knows_its_cell():
    assert occ("o1", lat=25.0, lng=103.0).cell() == Cell(24.0, 102.0, 2.0)
    assert occ("o1", lat=25.0, lng=103.0).cell(10.0) == Cell(20.0, 100.0, 10.0)


@pytest.mark.parametrize("fields, message", [
    ({"id": ""}, "id must be a non-empty string"),
    ({"taxon": ""}, "taxon must be a non-empty string"),
    ({"early": 10.0, "late": 20.0}, "is younger than late"),
    ({"early": -1.0, "late": -2.0}, "late must be >= 0"),
    ({"lat": 100.0}, "lat must be between"),
    ({"lng": -200.0}, "lng must be between"),
    ({"taxon_id": ""}, "taxon_id must be a non-empty string or null"),
    ({"label": ""}, "label must be a non-empty string or null"),
])
def test_occurrence_validates_on_construction(fields, message):
    kwargs = {"id": "o1", "taxon": "Aa one", "lat": 0.0, "lng": 0.0,
              "early": 20.0, "late": 15.0}
    kwargs.update(fields)
    with pytest.raises(ValueError, match=message):
        Occurrence(**kwargs)


def test_a_zero_width_bracket_is_allowed_though_pbdb_never_has_one():
    """Only a fixture can cover this: no PBDB proboscidean occurrence has a
    zero-width bracket, so the real data never exercises it."""
    one = occ("o1", early=10.0, late=10.0)
    assert one.early == one.late == 10.0
    intervals = intervals_for_cells(dataset(one))
    interval = intervals[0]
    assert (interval.fad_early, interval.fad_late) == (10.0, 10.0)
    assert interval.range_for("midpoint") == (10.0, 10.0)


# ------------------------------------------------------------ aggregation

def test_one_interval_per_taxon_and_cell():
    intervals = intervals_for_cells(dataset(
        occ("o1", taxon="Aa one", lat=0.5, lng=20.5),
        occ("o2", taxon="Aa one", lat=1.5, lng=21.5),   # same cell
        occ("o3", taxon="Aa one", lat=3.5, lng=20.5),   # next cell north
        occ("o4", taxon="Bb two", lat=0.5, lng=20.5),   # same cell, other taxon
    ))
    assert len(intervals) == 3
    assert {i.group for i in intervals} == {"Aa one", "Bb two"}
    assert sorted(i.occurrences for i in intervals) == [1, 1, 2]


def test_the_group_brackets_follow_pbdbs_own_definition():
    """fad = (max early, max late); lad = (min early, min late)."""
    intervals = intervals_for_cells(dataset(
        occ("o1", early=20.0, late=15.0),
        occ("o2", early=10.0, late=5.0),
        occ("o3", early=13.0, late=11.0),
    ))
    interval = intervals[0]
    assert (interval.fad_early, interval.fad_late) == (20.0, 15.0)
    assert (interval.lad_early, interval.lad_late) == (10.0, 5.0)


def test_a_cell_holding_a_whole_record_reproduces_the_taxons_range():
    """Which is the point of using PBDB's definition: the aggregation is the
    same statement at a smaller scale, so it can be checked against the
    taxon-level data the sibling tool writes."""
    rows = [occ(f"o{i}", early=e, late=l) for i, (e, l) in
            enumerate([(13.82, 11.63), (7.25, 5.33), (3.6, 2.58)])]
    interval = intervals_for_cells(dataset(*rows))[0]
    taxon_level = Interval(
        label="Aa one", fad_early=13.82, fad_late=11.63,
        lad_early=3.6, lad_late=2.58)
    assert (interval.fad_early, interval.fad_late) == (
        taxon_level.fad_early, taxon_level.fad_late)
    assert (interval.lad_early, interval.lad_late) == (
        taxon_level.lad_early, taxon_level.lad_late)


def test_the_aggregation_always_satisfies_the_interval_contract():
    """The brackets nest by construction, so `Interval` accepts every group
    without the caller having to sort or clamp anything."""
    intervals = intervals_for_cells(dataset(
        occ("o1", early=20.0, late=1.0),      # a very wide bracket
        occ("o2", early=19.0, late=18.0),     # nested inside it
    ))
    interval = intervals[0]
    assert interval.fad_early >= interval.fad_late
    assert interval.lad_early >= interval.lad_late
    assert interval.fad_early >= interval.lad_early
    assert interval.fad_late >= interval.lad_late


def test_an_arrival_is_never_treated_as_extant():
    """A cell's arrival is an event. Clamping an extant taxon's LAD to the
    present would run its bar to 0 in every cell it was ever found in."""
    intervals = intervals_for_cells(dataset(
        occ("o1", taxon="Loxodonta africana", early=0.129, late=0.0)))
    assert intervals[0].extant is False
    assert intervals[0].range_for("midpoint")[1] == 0.0645


def test_the_interval_id_is_the_taxon_id_and_the_cell():
    intervals = intervals_for_cells(dataset(
        occ("o1", taxon_id="txn:9", lat=25.0, lng=103.0)))
    assert intervals[0].id == "txn:9@24_102"


def test_the_taxon_name_stands_in_for_a_missing_id():
    intervals = intervals_for_cells(dataset(occ("o1", lat=25.0, lng=103.0)))
    assert intervals[0].id == "Aa one@24_102"


def test_intervals_are_sorted_by_id():
    intervals = intervals_for_cells(dataset(
        occ("o1", taxon="Bb two"), occ("o2", taxon="Aa one")))
    assert [i.id for i in intervals] == sorted(i.id for i in intervals)


def test_two_taxa_sharing_an_id_in_one_cell_is_an_error():
    with pytest.raises(ValueError, match="share the id"):
        intervals_for_cells(dataset(
            occ("o1", taxon="Aa one", taxon_id="txn:9"),
            occ("o2", taxon="Bb two", taxon_id="txn:9")))


def test_the_cell_size_can_be_overridden_without_a_refetch():
    data = dataset(occ("o1", lat=0.5, lng=20.5), occ("o2", lat=3.5, lng=20.5))
    assert len(intervals_for_cells(data)) == 2
    assert len(intervals_for_cells(data, degrees=10.0)) == 1
    assert len(intervals_for_cells(data, degrees=0.5)) == 2


def test_min_occurrences_drops_thin_cells():
    data = dataset(
        occ("o1", lat=0.5, lng=20.5), occ("o2", lat=1.5, lng=21.5),
        occ("o3", lat=3.5, lng=20.5))
    assert len(intervals_for_cells(data)) == 2
    assert len(intervals_for_cells(data, min_occurrences=2)) == 1


def test_min_occurrences_defaults_to_keeping_everything():
    """A single-occurrence cell is weak evidence, not no evidence, and the
    count travels with the interval for a chart to show."""
    data = dataset(occ("o1"))
    assert intervals_for_cells(data)[0].occurrences == 1


def test_a_label_filter_selects_one_region():
    data = dataset(
        occ("o1", lat=0.5, lng=20.5, label="AFR"),
        occ("o2", lat=40.5, lng=-100.5, label="NOA"))
    assert len(intervals_for_cells(data)) == 2
    assert len(intervals_for_cells(data, label="AFR")) == 1
    assert intervals_for_cells(data, label="NOA")[0].label.endswith("40,-102")


@pytest.mark.parametrize("kwargs, message", [
    ({"min_occurrences": 0}, "must be a positive integer"),
    ({"min_occurrences": 2.5}, "must be a positive integer"),
    ({"label": "EUR"}, "no occurrence carries the label"),
    ({"degrees": -1.0}, "must be positive"),
])
def test_aggregation_rejects_impossible_arguments(kwargs, message):
    with pytest.raises(ValueError, match=message):
        intervals_for_cells(dataset(occ("o1", label="AFR")), **kwargs)


def test_filtering_everything_out_raises_rather_than_returning_nothing():
    """`IntervalDataset` and every chart downstream need at least one row, so
    an empty result is reported where it happened."""
    with pytest.raises(ValueError, match="no \\(taxon, cell\\) pair"):
        intervals_for_cells(dataset(occ("o1")), min_occurrences=5)


# --------------------------------------------------------------- the format

def doc(**fields):
    base = {
        "schema": SCHEMA, "label": "Testclade", "unit": "Ma",
        "cell_degrees": 2,
        "occurrences": [
            {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
             "early": 20.0, "late": 15.0},
        ],
    }
    base.update(fields)
    return base


def test_parse_converts_the_unit_once_at_the_loader():
    data = parse_occurrences(doc())
    assert data.unit == "Ma"
    assert data.occurrences[0].early == 20e6
    assert data.occurrences[0].late == 15e6


@pytest.mark.parametrize("unit, scale", [("Ma", 1e6), ("ka", 1e3), ("yr", 1.0)])
def test_every_declared_unit_is_accepted(unit, scale):
    data = parse_occurrences(doc(unit=unit))
    assert data.occurrences[0].early == 20.0 * scale


def test_the_generated_report_blocks_are_allowed_and_not_read():
    data = parse_occurrences(doc(
        **{"$comment": ["anything"], "filtering": {"kept": 1},
           "summary": {"taxa": 1}, "review": {"unknown_basis": 0}}))
    assert len(data.occurrences) == 1


def test_source_specific_row_keys_are_carried_through_unread():
    data = parse_occurrences(doc(occurrences=[
        {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
         "early": 20.0, "late": 15.0, "basis": "M", "precision": "S",
         "cc2": "ZA", "interval": "Tortonian"}]))
    assert len(data.occurrences) == 1


def test_continent_is_accepted_as_the_region_tag():
    """The generic format calls it `label`; the PBDB tool writes `continent`,
    which is the same thing for its datasets."""
    data = parse_occurrences(doc(occurrences=[
        {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
         "early": 20.0, "late": 15.0, "continent": "AFR"}]))
    assert data.occurrences[0].label == "AFR"
    assert data.labels == ("AFR",)


def test_label_wins_over_continent():
    data = parse_occurrences(doc(occurrences=[
        {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
         "early": 20.0, "late": 15.0, "continent": "AFR", "label": "Africa"}]))
    assert data.occurrences[0].label == "Africa"


@pytest.mark.parametrize("change, message", [
    ({"schema": "card.ranges/1"}, "schema must be"),
    ({"unit": "Myr"}, "unit must be one of"),
    ({"nonsense": 1}, "unknown dataset key"),
    ({"occurrences": {}}, "occurrences must be a list"),
    ({"occurrences": []}, "has no occurrences"),
    ({"cell_degrees": 0}, "must be positive"),
])
def test_the_dataset_level_is_validated(change, message):
    with pytest.raises(ValueError, match=message):
        parse_occurrences(doc(**change))


def test_a_missing_dataset_key_is_named():
    body = doc()
    del body["unit"]
    with pytest.raises(ValueError, match="is missing unit"):
        parse_occurrences(body)


@pytest.mark.parametrize("row, message", [
    ({"id": "o1", "taxon": "Aa", "lat": 0.5, "lng": 20.5, "early": 20.0},
     r"occurrences\[0\] is missing late"),
    ({"id": "o1", "taxon": "Aa", "lat": 0.5, "lng": 20.5, "early": 20.0,
      "late": 15.0, "lad_late": 3}, r"occurrences\[0\]: unknown key"),
    ({"id": "o1", "taxon": "Aa", "lat": "south", "lng": 20.5, "early": 20.0,
      "late": 15.0}, r"occurrences\[0\]: lat must be a number"),
    ("not an object", r"occurrences\[0\] must be an object"),
])
def test_the_row_level_is_validated_and_the_row_is_named(row, message):
    with pytest.raises(ValueError, match=message):
        parse_occurrences(doc(occurrences=[row]))


def test_a_misspelt_bound_is_rejected_not_ignored():
    """A silently dropped `late` is a wrong map, so unknown keys are errors."""
    with pytest.raises(ValueError, match="unknown key"):
        parse_occurrences(doc(occurrences=[
            {"id": "o1", "taxon": "Aa", "lat": 0.5, "lng": 20.5,
             "early": 20.0, "late": 15.0, "lateest": 1.0}]))


def test_duplicate_ids_are_rejected():
    row = {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
           "early": 20.0, "late": 15.0}
    with pytest.raises(ValueError, match="used twice"):
        parse_occurrences(doc(occurrences=[row, dict(row)]))


def test_a_non_object_document_is_rejected():
    with pytest.raises(ValueError, match="must be a JSON object"):
        parse_occurrences([1, 2, 3])


def test_load_reads_a_file(tmp_path):
    path = tmp_path / "occs.json"
    path.write_text(json.dumps(doc()), encoding="utf-8")
    data = load_occurrences(path)
    assert data.label == "Testclade"
    assert data.cell_degrees == 2.0


def test_dataset_summaries():
    data = dataset(
        occ("o1", taxon="Aa one", lat=0.5, lng=20.5, label="AFR"),
        occ("o2", taxon="Bb two", lat=40.5, lng=-100.5, label="NOA"))
    assert data.taxa == ("Aa one", "Bb two")
    assert data.labels == ("AFR", "NOA")
    assert len(data.cells()) == 2
    assert len(data.cells(degrees=180.0)) == 2


@pytest.mark.parametrize("fields, message", [
    ({"label": ""}, "label must be a non-empty string"),
    ({"unit": "Myr"}, "unit must be one of"),
    ({"rank": ""}, "rank must be a non-empty string or null"),
    ({"source": []}, "source must be an object or null"),
])
def test_the_dataset_object_validates(fields, message):
    with pytest.raises(ValueError, match=message):
        dataset(occ("o1"), **fields)


def test_a_non_occurrence_in_the_list_is_rejected():
    with pytest.raises(ValueError, match="must be an Occurrence"):
        OccurrenceDataset(label="x", occurrences=({"id": "o1"},))


# --------------------------------------------------- straight into ranges

def test_the_result_goes_straight_into_map_intervals():
    """The whole point of the module: no second mapping path, no adapter."""
    chronology = Chronology()
    model = solve_flood_rate(
        pre_flood_secular_age=541e6, post_flood_secular_age=66e6,
        ice_age_secular_age=12000.0, chronology=chronology).model
    data = parse_occurrences(doc(occurrences=[
        {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
         "early": 20.0, "late": 15.0, "continent": "AFR"},
        {"id": "o2", "taxon": "Bb two", "lat": 40.5, "lng": -100.5,
         "early": 2.58, "late": 0.0117, "continent": "NOA"}]))
    intervals = intervals_for_cells(data)
    mapped = map_intervals(model, chronology, intervals)
    assert len(mapped) == 2
    assert all(m.in_range for m in mapped)
    assert all(m.fad_true_age is not None for m in mapped)
    window = window_for(mapped, chronology)
    assert window.layout == "post_flood"
    bins = rate_bins(mapped, chronology)
    assert sum(b.originations for b in bins) == 2


def test_an_occurrence_older_than_the_calibration_is_reported_not_dropped():
    """`card.ranges`' contract, inherited: the map can say the record runs off
    the old end of the calibration."""
    chronology = Chronology()
    model = solve_flood_rate(
        pre_flood_secular_age=541e6, post_flood_secular_age=66e6,
        ice_age_secular_age=12000.0, chronology=chronology).model
    data = parse_occurrences(doc(occurrences=[
        {"id": "o1", "taxon": "Aa one", "lat": 0.5, "lng": 20.5,
         "early": 4.0e9, "late": 3.9e9}]))
    mapped = map_intervals(model, chronology, intervals_for_cells(data))
    assert len(mapped) == 1
    assert mapped[0].in_range is False
    assert mapped[0].fad_true_age is None
