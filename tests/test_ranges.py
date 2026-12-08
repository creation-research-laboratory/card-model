"""
Tests for card.ranges: intervals in, young-earth ranges, windows and rate
bins out.

Two kinds of fixture, deliberately.  The window and bin logic is tested on
hand-placed `MappedInterval` rows, whose true ages are chosen to sit exactly
on the edges that matter, so a boundary rule is asserted rather than
incidentally exercised.  Mapping is tested through a real K/Pg calibration
with a dozen hand-written intervals, one per case the plan lists.  The
bundled PBDB datasets appear only where the loader must accept them; the
numbers they produce are pinned in `test_characterization.py`.
"""

import csv
import io
import json
import math
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from card.calibrate import solve_flood_rate
from card.chronology import Chronology
from card.models import ConstantDecayModel
from card.cli import main as card_main
from card.config import RunConfig, example_config_text
from card.ranges import (
    BIN_COLUMNS,
    DAYS_PER_YEAR,
    FLOOD_BINS,
    POST_FLOOD_BINS,
    RANGE_COLUMNS,
    SCHEMA,
    Interval,
    IntervalDataset,
    MappedInterval,
    csv_document,
    load_dataset,
    map_intervals,
    parse_csv,
    parse_dataset,
    rate_bins,
    suggest_scale,
    to_csv,
    window_for,
)
from card.series import SeriesConstraint

CHRON = Chronology()
START, END = CHRON.flood_start_age, CHRON.flood_end_age      # 4400, 4399
DATA = Path(__file__).resolve().parent.parent / "web" / "data"


@pytest.fixture(scope="module")
def kpg():
    """The web app's default preset: 541 Ma / 66 Ma / 12 ka, Masoretic."""
    return solve_flood_rate(pre_flood_secular_age=541e6,
                            post_flood_secular_age=66e6,
                            ice_age_secular_age=12000.0,
                            chronology=CHRON).model


def ma(fad_early, fad_late, lad_early, lad_late, label="taxon", **kw):
    """An Interval written in Ma, the way the data reads."""
    return Interval(label=label, fad_early=fad_early * 1e6,
                    fad_late=fad_late * 1e6, lad_early=lad_early * 1e6,
                    lad_late=lad_late * 1e6, **kw)


def day(d):
    """True AGE of a day after the Flood's onset."""
    return START - d / DAYS_PER_YEAR


def year(y):
    """True AGE of a year after the Flood's end."""
    return END - y


def row(fad, lad, *, extant=False, label="row"):
    """
    A mapped interval placed directly in true AGEs; None is out of range.

    The secular ages are stand-ins chosen only to keep `zero_length` honest:
    equal exactly when the true ages are.
    """
    def secular(age):
        return 1e12 if age is None else age * 1e3

    return MappedInterval(
        label=label, group=None, id=None, extant=extant, occurrences=None,
        fad_secular_age=secular(fad), lad_secular_age=secular(lad),
        in_range=fad is not None, fad_true_age=fad, lad_true_age=lad,
        fad_bracket_true=(fad, fad),
        lad_bracket_true=None if extant else (lad, lad),
        duration_true=None, acceleration=None)


def bin_at(bins, phase, lo):
    [found] = [b for b in bins if b.phase == phase and b.lo == lo]
    return found


# ----------------------------------------------------------------------------
# Interval
# ----------------------------------------------------------------------------

@pytest.mark.parametrize("bounds, message", [
    ((10, 12, 5, 4), "fad_early .* is younger than fad_late"),
    ((10, 8, 4, 5), "lad_early .* is younger than lad_late"),
    ((10, 8, 11, 4), "cannot be younger than the last"),
    ((10, 3, 5, 4), "cannot be younger than the last"),
    ((10, 8, 5, -1), "must be >= 0"),
    ((math.nan, 8, 5, 4), "must be finite"),
    ((math.inf, 8, 5, 4), "must be finite"),
    ((True, 8, 5, 4), "must be a number"),
    (("10", 8, 5, 4), "must be a number"),
])
def test_interval_rejects_brackets_that_do_not_nest(bounds, message):
    fe, fl, le, ll = bounds
    with pytest.raises(ValueError, match=message):
        Interval(label="x", fad_early=fe, fad_late=fl, lad_early=le,
                 lad_late=ll)


@pytest.mark.parametrize("field, value", [
    ("label", ""),
    ("group", ""),
    ("id", 7),
    ("occurrences", -1),
    ("occurrences", 2.0),
    ("occurrences", True),
    ("extant", "yes"),
    ("extant", 1),
])
def test_interval_rejects_bad_metadata(field, value):
    kw = dict(label="x", fad_early=10, fad_late=8, lad_early=5, lad_late=4)
    kw[field] = value
    with pytest.raises(ValueError):
        Interval(**kw)


def test_interval_takes_keywords_only():
    """Four similar floats in a row are an accident waiting to happen."""
    with pytest.raises(TypeError):
        Interval("x", 10, 8, 5, 4)


def test_overlapping_brackets_are_allowed():
    """The common case, not an error: 137 of 217 proboscideans."""
    iv = ma(23.03, 5.333, 11.63, 2.58)
    assert iv.fad_late < iv.lad_early


def test_range_policies():
    iv = ma(20, 16, 10, 4)
    assert iv.range_for("maximum") == (20e6, 4e6)
    assert iv.range_for("minimum") == (16e6, 10e6)
    assert iv.range_for("midpoint") == (18e6, 7e6)
    assert iv.range_for() == iv.range_for("midpoint")


def test_minimum_policy_turns_an_inverted_range_into_a_point():
    """The shortest defensible range is none, in the middle of the overlap."""
    iv = ma(23.03, 5.333, 11.63, 2.58)
    fad, lad = iv.range_for("minimum")
    assert fad == lad == pytest.approx((5.333e6 + 11.63e6) / 2)


def test_midpoint_and_maximum_cannot_invert():
    iv = ma(23.03, 5.333, 11.63, 2.58)
    for policy in ("midpoint", "maximum"):
        fad, lad = iv.range_for(policy)
        assert fad >= lad


@pytest.mark.parametrize("policy", ["maximum", "minimum", "midpoint"])
def test_a_living_taxon_lasts_to_the_present_under_every_policy(policy):
    iv = ma(5.333, 3.6, 0.0117, 0.0, extant=True)
    assert iv.range_for(policy)[1] == 0.0


def test_the_clamp_keys_on_the_flag_not_on_the_bracket():
    """
    Both directions of PBDB's error pass through unchanged.

    An extinct mastodon whose LAD bracket is open to the present is not made
    living, and a flagged-living taxon with a Jurassic LAD is not made
    extinct: the fetch tool lists both for review, and this module does
    exactly what the flags say.
    """
    mastodon = ma(5.333, 3.6, 0.0117, 0.0, extant=False)
    assert mastodon.range_for("midpoint")[1] == pytest.approx(5850.0)
    ludwigia = ma(174.7, 170.9, 170.9, 168.2, extant=True)
    assert ludwigia.range_for("midpoint")[1] == 0.0


def test_unknown_policy_is_rejected():
    with pytest.raises(ValueError, match="policy must be one of"):
        ma(20, 16, 10, 4).range_for("median")


# ----------------------------------------------------------------------------
# Loading the interchange format
# ----------------------------------------------------------------------------

def doc(rows=None, **top):
    base = {
        "schema": SCHEMA,
        "label": "Test clade",
        "unit": "Ma",
        "intervals": rows if rows is not None else [
            {"id": "a", "label": "A", "group": "G", "fad_early": 20,
             "fad_late": 16, "lad_early": 10, "lad_late": 4,
             "occurrences": 3, "extant": False},
        ],
    }
    base.update(top)
    return base


@pytest.mark.parametrize("unit, scale", [("Ma", 1e6), ("ka", 1e3),
                                         ("yr", 1.0)])
def test_units_are_converted_once_at_the_loader(unit, scale):
    dataset = parse_dataset(doc(unit=unit))
    [iv] = dataset.intervals
    assert iv.fad_early == 20 * scale
    assert dataset.unit == unit


def test_a_minimal_upload_needs_four_keys_and_four_bounds():
    dataset = parse_dataset({
        "schema": SCHEMA, "label": "Mine", "unit": "ka",
        "intervals": [{"label": "A", "fad_early": 5, "fad_late": 4,
                       "lad_early": 3, "lad_late": 2}],
    })
    [iv] = dataset.intervals
    assert (iv.group, iv.id, iv.extant, iv.occurrences) == (None,) * 4
    assert dataset.clade_extinct is False and dataset.rank is None


@pytest.mark.parametrize("change, message", [
    ({"lad_lates": 1}, r"intervals\[0\]: unknown key\(s\) lad_lates"),
    ({"fad_early": None}, r"intervals\[0\]: fad_early must be a number"),
    ({"fad_early": 1}, r"intervals\[0\]: interval 'A': fad_early .* is "
                       r"younger than fad_late"),
])
def test_a_bad_row_is_named(change, message):
    bad = doc()["intervals"][0] | change
    with pytest.raises(ValueError, match=message):
        parse_dataset(doc([bad]))


def test_a_missing_bound_is_named():
    bad = dict(doc()["intervals"][0])
    del bad["lad_late"]
    with pytest.raises(ValueError, match=r"intervals\[0\] is missing lad_late"):
        parse_dataset(doc([bad]))


@pytest.mark.parametrize("change, message", [
    ({"colour": "red"}, r"unknown dataset key\(s\): colour"),
    ({"schema": "card.ranges/2"}, "schema must be"),
    ({"unit": "Myr"}, "unit must be one of"),
    ({"intervals": {}}, "intervals must be a list"),
    ({"intervals": []}, "has no intervals"),
    ({"clade_extinct": "yes"}, "clade_extinct must be true or false"),
])
def test_a_bad_dataset_is_rejected(change, message):
    with pytest.raises(ValueError, match=message):
        parse_dataset(doc() | change)


def test_required_dataset_keys():
    for key in ("schema", "label", "unit", "intervals"):
        incomplete = doc()
        del incomplete[key]
        with pytest.raises(ValueError, match=f"missing {key}"):
            parse_dataset(incomplete)


def test_ids_must_be_unique_but_labels_need_not_be():
    """Two accepted ammonoid genera are both *Olcostephanus*."""
    first = doc()["intervals"][0]
    twin = first | {"id": "b"}
    assert len(parse_dataset(doc([first, twin])).intervals) == 2
    with pytest.raises(ValueError, match="id 'a' is used twice"):
        parse_dataset(doc([first, first]))


def test_clade_extinct_overrides_every_row():
    living = doc()["intervals"][0] | {"extant": True}
    dataset = parse_dataset(doc([living], clade_extinct=True))
    assert dataset.intervals[0].extant is False
    assert parse_dataset(doc([living])).intervals[0].extant is True


def test_the_fetch_tools_reports_are_accepted_and_not_read():
    extra = {"$comment": ["x"], "source": {"name": "somewhere"},
             "filtering": {"kept": 1}, "summary": {}, "review": {}}
    dataset = parse_dataset(doc() | extra)
    assert dataset.source == {"name": "somewhere"}


@pytest.mark.parametrize("key, count, rank", [
    ("proboscidea", 217, "species"),
    ("testudines", 1055, "species"),
    ("ammonoidea", 2836, "genus"),
])
def test_the_bundled_datasets_load(key, count, rank):
    dataset = load_dataset(DATA / f"{key}-pbdb.json")
    assert len(dataset.intervals) == count
    assert dataset.rank == rank
    assert dataset.unit == "Ma"
    if key == "ammonoidea":
        assert dataset.clade_extinct
        assert not any(iv.extant for iv in dataset.intervals)


def test_the_oldest_proboscidean_is_read_in_years():
    dataset = load_dataset(DATA / "proboscidea-pbdb.json")
    assert max(iv.fad_early for iv in dataset.intervals) == 59.24e6


# ----------------------------------------------------------------------- csv
#
# The cases are shared with the TypeScript port, which must agree with them
# exactly; see the file's own comment.

CSV_CASES = json.loads(
    (Path(__file__).parent / "data" / "ranges_csv_cases.json")
    .read_text(encoding="utf-8"))["cases"]


def _csv_text(case):
    csv = case["csv"]
    return csv if isinstance(csv, str) else "\n".join(csv) + "\n"


@pytest.mark.parametrize("case", CSV_CASES, ids=[c["name"] for c in CSV_CASES])
def test_the_shared_csv_cases(case):
    text = _csv_text(case)
    if "error" in case:
        with pytest.raises(ValueError) as caught:
            parse_csv(text, case["label"])
        assert str(caught.value) == case["error"]
    else:
        assert csv_document(text, case["label"]) == case["document"]
        assert parse_csv(text, case["label"]) == parse_dataset(case["document"])


def test_a_csv_reads_as_its_json():
    """The hand-written three rows of §4.1, once in each format."""
    text = "\n".join([
        "# label: Hand-written",
        "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma",
        "Too old,700,690,680,670",
        "In the Flood,300,300,300,300",
        "After it,50,49,10,9",
    ])
    rows = [("Too old", 700, 690, 680, 670), ("In the Flood", 300, 300, 300, 300),
            ("After it", 50, 49, 10, 9)]
    as_json = parse_dataset({
        "schema": SCHEMA, "label": "Hand-written", "unit": "Ma",
        "intervals": [dict(zip(("label", "fad_early", "fad_late", "lad_early",
                                "lad_late"), row)) for row in rows],
    })
    assert parse_csv(text) == as_json


def test_a_row_error_names_the_line_not_the_index():
    text = "\n".join([
        "# a comment, so line and index differ",
        "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma",
        "Fine,5,4,3,2",
        "",
        "Backwards,4,5,3,2",
    ])
    with pytest.raises(ValueError, match=r"^line 5: interval 'Backwards': "
                                         r"fad_early .* is younger"):
        parse_csv(text, "x")


def test_load_dataset_reads_a_csv_by_its_suffix(tmp_path):
    path = tmp_path / "My Turtles.CSV"
    path.write_text("label,fad_early_ka,fad_late_ka,lad_early_ka,lad_late_ka\n"
                    "A,5,4,3,2\n", encoding="utf-8")
    dataset = load_dataset(path)
    assert dataset.label == "My Turtles"
    assert dataset.unit == "ka"
    assert dataset.intervals[0].fad_early == 5000.0
    assert load_dataset(str(path)) == dataset


# ----------------------------------------------------------------------------
# Mapping through a real calibration
# ----------------------------------------------------------------------------

FIXTURE = (
    ma(5.333, 3.6, 0.0117, 0.0, label="living", extant=True),
    ma(201.4, 190.8, 170.9, 168.2, label="flagged living, Jurassic LAD",
       extant=True),
    ma(298.9, 290.1, 259.1, 251.902, label="inside the Flood"),
    ma(72.1, 66.0, 61.6, 59.2, label="crossing its end"),
    ma(83.6, 72.1, 83.6, 72.1, label="one bin"),
    ma(560.0, 545.0, 520.0, 510.0, label="starts before the calibration"),
    ma(600.0, 580.0, 560.0, 550.0, label="wholly before it"),
    ma(2.58, 0.781, 0.0117, 0.0, label="extinct, LAD open to present",
       extant=False),
    ma(11.63, 7.246, 5.333, 3.6, label="extancy unknown"),
    ma(23.03, 5.333, 11.63, 2.58, label="overlapping brackets"),
)


def by_label(mapped):
    return {m.label: m for m in mapped}


@pytest.mark.parametrize("policy", ["midpoint", "maximum", "minimum"])
def test_mapping_round_trips_through_the_model(kpg, policy):
    present = CHRON.present_date
    for m in map_intervals(kpg, CHRON, FIXTURE, policy):
        if m.in_range:
            assert kpg.forward_age(m.fad_true_age, present) == pytest.approx(
                m.fad_secular_age, rel=1e-9)
        if m.lad_true_age is not None:
            assert kpg.forward_age(m.lad_true_age, present) == pytest.approx(
                m.lad_secular_age, rel=1e-9, abs=1e-6)


def test_mapping_preserves_order_and_count(kpg):
    mapped = map_intervals(kpg, CHRON, FIXTURE)
    assert [m.label for m in mapped] == [iv.label for iv in FIXTURE]


def test_out_of_range_is_reported_not_dropped(kpg):
    """
    The geologic column's rule: say the record runs off the calibration.

    The LAD is still mapped when it can be, so a chart can draw the bar
    running off the old end rather than lose the row.
    """
    rows = by_label(map_intervals(kpg, CHRON, FIXTURE))
    partial = rows["starts before the calibration"]
    assert not partial.in_range and partial.fad_true_age is None
    assert START > partial.lad_true_age > END
    assert partial.duration_true is None and partial.acceleration is None
    assert partial.fad_bracket_true == (None, None)

    gone = rows["wholly before it"]
    assert gone.fad_true_age is None and gone.lad_true_age is None
    assert gone.lad_bracket_true == (None, None)


def test_a_bracket_bound_past_the_calibration_is_none_alone(kpg):
    """541.0017 Ma is as far as K/Pg reaches; 545 Ma is past it, 520 is not."""
    [m] = map_intervals(kpg, CHRON, [ma(560, 520, 510, 505)], "minimum")
    assert m.in_range
    assert m.fad_bracket_true[0] is None
    assert m.fad_bracket_true[1] == m.fad_true_age


def test_brackets_map_oldest_first(kpg):
    for m in map_intervals(kpg, CHRON, FIXTURE):
        early, late = m.fad_bracket_true
        if early is not None:
            assert early >= late
        if m.lad_bracket_true and None not in m.lad_bracket_true:
            assert m.lad_bracket_true[0] >= m.lad_bracket_true[1]


def test_living_taxa_reach_the_present_without_a_whisker(kpg):
    rows = by_label(map_intervals(kpg, CHRON, FIXTURE))
    for label in ("living", "flagged living, Jurassic LAD"):
        m = rows[label]
        assert m.lad_true_age == 0.0 and m.lad_bracket_true is None
        assert m.duration_true == m.fad_true_age
    assert rows["extinct, LAD open to present"].lad_bracket_true is not None


def test_a_zero_length_range_has_no_acceleration(kpg):
    m = by_label(map_intervals(kpg, CHRON, FIXTURE))["one bin"]
    assert m.zero_length
    assert m.duration_true == 0.0
    assert m.acceleration is None


def test_acceleration_is_secular_over_true(kpg):
    m = by_label(map_intervals(kpg, CHRON, FIXTURE))["crossing its end"]
    assert m.acceleration == pytest.approx(
        (m.fad_secular_age - m.lad_secular_age) / m.duration_true)
    assert m.fad_true_age > END > m.lad_true_age


@pytest.mark.parametrize("secular, expected", [(66e6, END), (541e6, START)])
def test_calibration_anchors_map_exactly(kpg, secular, expected):
    """
    66 Ma *is* the Flood's end at K/Pg, and the data puts ranges on it.

    Without the snap, which side of the boundary a Maastrichtian LAD lands
    on is decided by the last bit of a root find: at E-O the raw inverse of
    33.9 Ma lands 1.8e-12 years after the Flood's end, and at N/Q the inverse
    of 2.58 Ma 2.7e-12 years before it.
    """
    [m] = map_intervals(kpg, CHRON, [Interval(
        label="x", fad_early=secular, fad_late=secular, lad_early=secular,
        lad_late=secular)])
    assert m.fad_true_age == expected


def test_the_snap_is_numerical_only(kpg):
    """66.0001 Ma -- 100 secular years -- is a real difference, and kept."""
    [m] = map_intervals(kpg, CHRON, [ma(66.0001, 66.0001, 66.0001, 66.0001)])
    assert m.fad_true_age > END


def test_any_decay_model_will_do():
    """At constant decay, secular years are true years."""
    dataset = parse_dataset(doc(
        [{"label": "A", "fad_early": 3000, "fad_late": 2000,
          "lad_early": 1500, "lad_late": 500}], unit="yr"))
    [m] = map_intervals(ConstantDecayModel(), CHRON, dataset.intervals)
    assert m.fad_true_age == pytest.approx(2500.0)
    assert m.lad_true_age == pytest.approx(1000.0)
    assert m.acceleration == pytest.approx(1.0)


def test_mapping_rejects_bad_input(kpg):
    with pytest.raises(ValueError, match="policy"):
        map_intervals(kpg, CHRON, FIXTURE, "longest")
    with pytest.raises(ValueError, match="must be an Interval"):
        map_intervals(kpg, CHRON, [{"label": "dict"}])
    with pytest.raises(ValueError, match="must be a DecayModel"):
        map_intervals("model", CHRON, FIXTURE)
    with pytest.raises(ValueError, match="must be a Chronology"):
        map_intervals(kpg, {"age_of_earth": 6056}, FIXTURE)


def test_the_fixture_through_every_step(kpg):
    """The plan's hand-written set, end to end, at the default preset."""
    mapped = map_intervals(kpg, CHRON, FIXTURE)
    window = window_for(mapped, CHRON)
    assert window.layout == "split"
    assert (window.out_of_range, window.pre_flood, window.in_flood,
            window.post_flood) == (2, 0, 4, 4)
    assert window.clipped_old == 2
    assert window.visible == 9
    assert sum(b.originations for b in rate_bins(mapped, CHRON)) == 8


# ----------------------------------------------------------------------------
# Windows
# ----------------------------------------------------------------------------

def census(window):
    return (window.out_of_range, window.pre_flood, window.in_flood,
            window.post_flood)


def test_post_flood_layout():
    window = window_for([row(year(20), year(300)), row(year(100), 0.0)],
                        CHRON)
    assert window.layout == "post_flood"
    assert window.flood_days is None
    assert window.post_flood_years == (20.0, END)
    assert window.true_age_span == (year(20), 0.0)
    assert census(window) == (0, 0, 0, 2)


def test_flood_layout():
    window = window_for([row(day(10), day(50)), row(day(20), day(30))], CHRON)
    assert window.layout == "flood"
    assert window.post_flood_years is None
    assert window.flood_days == pytest.approx((10.0, 50.0))
    assert census(window) == (0, 0, 2, 0)


def test_split_layout_runs_each_panel_to_the_break():
    window = window_for([row(day(30), day(60)), row(year(5), year(900))],
                        CHRON)
    assert window.layout == "split"
    assert window.flood_days == pytest.approx((30.0, 365.25))
    assert window.post_flood_years == (0.0, 900.0)


def test_a_range_crossing_the_end_splits_the_layout():
    window = window_for([row(day(300), year(16))], CHRON)
    assert window.layout == "split"
    assert census(window) == (0, 0, 1, 0)


def test_a_lad_on_the_flood_end_stays_inside_it():
    """68 ammonoid genera end exactly there under the maximum policy."""
    window = window_for([row(day(100), END), row(day(20), day(40))], CHRON)
    assert window.layout == "flood"
    assert window.flood_days == pytest.approx((20.0, 365.25))


def test_a_fad_on_the_flood_end_starts_after_it():
    """35 proboscideans start exactly there under maximum at N/Q."""
    window = window_for([row(END, year(50))], CHRON)
    assert window.layout == "post_flood"
    assert census(window) == (0, 0, 0, 1)
    assert window.post_flood_years == (0.0, 50.0)


def test_a_point_on_the_flood_end_is_after_it():
    window = window_for([row(END, END)], CHRON)
    assert window.layout == "post_flood"
    assert census(window) == (0, 0, 0, 1)


def test_a_fad_on_the_onset_is_inside_the_flood():
    window = window_for([row(START, day(5))], CHRON)
    assert census(window) == (0, 0, 1, 0)
    assert window.flood_days == (0.0, pytest.approx(5.0))


def test_pre_flood_fads_are_clipped_at_the_onset():
    window = window_for([row(4500.0, day(100)), row(day(50), day(60))],
                        CHRON)
    assert window.layout == "flood"
    assert window.flood_days[0] == 0.0
    assert census(window) == (0, 1, 1, 0)
    assert window.clipped_old == 1
    assert window.visible == 2


def test_out_of_range_rows_are_counted_and_clipped():
    window = window_for([row(None, day(100)), row(None, None),
                         row(day(50), day(60))], CHRON)
    assert census(window) == (2, 0, 1, 0)
    assert window.clipped_old == 2
    assert window.visible == 2          # the one whose LAD is in range


def test_nothing_to_show_is_an_error_for_the_data_extent():
    rows = [row(None, None), row(5000.0, 4800.0)]
    with pytest.raises(ValueError, match="no interval reaches the Flood"):
        window_for(rows, CHRON)
    window = window_for(rows, CHRON, "full")
    assert census(window) == (1, 1, 0, 0)


def test_full_extent_is_creation_to_present():
    window = window_for([row(day(30), year(5))], CHRON, "full")
    assert window.layout == "full"
    assert window.true_age_span == (CHRON.age_of_earth, 0.0)
    assert window.flood_days is None and window.post_flood_years is None
    assert (window.flood_scale, window.post_flood_scale) == ("linear",
                                                             "linear")
    assert window.clipped_old == window.clipped_young == 0


def test_flood_extent_is_the_whole_year_and_clips_what_follows():
    rows = [row(day(30), day(40)), row(day(300), year(5)),
            row(year(10), year(20))]
    window = window_for(rows, CHRON, "flood")
    assert window.layout == "flood"
    assert window.flood_days == (0.0, 365.25)
    assert window.true_age_span == (START, END)
    assert window.clipped_young == 2
    assert window.visible == 2
    assert census(window) == (0, 0, 2, 1)


def test_an_instantaneous_flood_has_no_flood_extent():
    instant = Chronology(flood_start_date=1656.0, flood_end_date=1656.0)
    with pytest.raises(ValueError, match="instantaneous Flood"):
        window_for([row(100.0, 50.0)], instant, "flood")


@pytest.mark.parametrize("extent", ["data", "full", "flood"])
def test_the_census_always_accounts_for_every_row(extent):
    rows = [row(None, None), row(None, day(3)), row(4450.0, day(9)),
            row(day(30), day(40)), row(day(300), year(5)), row(END, END),
            row(year(10), 0.0, extant=True)]
    assert sum(census(window_for(rows, CHRON, extent))) == len(rows)


def test_window_rejects_bad_input():
    with pytest.raises(ValueError, match="no intervals"):
        window_for([], CHRON)
    with pytest.raises(ValueError, match="extent must be one of"):
        window_for([row(day(1), day(2))], CHRON, "flood_year")
    with pytest.raises(ValueError, match="must be a MappedInterval"):
        window_for([ma(20, 16, 10, 4)], CHRON)


# ----------------------------------------------------------------------------
# Scale
# ----------------------------------------------------------------------------

def test_log_when_most_fads_crowd_the_flood_end():
    """Proboscidea's shape: deep history jammed against the Flood's end."""
    rows = ([row(year(y), 0.0) for y in (1, 2, 3, 4, 5, 6)]
            + [row(year(y), 0.0) for y in (1000, 2000, 3000, 4000)])
    assert suggest_scale(rows, CHRON, "post_flood") == "log"
    assert window_for(rows, CHRON).post_flood_scale == "log"


def test_linear_when_fads_are_spread():
    rows = [row(year(y), 0.0) for y in (1, 800, 1600, 2400, 3200, 4000)]
    assert suggest_scale(rows, CHRON, "post_flood") == "linear"


def test_a_panel_the_window_lacks_is_linear():
    rows = [row(year(y), 0.0) for y in (1, 2, 3)]
    assert suggest_scale(rows, CHRON, "flood") == "linear"
    with pytest.raises(ValueError, match="panel must be one of"):
        suggest_scale(rows, CHRON, "pre_flood")


def test_the_flood_panel_has_the_same_test():
    rows = ([row(day(d), day(d + 1)) for d in (10, 11, 12)]
            + [row(day(d), day(d + 1)) for d in (200, 300)])
    window = window_for(rows, CHRON)
    assert window.layout == "flood"
    assert window.flood_scale == "log"


# ----------------------------------------------------------------------------
# Rate bins
# ----------------------------------------------------------------------------

def test_bins_run_through_the_flood_then_after_it():
    bins = rate_bins([row(day(5), day(6))], CHRON)
    flood = [(b.lo, b.hi) for b in bins if b.phase == "flood"]
    post = [(b.lo, b.hi) for b in bins if b.phase == "post_flood"]
    assert flood == list(zip(FLOOD_BINS, FLOOD_BINS[1:]))
    assert post == [*POST_FLOOD_BINS[:-1], (2000.0, END)]
    assert [b.phase for b in bins] == ["flood"] * 9 + ["post_flood"] * 7
    assert {b.unit for b in bins if b.phase == "flood"} == {"day"}


def test_in_flood_rates_are_per_day_and_never_annualised():
    rows = [row(day(d), day(d + 0.5)) for d in (31, 40, 55)]
    b = bin_at(rate_bins(rows, CHRON), "flood", 30.0)
    assert b.originations == 3
    assert b.origination_rate == pytest.approx(3 / 30)
    assert b.extinctions == 3


def test_post_flood_rates_are_per_year():
    rows = [row(year(y), year(y + 1)) for y in (150, 200, 250, 300)]
    b = bin_at(rate_bins(rows, CHRON), "post_flood", 100.0)
    assert b.origination_rate == pytest.approx(4 / 400)


def test_a_fad_on_an_edge_belongs_to_the_later_bin():
    bins = rate_bins([row(year(10), year(50))], CHRON)
    assert bin_at(bins, "post_flood", 10.0).originations == 1
    assert bin_at(bins, "post_flood", 1.0).originations == 0


def test_a_lad_on_an_edge_belongs_to_the_earlier_bin():
    bins = rate_bins([row(year(5), year(10))], CHRON)
    assert bin_at(bins, "post_flood", 1.0).extinctions == 1
    assert bin_at(bins, "post_flood", 10.0).extinctions == 0
    assert bin_at(bins, "post_flood", 10.0).standing_diversity == 0


def test_a_point_on_an_edge_counts_once_in_the_later_bin():
    bins = rate_bins([row(year(10), year(10))], CHRON)
    later = bin_at(bins, "post_flood", 10.0)
    assert (later.originations, later.extinctions,
            later.standing_diversity) == (1, 1, 1)
    assert sum(b.originations + b.extinctions for b in bins) == 2


def test_the_flood_end_is_an_edge_like_any_other():
    bins = rate_bins([row(END, year(3)), row(day(100), END)], CHRON)
    assert bin_at(bins, "post_flood", 0.0).originations == 1
    assert bin_at(bins, "flood", 240.0).originations == 0
    assert bin_at(bins, "flood", 240.0).extinctions == 1
    assert bin_at(bins, "post_flood", 0.0).extinctions == 0


def test_a_lad_on_the_onset_is_before_every_bin():
    bins = rate_bins([row(4500.0, START)], CHRON)
    assert sum(b.extinctions + b.originations + b.standing_diversity
               for b in bins) == 0


def test_a_living_taxon_does_not_go_extinct():
    bins = rate_bins([row(year(3000), 0.0, extant=True)], CHRON)
    last = bins[-1]
    assert (last.originations, last.extinctions) == (1, 0)


def test_an_extinct_lad_at_the_present_counts_in_the_last_bin():
    """The `lla = 0` artifact under the maximum policy: extinct, at 0 BP."""
    bins = rate_bins([row(year(3000), 0.0, extant=False)], CHRON)
    assert bins[-1].extinctions == 1


def test_out_of_range_rows_are_standing_but_never_originate():
    bins = rate_bins([row(None, day(20))], CHRON)
    assert sum(b.originations for b in bins) == 0
    standing = [b.standing_diversity for b in bins if b.phase == "flood"]
    assert standing == [1, 1, 1, 1, 1, 0, 0, 0, 0]
    assert bin_at(bins, "flood", 14.0).extinctions == 1


def test_turnover_is_unresolved_when_ranges_are_shorter_than_bins():
    """1,313 ammonoid genera originate in days 30-60 and 1,314 end there."""
    short = [row(day(d), day(d + 2)) for d in (31, 35, 40)]
    b = bin_at(rate_bins(short, CHRON), "flood", 30.0)
    assert b.median_duration == pytest.approx(2.0)
    assert not b.turnover_resolved

    long = [row(day(d), day(d + 100)) for d in (31, 35, 40)]
    b = bin_at(rate_bins(long, CHRON), "flood", 30.0)
    assert b.turnover_resolved


def test_an_empty_bin_is_resolved_and_has_no_median():
    b = bin_at(rate_bins([row(day(5), day(6))], CHRON), "flood", 30.0)
    assert b.median_duration is None and b.turnover_resolved


def test_a_short_chronology_drops_bins_past_the_present():
    short = Chronology(age_of_earth=2000.0, flood_start_date=1000.0,
                       flood_end_date=1001.0, ice_age_end_date=1500.0)
    post = [(b.lo, b.hi) for b in rate_bins([row(500.0, 400.0)], short)
            if b.phase == "post_flood"]
    assert post == [(0.0, 1.0), (1.0, 10.0), (10.0, 100.0), (100.0, 500.0),
                    (500.0, 999.0)]


def test_an_instantaneous_flood_needs_no_flood_bins():
    instant = Chronology(flood_start_date=1656.0, flood_end_date=1656.0)
    with pytest.raises(ValueError, match=r"flood_bins=\(\)"):
        rate_bins([row(100.0, 50.0)], instant)
    bins = rate_bins([row(100.0, 50.0)], instant, flood_bins=())
    assert {b.phase for b in bins} == {"post_flood"}


@pytest.mark.parametrize("flood_bins, message", [
    ((1.0, 365.25), "from day 0"),
    ((0.0, 100.0), "the Flood's length"),
    ((0.0, 50.0, 30.0, 365.25), "strictly increasing"),
    ((0.0,), "at least two"),
])
def test_flood_bins_are_validated(flood_bins, message):
    with pytest.raises(ValueError, match=message):
        rate_bins([row(day(5), day(6))], CHRON, flood_bins=flood_bins)


@pytest.mark.parametrize("post_flood_bins, message", [
    (((1.0, 10.0),), "start at year 0"),
    (((0.0, 1.0), (2.0, 10.0)), "contiguous"),
    (((0.0, None), (None, 10.0)), "only the last"),
    (((0.0, 1.0), (1.0, 1.0)), "empty or reversed"),
    (((0.0,),), r"a \(lo, hi\) pair"),
])
def test_post_flood_bins_are_validated(post_flood_bins, message):
    with pytest.raises(ValueError, match=message):
        rate_bins([row(day(5), day(6))], CHRON,
                  post_flood_bins=post_flood_bins)


def test_bins_are_the_same_under_every_calibration(kpg):
    """Anchored to the chronology's Flood, which no calibration moves."""
    other = solve_flood_rate(pre_flood_secular_age=541e6,
                             post_flood_secular_age=2.58e6,
                             ice_age_secular_age=12000.0,
                             chronology=CHRON).model
    edges = [[(b.phase, b.lo, b.hi) for b in rate_bins(
        map_intervals(model, CHRON, FIXTURE), CHRON)]
        for model in (kpg, other)]
    assert edges[0] == edges[1]


def test_rate_bins_reject_bad_input():
    with pytest.raises(ValueError, match="no intervals"):
        rate_bins([], CHRON)
    with pytest.raises(ValueError, match="must be a Chronology"):
        rate_bins([row(day(5), day(6))], None)


def test_dataset_rows_are_validated_on_construction():
    iv = ma(20, 16, 10, 4)
    with pytest.raises(ValueError, match="must be an Interval"):
        IntervalDataset(label="x", intervals=(iv, "row"))
    dataset = IntervalDataset(label="x", intervals=[replace(iv, extant=True)],
                              clade_extinct=True)
    assert dataset.intervals[0].extant is False
    assert isinstance(dataset.intervals, tuple)


# ----------------------------------------------------------------------------
# The CSV a reader takes away: `to_csv` and `card ranges`
# ----------------------------------------------------------------------------

STAMP = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
EDGES = (
    ma(66.0, 66.0, 61.6, 59.2, label="starts on the Flood's end"),
    ma(72.1, 70.0, 68.0, 66.0, label="ends on it"),
    ma(83.6, 72.1, 83.6, 72.1, label="one bin"),
)


def written(model, dataset, **kw):
    kw.setdefault("generated", STAMP)
    return to_csv(model, CHRON, dataset, **kw)


def table(text):
    """Header lines, then the rows as dicts keyed by column."""
    lines = text.split("\n")
    header = [l for l in lines if l.startswith("#")]
    body = "\n".join(l for l in lines if not l.startswith("#"))
    return header, list(csv.DictReader(io.StringIO(body)))


def number(cell):
    return None if cell == "" else float(cell)


@pytest.fixture(scope="module")
def fixture_dataset():
    return IntervalDataset(label="fixture", intervals=FIXTURE + EDGES,
                           rank="species")


def test_the_csv_reproduces_section_2_5(kpg):
    """Proboscidea at K/Pg, maximum policy: §2.5's binned curve, from the file."""
    _, rows = table(written(kpg, load_dataset(DATA / "proboscidea-pbdb.json"),
                            policy="maximum"))
    post = [r for r in rows if r["phase"] == "post_flood"]
    assert [int(r["originations"]) for r in post] == [0, 0, 12, 120, 79, 6, 0]
    peak = max(post, key=lambda r: float(r["origination_rate"]))
    assert (peak["lo"], peak["hi"], peak["origination_rate"]) == (
        "100.0", "500.0", "0.3")
    assert {r["unit"] for r in post} == {"year"}


def test_the_csv_reproduces_section_2_8(kpg):
    """Ammonoid genera at K/Pg: counted per day, and the turnover unresolved."""
    _, rows = table(written(kpg, load_dataset(DATA / "ammonoidea-pbdb.json")))
    flood = [r for r in rows if r["phase"] == "flood"]
    assert {r["unit"] for r in flood} == {"day"}
    by_lo = {r["lo"]: r for r in flood}
    assert by_lo["30.0"]["originations"] == "1313"
    assert by_lo["30.0"]["extinctions"] == "1314"
    assert float(by_lo["30.0"]["origination_rate"]) == pytest.approx(43.8, abs=0.05)
    assert by_lo["30.0"]["turnover_resolved"] == "false"


def test_bin_rows_are_rate_bins_verbatim(kpg, fixture_dataset):
    _, rows = table(written(kpg, fixture_dataset))
    bins = rate_bins(map_intervals(kpg, CHRON, fixture_dataset.intervals),
                     CHRON)
    assert len(rows) == len(bins)
    for r, b in zip(rows, bins):
        assert tuple(r) == BIN_COLUMNS
        assert r["phase"] == b.phase and r["unit"] == b.unit
        assert (float(r["lo"]), float(r["hi"])) == (b.lo, b.hi)
        assert (int(r["originations"]), int(r["extinctions"])) == (
            b.originations, b.extinctions)
        assert float(r["origination_rate"]) == b.origination_rate
        assert float(r["extinction_rate"]) == b.extinction_rate
        assert int(r["standing_diversity"]) == b.standing_diversity
        assert number(r["median_duration"]) == b.median_duration
        assert r["turnover_resolved"] == str(b.turnover_resolved).lower()


def test_range_rows_are_the_mapping_in_input_order(kpg, fixture_dataset):
    _, rows = table(written(kpg, fixture_dataset, table="ranges"))
    mapped = map_intervals(kpg, CHRON, fixture_dataset.intervals)
    assert [r["label"] for r in rows] == [m.label for m in mapped]
    for r, m in zip(rows, mapped):
        assert tuple(r) == RANGE_COLUMNS
        assert float(r["fad_secular_age_yr"]) == m.fad_secular_age
        assert number(r["fad_true_age_ybp"]) == m.fad_true_age
        assert number(r["lad_true_age_ybp"]) == m.lad_true_age
        assert number(r["duration_true_yr"]) == m.duration_true
        assert r["in_range"] == str(m.in_range).lower()
        # One instant, one unit: never a day and a year for the same end.
        for end in ("fad", "lad"):
            day_, after = r[f"{end}_flood_day"], r[f"{end}_years_after_flood"]
            assert not (day_ and after)
            assert bool(day_) == (r[f"{end}_phase"] == "flood")
            assert bool(after) == (r[f"{end}_phase"] == "post_flood")


def test_range_phases_follow_the_boundary_rule(kpg, fixture_dataset):
    """A FAD on the Flood's end is after it; a LAD on it is inside it."""
    _, rows = table(written(kpg, fixture_dataset, policy="maximum",
                            table="ranges"))
    rows = {r["label"]: r for r in rows}
    starts = rows["starts on the Flood's end"]
    assert (starts["fad_phase"], starts["fad_years_after_flood"],
            starts["fad_flood_day"]) == ("post_flood", "0.0", "")
    ends = rows["ends on it"]
    assert (ends["lad_phase"], ends["lad_flood_day"]) == ("flood", "365.25")
    assert rows["starts before the calibration"]["fad_phase"] == "out_of_range"
    assert rows["wholly before it"]["lad_phase"] == "out_of_range"
    assert rows["living"]["lad_phase"] == "post_flood"
    assert rows["living"]["lad_years_after_flood"] == repr(END)


def test_the_header_carries_the_model_the_data_and_the_caveats(kpg):
    text = written(kpg, load_dataset(DATA / "ammonoidea-pbdb.json"),
                   constraints=[SeriesConstraint("K/Pg", END, 66e6, 1e-15)],
                   description="preset masoretic-kpg")
    header, _ = table(text)
    joined = "\n".join(header)
    for field in ("# generated: 2026-12-07T12:00:00Z", "# source: preset masoretic-kpg",
                  "age_of_earth=6056.0", "k_PF=", "# lambda_F2:",
                  "# constraint: K/Pg: 4399.0 YBP -> 66000000.0 yr apparent",
                  "# dataset: Ammonoidea: 2836 intervals, rank genus",
                  "clade extinct", "The Paleobiology Database",
                  "# range policy: midpoint"):
        assert field in joined
    # Section 7, every point of it, and the rank: these are genera.
    for claim in ("not a measured speciation rate", "sampling statistic",
                  "not dates", "null model", "rank genus, not species",
                  "Never convert one into the other", "turnover_resolved"):
        assert claim in joined
    # The model lines are the series file's, so both files describe a model
    # the same way.
    params = next(l for l in header if l.startswith("# parameters: "))
    assert dict(kv.split("=") for kv in params[14:].split())["k_F"] == repr(
        kpg.params.k_F)


def test_a_species_file_has_no_rank_caveat(kpg):
    header, _ = table(written(kpg, load_dataset(DATA / "proboscidea-pbdb.json")))
    assert not any("not species" in l for l in header)


def test_the_census_and_the_aggregate():
    """N/Q, maximum: §2.5's 169 inside the Flood and 35 on its end."""
    nq = solve_flood_rate(pre_flood_secular_age=541e6,
                          post_flood_secular_age=2.58e6,
                          ice_age_secular_age=12000.0, chronology=CHRON).model
    header, _ = table(written(nq, load_dataset(DATA / "proboscidea-pbdb.json"),
                              policy="maximum"))
    census = next(l for l in header if l.startswith("# census:"))
    assert census == (
        "# census: of 217 first appearances, 0 are older than the calibration "
        "reaches, 0 fall before the Flood, 169 inside it and 48 after it; 35 "
        "of those sit exactly on its end")
    rate = next(l for l in header if l.startswith("# post-Flood rate:"))
    assert rate.startswith(
        f"# post-Flood rate: 48 first appearances in 4399.0 years, {48 / 4399.0!r} per year.")


def test_text_is_quoted_so_it_survives_a_reader(kpg):
    awkward = 'Genus, "species" #2'
    dataset = IntervalDataset(
        label="line one\nline two", rank=None,
        intervals=(replace(EDGES[2], label=awkward, group="a,b"),
                   replace(EDGES[2], label="plain", group="#2")))
    text = written(kpg, dataset, table="ranges")
    header, rows = table(text)
    assert (rows[0]["label"], rows[0]["group"]) == (awkward, "a,b")
    # pandas' comment='#' cuts a line at an unquoted '#', even mid-row.
    assert '\nplain,"#2",' in text
    # A newline in the dataset's label cannot end its header line early.
    assert "# dataset: line one line two: 2 intervals, rank not stated" in header
    assert any("taxa of unstated rank" in l for l in header)


def test_same_inputs_same_bytes_and_the_stamp_is_utc(kpg, fixture_dataset):
    assert written(kpg, fixture_dataset) == written(kpg, fixture_dataset)
    later = STAMP.astimezone(timezone(timedelta(hours=-6)))
    assert written(kpg, fixture_dataset, generated=later) == written(
        kpg, fixture_dataset)
    text = written(kpg, fixture_dataset)
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "\r" not in text


def test_a_dataset_the_calibration_cannot_reach_still_writes(kpg):
    """Nothing to chart is still a file: the census says where it all went."""
    old = IntervalDataset(label="too old", rank="species",
                          intervals=(FIXTURE[6], replace(FIXTURE[6], label="also")))
    header, rows = table(written(kpg, old))
    assert any("of 2 first appearances, 2 are older than the calibration "
               "reaches" in line for line in header)
    assert {int(r["originations"]) for r in rows} == {0}


def test_one_interval_is_singular(kpg):
    one = IntervalDataset(label="one", intervals=EDGES[:1], rank="species")
    header, _ = table(written(kpg, one))
    assert "# dataset: one: 1 interval, rank species" in header


def test_an_instantaneous_flood_has_no_flood_rows(kpg, fixture_dataset):
    # The bins follow the chronology's Flood, not the model's, so a zero-length
    # one has no days to bin whatever the model says.
    instant = Chronology(flood_end_date=CHRON.flood_start_date)
    _, rows = table(to_csv(kpg, instant, fixture_dataset, generated=STAMP))
    assert rows and {r["phase"] for r in rows} == {"post_flood"}


@pytest.mark.parametrize("change, message", [
    ({"policy": "longest"}, "policy"),
    ({"table": "both"}, "table"),
    ({"dataset": FIXTURE}, "must be an IntervalDataset"),
])
def test_to_csv_rejects_bad_input(kpg, fixture_dataset, change, message):
    kw = {"dataset": fixture_dataset, **change}
    dataset = kw.pop("dataset")
    with pytest.raises(ValueError, match=message):
        written(kpg, dataset, **kw)


@pytest.fixture
def run_config(tmp_path):
    path = tmp_path / "run.yaml"
    path.write_text(example_config_text(), encoding="utf-8")
    return path


def expected_from_config(config_path, dataset_path, **kw):
    """What `card ranges` must write: `to_csv`, given the config's solve."""
    config = RunConfig.from_file(config_path)
    result = config.solve_exactly()
    ordered = sorted(config.constraints, key=lambda c: c.young_age,
                     reverse=True)
    return to_csv(
        result.model, config.chronology, load_dataset(dataset_path),
        constraints=[SeriesConstraint(c.label or f"{c.young_age:g} YBP",
                                      c.young_age, c.secular_age, r)
                     for c, r in zip(ordered, result.residuals)],
        description=(f"card ranges {Path(dataset_path).name} "
                     f"--config {Path(config_path).name}"),
        generated=STAMP, **kw)


@pytest.mark.parametrize("policy, which", [("midpoint", "bins"),
                                           ("maximum", "ranges")])
def test_card_ranges_writes_to_csv_byte_for_byte(run_config, tmp_path,
                                                 policy, which):
    out = tmp_path / "out.csv"
    dataset = DATA / "testudines-pbdb.json"
    status = card_main(["ranges", str(dataset), "--config", str(run_config),
                        "--policy", policy, "--table", which,
                        "--generated", "2026-12-07T12:00:00Z", "-o", str(out)])
    assert status == 0
    assert out.read_bytes() == expected_from_config(
        run_config, dataset, policy=policy, table=which).encode("utf-8")


def test_card_ranges_writes_to_stdout_and_reads_a_csv(run_config, tmp_path,
                                                      capsys):
    upload = tmp_path / "three.csv"
    upload.write_text(
        "label,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma\n"
        "Too old,700,690,680,670\nIn the Flood,300,300,300,300\n"
        "After it,50,49,10,9\n", encoding="utf-8")
    status = card_main(["ranges", str(upload), "--config", str(run_config),
                        "--generated", "2026-12-07T12:00:00"])
    assert status == 0
    assert capsys.readouterr().out == expected_from_config(run_config, upload)


@pytest.mark.parametrize("args, message", [
    (["--generated", "yesterday"], "--generated must be an ISO 8601 time"),
    (["--config", "missing.yaml"], "missing.yaml"),
])
def test_card_ranges_reports_problems_without_a_traceback(run_config, capsys,
                                                          args, message):
    argv = ["ranges", str(DATA / "proboscidea-pbdb.json"),
            "--config", str(run_config), *args]
    assert card_main(argv) == 2
    assert message in capsys.readouterr().err
