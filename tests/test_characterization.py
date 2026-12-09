"""
Characterization tests: pin currently known-good numbers.

These tests freeze the numerical behavior of the code as of 2026-07-19 so the
planned restructuring (splitting decay_solver.py into a package, generalizing
the MCMC fitter, etc.) can be verified not to change any results.  The pinned
values were computed with the pre-refactor code and cross-checked against
todo.md's recorded calibration solutions.

If a deliberate model change alters these numbers, update the pins in the
same commit and say why in the commit message.

Note: the Ice Age constant's convention ambiguity was resolved 2026-07-19 and
the names were made self-describing on 2026-07-26 — ICE_AGE_END_DATE is years
after Creation (3500) and ICE_AGE_END_AGE is years before present (2556).
These tests pin behavior for explicit numeric inputs only, so they were
unaffected by both changes.
"""

from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import median

import numpy as np
import pytest

from card import (
    AGE_OF_EARTH,
    GeneralModel,
    GeneralModelParams,
)
from card.calibrate import solve_flood_rate
from card.chronology import Chronology
from card.grid import (arrival_bins, cell_frames, first_arrival_by_label,
                       intervals_for_cells, load_occurrences, map_arrivals)
from card.ranges import (
    days_after_onset,
    load_dataset,
    map_intervals,
    rate_bins,
    window_for,
    years_after_flood,
)


# ----------------------------------------------------------------------------
# Standard test-suite GeneralModel (Creation pulse + Flood)
# ----------------------------------------------------------------------------

STANDARD_GENERAL_PARAMS = GeneralModelParams(
    lambda_c=1e3,
    lambda_F=1e5,
    lambda_bg=1.0,
    k_c=1e-1,
    k_F=0.0,
    k_PF=8.04e-3,
    t_c=1,
    t_F=1656,
    t_F2=1657,
)

# (true_age_YBP, expected_secular_age)
STANDARD_FORWARD_PINS = [
    (100, 100.00000000670049),
    (4000, 506967.91547301115),
    (4200, 2515426.0568526606),
    (5000, 12542685.567458514),
    (AGE_OF_EARTH, 12554730.572396468),  # maximum achievable secular age
]


@pytest.mark.parametrize("true_age, expected_secular", STANDARD_FORWARD_PINS)
def test_standard_general_model_forward_ages(true_age, expected_secular):
    model = GeneralModel(STANDARD_GENERAL_PARAMS)
    assert model.forward_age(true_age) == pytest.approx(expected_secular, rel=1e-6)


# ----------------------------------------------------------------------------
# MCMC posterior-median flood-only model (values from the fitted inversion,
# also used by the __main__ demo block of decay_solver.py)
# ----------------------------------------------------------------------------

POSTERIOR_LAMBDA_F = 10 ** 5.7628
POSTERIOR_K_F = 10 ** -2.8562


def make_posterior_model():
    return GeneralModel.flood_only(lambda_F=POSTERIOR_LAMBDA_F,
                                   k_F=0.0,
                                   k_PF=POSTERIOR_K_F,
                                   t_F=1656)


def test_posterior_model_flood_rock_secular_age():
    # A rock formed at the Flood (4400 YBP) appears ~415 Myr old.
    model = make_posterior_model()
    assert model.forward_age(4400) == pytest.approx(415584268.13722837, rel=1e-6)


def test_posterior_model_max_secular_age():
    # Re-pinned when compute_integral moved from scipy quad to the exact
    # closed form.  The previous pin (415044227.5221515) was quadrature error:
    # quad, given no breakpoints, misplaced ~8.7e-5 of an integral spanning the
    # Flood discontinuity.  The value below is the analytically exact one and
    # agrees with analytic_flood_only_secular_age() to ~1e-16.
    model = make_posterior_model()
    assert model.forward_age(AGE_OF_EARTH) == pytest.approx(415585924.13722837, rel=1e-12)


def test_posterior_model_inverse_of_65_myr():
    # A rock that appears 65 Myr old truly formed ~3077 years ago.
    model = make_posterior_model()
    assert model.inverse_age(65e6) == pytest.approx(3076.043341296787, rel=1e-6)


def test_posterior_model_cannot_produce_540_myr():
    # This model's ceiling (~4.15e8 yr) is below 540 Myr; inverting 540 Myr
    # must raise rather than return a spurious age.
    model = make_posterior_model()
    with pytest.raises(ValueError):
        model.inverse_age(540e6)


# ----------------------------------------------------------------------------
# Calibration solutions (recorded in todo.md, 2026-07-11)
#
# Joint solve: (lambda_F, k_PF) chosen so BOTH paired dates are honored:
#     forward_age(flood_ybp)   = 541 Ma   (Precambrian-Cambrian boundary)
#     forward_age(ice_age_ybp) = 12 ka    (end of the Ice Age)
# ----------------------------------------------------------------------------

FLOOD_SECULAR = 541e6
ICE_AGE_SECULAR = 12e3

# (flood_ybp, ice_age_ybp, solved_lambda_F, solved_k_PF)
JOINT_CALIBRATION_PINS = [
    (5324, 4200, 5312542.703863794, 0.009917339712746347),
    (4374, 3500, 6761171.8507356495, 0.012655812042011749),
]


@pytest.mark.parametrize("flood_ybp, ice_ybp, lambda_F, k_PF",
                         JOINT_CALIBRATION_PINS)
def test_joint_calibration_solutions_honor_both_dates(flood_ybp, ice_ybp,
                                                      lambda_F, k_PF):
    model = GeneralModel.flood_only(lambda_F=lambda_F, k_PF=k_PF,
                                    t_F=AGE_OF_EARTH - flood_ybp)
    assert model.forward_age(flood_ybp) == pytest.approx(FLOOD_SECULAR, rel=1e-6)
    assert model.forward_age(ice_ybp) == pytest.approx(ICE_AGE_SECULAR, rel=1e-6)


# Fixed-k_PF solve: k_PF specified, lambda_F solved so the Flood pair is exact.
# (flood_ybp, k_PF, solved_lambda_F)
FIXED_KF_CALIBRATION_PINS = [
    (5324, 0.0097, 5197236.175992864),
    (4374, 0.0124, 6626182.116554722),
]


@pytest.mark.parametrize("flood_ybp, k_PF, lambda_F", FIXED_KF_CALIBRATION_PINS)
def test_fixed_kf_calibration_solutions_honor_flood_date(flood_ybp, k_PF,
                                                         lambda_F):
    model = GeneralModel.flood_only(lambda_F=lambda_F, k_PF=k_PF,
                                    t_F=AGE_OF_EARTH - flood_ybp)
    assert model.forward_age(flood_ybp) == pytest.approx(FLOOD_SECULAR, rel=1e-6)


# ----------------------------------------------------------------------------
# Analytic cross-check of the flood-only limit
#
# In the flood-only limit the piecewise integral has a closed form, written out
# here independently of the package so that it validates GeneralModel rather
# than restating it.  Three regions contribute, with T = present, the Flood
# spanning [t_F, t_F2], formation time t_f = T - true_age, and each limit
# clipped to the region it belongs to:
#
#   pre-Flood   (rate 1)          : the part of [t_f, T] below t_F
#   in-Flood    (relaxes at k_F)  : (lambda_F - 1)/k_F * (e^-k_F(lo-t_F)
#                                                         - e^-k_F(hi-t_F))
#                                   + (hi - lo)
#   post-Flood  (relaxes at k_PF) : the same shape from lambda_F2 at t_F2,
#                                   where lambda_F2 = (lambda_F - 1) e^-k_F n + 1
#
# The k_F -> 0 branch is written separately: the in-Flood term then reduces to
# lambda_F * (hi - lo), the constant-rate Flood.
# ----------------------------------------------------------------------------

def analytic_flood_only_secular_age(true_age, lambda_F, k_PF, t_F, k_F=0.0,
                                    t_F2=None, lambda_bg=1.0,
                                    present_time=AGE_OF_EARTH):
    if t_F2 is None:
        t_F2 = t_F + 1.0
    n = t_F2 - t_F
    t_f = present_time - true_age
    total = 0.0

    # Pre-Flood: rate is background.
    total += max(0.0, min(present_time, t_F) - t_f)

    # In-Flood.
    lo, hi = max(t_f, t_F), min(present_time, t_F2)
    if hi > lo:
        if k_F == 0.0:
            total += lambda_F * (hi - lo)
        else:
            total += ((lambda_F - lambda_bg) / k_F
                      * (np.exp(-k_F * (lo - t_F)) - np.exp(-k_F * (hi - t_F)))
                      + (hi - lo))

    # Post-Flood, starting from whatever the in-Flood decay reached.
    lambda_F2 = (lambda_F - lambda_bg) * np.exp(-k_F * n) + lambda_bg
    lo = max(t_f, t_F2)
    if present_time > lo:
        total += ((lambda_F2 - lambda_bg) / k_PF
                  * (np.exp(-k_PF * (lo - t_F2))
                     - np.exp(-k_PF * (present_time - t_F2)))
                  + (present_time - lo))
    return total


@pytest.mark.parametrize("lambda_F, k_PF, t_F", [
    (1e5, 8.04e-3, 1656),
    (POSTERIOR_LAMBDA_F, POSTERIOR_K_F, 1656),
    (5365205.470625984, 0.009917296248264706, 732),
])
@pytest.mark.parametrize("true_age", [50, 1000, 3000, 4400, 5500, AGE_OF_EARTH])
@pytest.mark.parametrize("k_F", [0.0, 0.75, 4.0])
def test_flood_only_matches_analytic_solution(lambda_F, k_PF, t_F, true_age,
                                              k_F):
    model = GeneralModel.flood_only(lambda_F=lambda_F, k_PF=k_PF, t_F=t_F,
                                    k_F=k_F)
    expected = analytic_flood_only_secular_age(true_age, lambda_F, k_PF, t_F,
                                               k_F=k_F)
    # compute_integral evaluates this integral in closed form rather than by
    # quadrature, so it should agree with the independent analytic expression
    # above to near machine precision.  The old 2e-3 tolerance existed only to
    # accommodate quad's misplacement of the Flood spike.
    assert model.forward_age(true_age) == pytest.approx(expected, rel=1e-12)


# ----------------------------------------------------------------------------
# Fossil ranges: the tables in fossil_series_plan.md §2.4, §2.5, §2.7 and §2.8
# ----------------------------------------------------------------------------
#
# These are the numbers the fossil-range feature asserts.  They come from the
# bundled PBDB datasets (`web/data/*-pbdb.json`, each rebuilt from a committed
# snapshot, so they cannot drift) mapped through the web app's presets: 541 Ma
# at the Flood's onset, a post-Flood boundary at its end, 12 ka at the end of
# the Ice Age, Masoretic.
#
# The Proboscidea in-Flood counts differ from the plan's first draft, which
# counted a FAD lying exactly on the Flood's end as inside it whenever the
# root finder happened to land on its old side.  card.ranges puts such a FAD
# after the Flood, deterministically, and `on_end` pins how many there are.

PBDB = Path(__file__).resolve().parent.parent / "web" / "data"
MASORETIC = Chronology()
PRESET_BOUNDARIES = {          # web/presets/presets.json, post_flood_boundaries
    "pt": 251.902e6, "kpg": 66e6, "pe": 56e6, "eo": 33.9e6,
    "om": 23.03e6, "mp": 5.333e6, "nq": 2.58e6,
}


@lru_cache(maxsize=None)
def preset_model(boundary):
    return solve_flood_rate(
        pre_flood_secular_age=541e6,
        post_flood_secular_age=PRESET_BOUNDARIES[boundary],
        ice_age_secular_age=12000.0,
        chronology=MASORETIC).model


@lru_cache(maxsize=None)
def bundled(name):
    return load_dataset(PBDB / f"{name}-pbdb.json")


@lru_cache(maxsize=None)
def mapped(name, boundary, policy):
    return map_intervals(preset_model(boundary), MASORETIC,
                         bundled(name).intervals, policy)


def per_window_year(rows, window):
    """§2.5's aggregate: ranges / window length.  Flat, and that is the point."""
    oldest, youngest = window.true_age_span
    return sum(r.in_range for r in rows) / (oldest - youngest)


def peak_post_flood_rate(rows):
    return max(b.origination_rate for b in rate_bins(rows, MASORETIC)
               if b.phase == "post_flood")


# boundary: (oldest FAD, BP; FADs inside the Flood; FADs exactly on its end;
#            ranges per window-year)
PROBOSCIDEA_MAXIMUM = {
    "pt": (4137.24, 0, 0, 0.052),
    "kpg": (4376.50, 0, 0, 0.050),
    "pe": (4399.49, 1, 3, 0.049),
    "eo": (4399.71, 16, 2, 0.049),
    "om": (4399.76, 57, 0, 0.049),
    "mp": (4399.82, 132, 15, 0.049),
    "nq": (4399.84, 169, 35, 0.049),
}


@pytest.mark.parametrize("boundary", PROBOSCIDEA_MAXIMUM)
def test_proboscidea_is_relocated_not_stretched(boundary):
    oldest, in_flood, on_end, rate = PROBOSCIDEA_MAXIMUM[boundary]
    rows = mapped("proboscidea", boundary, "maximum")
    window = window_for(rows, MASORETIC)
    assert max(r.fad_true_age for r in rows) == pytest.approx(oldest, abs=5e-3)
    assert window.in_flood == in_flood
    assert window.post_flood == 217 - in_flood
    assert sum(r.fad_true_age == MASORETIC.flood_end_age
               for r in rows) == on_end
    assert round(per_window_year(rows, window), 3) == rate


def test_proboscidea_at_kpg_is_binned_after_the_flood():
    rows = mapped("proboscidea", "kpg", "maximum")
    post = [b for b in rate_bins(rows, MASORETIC) if b.phase == "post_flood"]
    assert [b.originations for b in post] == [0, 0, 12, 120, 79, 6, 0]
    peak = max(post, key=lambda b: b.origination_rate)
    assert (peak.lo, peak.hi) == (100.0, 500.0)
    assert peak.origination_rate == pytest.approx(0.300)
    window = window_for(rows, MASORETIC)
    assert window.layout == "post_flood"
    assert window.post_flood_scale == "log"
    assert window.post_flood_years == (pytest.approx(22.50, abs=5e-3), 4399.0)


# boundary: (FADs inside the Flood, peak post-Flood origination rate per year)
TESTUDINES_MIDPOINT = {
    "pt": (0, 1.758),
    "kpg": (346, 3.667),
    "pe": (414, 1.956),
    "eo": (609, 0.778),
    "om": (673, 0.700),
    "mp": (885, 0.500),
    "nq": (950, 0.133),
}


@pytest.mark.parametrize("boundary", TESTUDINES_MIDPOINT)
def test_testudines_aggregate_is_flat_while_its_distribution_moves(boundary):
    in_flood, peak = TESTUDINES_MIDPOINT[boundary]
    rows = mapped("testudines", boundary, "midpoint")
    window = window_for(rows, MASORETIC)
    assert window.in_flood == in_flood
    assert round(per_window_year(rows, window), 3) == 0.240
    assert peak_post_flood_rate(rows) == pytest.approx(peak, abs=5e-4)
    assert window.layout == ("post_flood" if in_flood == 0 else "split")


def test_testudines_in_flood_fads_at_kpg():
    rows = mapped("testudines", "kpg", "midpoint")
    days = [days_after_onset(r.fad_true_age, MASORETIC) for r in rows
            if r.fad_true_age > MASORETIC.flood_end_age]
    assert len(days) == 346
    assert (min(days), median(days), max(days)) == (
        pytest.approx(37, abs=0.5), pytest.approx(120, abs=0.5),
        pytest.approx(237, abs=0.5))


# boundary: (FADs inside the Flood, LADs inside it, layout)
AMMONOIDEA_MIDPOINT = {
    "pt": (715, 697, "split"),
    "kpg": (2836, 2833, "split"),
    "pe": (2836, 2836, "flood"),
    "eo": (2836, 2836, "flood"),
    "om": (2836, 2836, "flood"),
    "mp": (2836, 2836, "flood"),
    "nq": (2836, 2836, "flood"),
}


@pytest.mark.parametrize("boundary", AMMONOIDEA_MIDPOINT)
def test_ammonoidea_lives_and_dies_inside_the_flood(boundary):
    in_flood, lads_inside, layout = AMMONOIDEA_MIDPOINT[boundary]
    rows = mapped("ammonoidea", boundary, "midpoint")
    window = window_for(rows, MASORETIC)
    assert window.in_flood == in_flood
    assert sum(r.lad_true_age >= MASORETIC.flood_end_age
               for r in rows) == lads_inside
    assert window.layout == layout


def test_ammonoidea_at_kpg_in_doubling_day_bins():
    rows = mapped("ammonoidea", "kpg", "midpoint")
    flood = [b for b in rate_bins(rows, MASORETIC) if b.phase == "flood"]
    #                      0-1 1-3 3-7 7-14 14-30 30-60 60-120 120-240 240-
    assert [b.originations for b in flood] == [0, 0, 0, 38, 500, 1313, 933,
                                               52, 0]
    assert [b.extinctions for b in flood] == [0, 0, 0, 21, 454, 1314, 911,
                                              133, 0]
    assert not any(b.turnover_resolved for b in flood if b.originations)
    assert flood[5].origination_rate == pytest.approx(43.77, abs=5e-3)

    first_fad = max(r.fad_true_age for r in rows)
    last_lad = min(r.lad_true_age for r in rows)
    assert days_after_onset(first_fad, MASORETIC) == pytest.approx(11.75,
                                                                   abs=5e-3)
    assert years_after_flood(last_lad, MASORETIC) == pytest.approx(16.40,
                                                                   abs=5e-3)


# ----------------------------------------------------------------------------
# Gridded occurrences: the tables in proboscidea_migration_plan.md §2.3, §2.5
# ----------------------------------------------------------------------------
#
# The same shape of pin as the fossil ranges above, one layer down: PBDB
# occurrences with coordinates (`analysis/data/proboscidea-occs.json`, rebuilt
# from a committed snapshot so it cannot drift) gridded into 2-degree cells
# and reduced to one bracketed first appearance per (taxon, cell).
#
# Nothing here maps through a model.  These are the counts that depend only on
# the grid and the aggregation, so that a model change cannot move them and a
# PBDB refresh or a filter change obviously does.  §2.7's cline and §2.5's
# distinct *instants*, which do need a calibration, are pinned beside the
# arrival tables.

OCCURRENCES = Path(__file__).resolve().parent.parent / "analysis" / "data"


@lru_cache(maxsize=None)
def occurrence_dataset():
    return load_occurrences(OCCURRENCES / "proboscidea-occs.json")


@lru_cache(maxsize=None)
def cell_intervals(degrees=2.0, label=None):
    return intervals_for_cells(occurrence_dataset(), degrees=degrees,
                               label=label)


def test_proboscidea_grid_counts():
    """§2.3, pool B: the grid the artifact is built on."""
    data = occurrence_dataset()
    assert len(data.occurrences) == 2538
    assert len(data.taxa) == 203
    assert data.labels == ("AFR", "ASI", "EUR", "NOA", "SOA")
    assert len(data.cells()) == 513
    assert len(cell_intervals()) == 1082


def test_proboscidea_cells_are_thin_and_that_is_the_first_caveat():
    """§2.3 and §7: 194 of 513 cells rest on a single occurrence, 680 of the
    1,082 (taxon, cell) pairs do, and 95 of 203 species never leave one cell
    -- so half the data cannot show movement at all.  South America displaces
    Mammuthus columbi from second place with Notiomastodon platensis, which
    is the whole South American record in one taxon."""
    data = occurrence_dataset()
    per_cell = Counter(o.cell(2.0) for o in data.occurrences)
    assert sum(1 for n in per_cell.values() if n == 1) == 194
    assert median(sorted(per_cell.values())) == 2.0
    assert max(per_cell.values()) == 173
    intervals = cell_intervals()
    assert sum(i.occurrences == 1 for i in intervals) == 680
    cells_per_taxon = Counter(i.group for i in intervals)
    assert sum(1 for n in cells_per_taxon.values() if n == 1) == 95
    assert sum(1 for n in cells_per_taxon.values() if 2 <= n <= 4) == 66
    assert sum(1 for n in cells_per_taxon.values() if n >= 5) == 42
    assert cells_per_taxon.most_common(2) == [
        ("Mammut americanum", 70), ("Notiomastodon platensis", 66)]


@pytest.mark.parametrize("label, cells, pairs", [
    ("AFR", 66, 188),
    ("ASI", 124, 240),
    ("EUR", 110, 330),
    ("NOA", 144, 247),
    ("SOA", 70, 77),
])
def test_proboscidea_grid_counts_per_continent(label, cells, pairs):
    """§2.7's cell counts, which its arrival table reads."""
    intervals = cell_intervals(label=label)
    assert len({i.id.split("@")[1] for i in intervals}) == cells
    assert len(intervals) == pairs


def test_one_cell_straddles_the_asia_europe_line():
    """Adding Europe broke the partition the three-continent dataset had: the
    per-continent cell counts now sum to 444 over 443 distinct cells, because
    PBDB's ASI/EUR boundary runs through the Dardanelles and one 2-degree
    cell holds occurrences filed under both.  Worth a pin rather than a
    tolerance: it is the only such cell, and if a refresh makes it two the
    per-continent tables stop adding up and someone should know why."""
    data = occurrence_dataset()
    assert 66 + 124 + 110 + 144 + 70 == 514
    assert len(data.cells()) == 513

    shared = defaultdict(set)
    for occurrence in data.occurrences:
        shared[occurrence.cell(2.0)].add(occurrence.label)
    straddling = {cell: sorted(labels) for cell, labels in shared.items()
                  if len(labels) > 1}
    assert len(straddling) == 1
    (cell, labels), = straddling.items()
    assert (cell.lat, cell.lng) == (40.0, 26.0)      # the Dardanelles
    assert labels == ["ASI", "EUR"]


def test_proboscidea_has_only_91_distinct_first_appearances():
    """§2.5, the finding that constrains the deliverable most, in the one form
    that needs no calibration: the 1,082 pairs carry 91 distinct midpoint
    FADs, the two largest shared by 153 and 140 pairs, because those
    occurrences share a PBDB stratigraphic bin.  A map that animated smoothly
    would be asserting resolution this data does not have.  Each continent
    added rows faster than instants -- Europe 330 pairs for 21 instants,
    South America 77 for 4 -- so widening the scope made this worse, not
    better."""
    fads = Counter(round(i.range_for("midpoint")[0], 3)
                   for i in cell_intervals())
    assert len(fads) == 91
    assert [n for _, n in fads.most_common(2)] == [153, 140]
    assert sum(n for n in fads.values() if n >= 5) == 984


def test_proboscidea_brackets_are_wide_in_secular_years_too():
    """§2.6 before the compression.  Not one of the 2,538 occurrences is a
    point -- the narrowest bracket is 11.7 kyr -- and aggregating them widens
    rather than narrows the result, because a pair's FAD bracket spans its
    oldest occurrence's whole bin."""
    data = occurrence_dataset()
    occurrence_widths = sorted(o.early - o.late for o in data.occurrences)
    assert min(occurrence_widths) == pytest.approx(11700.0)
    assert median(occurrence_widths) == pytest.approx(1.733e6, rel=1e-3)
    assert max(occurrence_widths) == pytest.approx(23.0283e6, rel=1e-3)
    widths = sorted(i.fad_early - i.fad_late for i in cell_intervals())
    assert median(widths) == pytest.approx(2.451e6, rel=1e-4)
    assert max(widths) == pytest.approx(20.46e6, rel=1e-4)


def test_regridding_needs_no_refetch():
    """§3.1: the cell size is declared intent, not baked into the data, so
    asking the resolution question is a re-grid and not a re-fetch."""
    assert len(cell_intervals(degrees=1.0)) == 1275
    assert len(cell_intervals(degrees=2.0)) == 1082
    assert len(cell_intervals(degrees=5.0)) == 787
    assert len(cell_intervals(degrees=10.0)) == 587
    data = occurrence_dataset()
    assert [len(data.cells(degrees=d)) for d in (1.0, 2.0, 5.0, 10.0)] == [
        739, 513, 262, 131]


# ----------------------------------------------------------------------------
# Arrivals: the tables in proboscidea_migration_plan.md §2.4, §2.5, §2.6, §2.7
# ----------------------------------------------------------------------------
#
# The same occurrences, now mapped through a calibration.  These are the
# numbers the artifact reports, so a model change must either leave them alone
# or be re-pinned in the same commit.


@lru_cache(maxsize=None)
def arrivals(boundary, policy="midpoint"):
    return map_arrivals(preset_model(boundary), MASORETIC,
                        occurrence_dataset(), policy)


# boundary: (layout, arrivals inside the Flood, arrivals after it)
PROBOSCIDEA_ARRIVALS = {
    "kpg": ("post_flood", 0, 1082),
    "nq": ("split", 540, 542),
}


@pytest.mark.parametrize("boundary", PROBOSCIDEA_ARRIVALS)
def test_the_calibration_relocates_the_record_into_or_out_of_the_flood(
        boundary):
    """§2.4, the plan's single most important design consequence.  At K/Pg
    every arrival is post-Flood and the artifact is a migration map; at N/Q
    53% of them are inside the Flood year, where "arrived in this cell" is a
    burial event and the same map means something else."""
    layout, in_flood, post_flood = PROBOSCIDEA_ARRIVALS[boundary]
    rows = [a.arrival for a in arrivals(boundary)]
    window = window_for(rows, MASORETIC)
    assert window.layout == layout
    assert window.in_flood == in_flood
    assert window.post_flood == post_flood
    assert window.out_of_range == 0


def test_the_kpg_window_runs_from_year_28_to_year_2050():
    """§2.4: a 2,021-year axis whose oldest arrival is 28 years after the
    Flood's end -- and that oldest arrival is why Africa is in scope."""
    rows = [a.arrival for a in arrivals("kpg")]
    window = window_for(rows, MASORETIC)
    first, last = window.post_flood_years
    assert first == pytest.approx(28.27, abs=5e-3)
    assert last == pytest.approx(2049.63, abs=5e-3)
    assert last - first == pytest.approx(2021.36, abs=1e-2)
    oldest = max(arrivals("kpg"), key=lambda a: a.true_age)
    assert oldest.taxon == "Eritherium azzouzorum"
    assert oldest.label == "AFR"
    assert oldest.true_age == pytest.approx(4370.73, abs=5e-3)


def test_the_nq_panel_needs_a_split_axis():
    """§2.4: data on both sides of the Flood's end, which no single axis
    serves -- days 60.5 to 365.25 inside it, then years 0 to 2,158.8."""
    rows = [a.arrival for a in arrivals("nq")]
    window = window_for(rows, MASORETIC)
    assert window.flood_days[0] == pytest.approx(60.54, abs=5e-3)
    assert window.flood_days[1] == pytest.approx(365.25, abs=5e-3)
    assert window.post_flood_years[0] == pytest.approx(0.0, abs=5e-3)
    assert window.post_flood_years[1] == pytest.approx(2158.83, abs=5e-3)


@pytest.mark.parametrize("boundary", ["kpg", "nq"])
def test_there_are_81_arrival_instants_whatever_the_calibration(boundary):
    """§2.5.  The frame count is a property of the data, not of the model:
    the mapping is monotone, so distinct secular values stay distinct and tied
    ones stay tied, and K/Pg and N/Q give the same 81.  This is why the map
    steps rather than animates."""
    frames = cell_frames(arrivals(boundary))
    assert len(frames) == 81
    assert frames[-1].occupied == 513
    assert sum(len(f.entered) for f in frames) == 513
    ages = [f.true_age for f in frames]
    assert ages == sorted(ages, reverse=True)


@pytest.mark.parametrize("boundary", ["kpg", "nq"])
def test_two_steps_light_up_a_third_of_the_map_at_once(boundary):
    """§2.5's point, in the two forms it takes.  The 1,082 pairs carry 91
    distinct instants and the two largest ties hold 153 and 140 of them; of
    those 91 instants, 81 are some cell's first occupation, and the two
    largest of *those* light up 94 and 85 of the 513 cells.  Either way the
    structure comes from PBDB's stratigraphic binning, not from the record
    resolving a wave front."""
    rows = arrivals(boundary)
    pair_instants = Counter(a.true_age for a in rows)
    assert len(pair_instants) == 91
    assert [n for _, n in pair_instants.most_common(3)] == [153, 140, 62]

    frames = cell_frames(rows)
    assert sorted((len(f.entered) for f in frames), reverse=True)[:3] == [
        94, 85, 23]
    assert sorted((f.ties for f in frames), reverse=True)[:3] == [153, 140, 62]

    # The ten instants that are no cell's first occupation carry 20 pairs:
    # a cell already occupied receiving another taxon.
    assert len(pair_instants) - len(frames) == 10
    assert sum(pair_instants.values()) - sum(f.ties for f in frames) == 20


def test_a_single_arrival_is_dated_to_a_fifth_of_the_axis():
    """§2.6: the median bracket is 251 young-earth years on a 2,021-year
    window, so every marker has to carry it or the map overstates itself.
    Europe narrows the median -- its record is better dated than Africa's --
    but leaves the tail where it was."""
    widths = sorted(a.bracket_width for a in arrivals("kpg")
                    if a.bracket_width is not None)
    assert len(widths) == 1082
    assert median(widths) == pytest.approx(251.31, abs=5e-3)
    assert widths[int(0.9 * len(widths))] == pytest.approx(1174.32, abs=5e-3)
    assert max(widths) == pytest.approx(3723.75, abs=5e-3)


# label: (cells, earliest BP, median BP)
PROBOSCIDEA_CLINE = {
    "AFR": (66, 4370.7, 3825.5),
    "ASI": (124, 4238.9, 3761.4),
    "EUR": (110, 4145.2, 3919.2),
    "NOA": (144, 4089.1, 3580.1),
    "SOA": (70, 4057.6, 3580.1),
}


def test_the_cline_runs_africa_asia_europe_north_then_south_america():
    """§2.7, the artifact's headline result.  Europe and then South America
    were added on 2026-12-08, and each slotted in where biogeography puts it:
    Europe between Asia and North America, South America last, which is the
    Great American Biotic Interchange.  The leading edge reaches Asia 131.8
    years after Africa, Europe 93.7 after Asia, North America 56.1 after
    Europe and South America 31.5 after that -- 313.1 end to end.

    The *median* column is no longer monotone, and that is the point of
    reporting the leading edge instead: Europe's median cell (3,919.2) is the
    oldest of the four, older than Asia's (3,761.4), because Europe's
    occupied cells are dense and uniformly well dated rather than spread
    across the whole window."""
    regions = first_arrival_by_label(arrivals("kpg"))
    assert [r.label for r in regions] == ["AFR", "ASI", "EUR", "NOA", "SOA"]
    for region in regions:
        cells, earliest, middle = PROBOSCIDEA_CLINE[region.label]
        assert region.cells == cells
        assert region.earliest == pytest.approx(earliest, abs=0.05)
        assert region.middle == pytest.approx(middle, abs=0.05)
        assert region.out_of_range == 0

    edges = [r.earliest for r in regions]
    gaps = [edges[i] - edges[i + 1] for i in range(4)]
    assert gaps == [pytest.approx(131.8, abs=0.1),
                    pytest.approx(93.7, abs=0.1),
                    pytest.approx(56.1, abs=0.1),
                    pytest.approx(31.5, abs=0.1)]
    assert edges[0] - edges[4] == pytest.approx(313.1, abs=0.1)

    medians = [r.middle for r in regions]
    assert medians != sorted(medians, reverse=True)


def test_eleven_of_the_twelve_earliest_cells_are_african():
    """§2.7.  The twelfth is Oman, which is the whole of Asia's leading edge,
    so the Africa-to-Asia step is in its earliest instance a crossing into
    Arabia rather than a dispersal into Asia proper."""
    earliest = sorted(arrivals("kpg"), key=lambda a: -a.true_age)
    by_cell = {}
    for arrival in earliest:
        by_cell.setdefault(arrival.cell, arrival)
    top = list(by_cell.values())[:12]
    assert sum(a.label == "AFR" for a in top) == 11
    asian = [a for a in top if a.label == "ASI"]
    assert [a.taxon for a in asian] == ["Omanitherium dhofarensis"]
    assert asian[0].true_age == pytest.approx(4238.9, abs=0.05)


def test_the_cline_direction_survives_the_maximum_policy():
    """§2.7 claims the direction is robust and the magnitude is not.  The
    policy is the other knob the plan leaves open (§8.4), so check it here
    rather than only across the filter pools, which are not in this repo."""
    for policy in ("midpoint", "maximum"):
        regions = first_arrival_by_label(arrivals("kpg", policy))
        assert [r.label for r in regions] == ["AFR", "ASI", "EUR", "NOA",
                                              "SOA"]


def test_the_arrival_rate_peaks_at_384_cells_a_year():
    """§2.4's bin set in use.  The peak is one 50-year bin holding 192 pairs
    that share a stratigraphic bin, which is §7's point about what a rate
    curve built on tied data is measuring.  Every continent added so far
    raises this peak without moving it -- the same 800-850 bin each time,
    which is itself the evidence that the bin is PBDB's and not the
    record's."""
    bins = arrival_bins(arrivals("kpg"), MASORETIC)
    assert sum(b.originations for b in bins) == 1082
    peak = max(bins, key=lambda b: b.origination_rate)
    assert peak.phase == "post_flood"
    assert (peak.lo, peak.hi) == (800.0, 850.0)
    assert peak.originations == 192
    assert peak.origination_rate == pytest.approx(3.84, abs=5e-3)
    assert sum(1 for b in bins if b.originations) == 26


# --------------------------------------------------------------------------
# Sauropodomorph dispersal (sauropodomorph_dispersal_plan.md section 2.4-2.5)
#
# These are the numbers the third artifact exists to show, pinned before any
# drawing code was written.  The last one is the artifact's actual result and
# the reason it is built as a null: the order in which continents begin to
# receive burials is not resolved by the data that produced it.
# --------------------------------------------------------------------------

def _sauropodomorph_panel(chronology_key, boundary):
    import json
    from pathlib import Path
    from card.calibrate import solve_flood_rate
    from card.chronology import Chronology
    from card.grid import (cell_frames, first_arrival_by_label,
                           load_occurrences, map_arrivals)

    root = Path(__file__).resolve().parents[1]
    presets = json.loads((root / "web" / "presets" / "presets.json").read_text())
    dataset = load_occurrences(root / "analysis" / "data"
                               / "sauropodomorpha-occs.json")
    spec = presets["chronologies"][chronology_key]
    chronology = Chronology(
        age_of_earth=float(spec["age_of_earth"]),
        flood_start_date=float(spec["flood_start_date"]),
        flood_end_date=float(spec["flood_end_date"]),
        ice_age_end_date=float(spec["ice_age_end_date"]))
    anchors = presets["calibration"]
    model = solve_flood_rate(
        pre_flood_secular_age=float(anchors["flood_start"]["secular_age"]),
        post_flood_secular_age=float(
            presets["post_flood_boundaries"][boundary]["secular_age"]),
        ice_age_secular_age=float(anchors["ice_age_end"]["secular_age"]),
        chronology=chronology).model
    arrivals = map_arrivals(model, chronology, dataset)
    return (chronology, arrivals, cell_frames(arrivals),
            first_arrival_by_label(arrivals))


def test_sauropodomorph_grid_shape():
    _, arrivals, frames, _ = _sauropodomorph_panel("masoretic", "kpg")
    assert len(arrivals) == 877
    assert len({(a.cell.lat, a.cell.lng) for a in arrivals}) == 340
    assert len(frames) == 85


@pytest.mark.parametrize("chronology_key, boundary, first, last", [
    ("masoretic", "kpg", 37.88, 191.62),
    ("masoretic", "nq", 21.51, 55.51),
    ("septuagint", "kpg", 40.32, 203.63),
    ("septuagint", "nq", 22.44, 57.91),
])
def test_every_sauropodomorph_pair_is_inside_the_flood_year(
        chronology_key, boundary, first, last):
    """The constraint the clade was chosen to satisfy: both contacts place
    the whole record inside the Flood, so a dispersal question can be asked
    of the Flood year itself."""
    from card.ranges import days_after_onset

    chronology, arrivals, _, _ = _sauropodomorph_panel(chronology_key, boundary)
    assert all(a.true_age is not None for a in arrivals)
    assert all(a.true_age >= chronology.flood_end_age for a in arrivals)
    days = [days_after_onset(a.true_age, chronology) for a in arrivals]
    assert min(days) == pytest.approx(first, abs=0.01)
    assert max(days) == pytest.approx(last, abs=0.01)


def test_the_continents_enter_in_this_order():
    """Africa, Europe and South America are tied exactly, because their
    earliest pairs share one PaleobioDB stratigraphic bin.  That is what a
    record looks like when every continent's section starts at the same
    stratigraphic level."""
    from card.ranges import days_after_onset

    chronology, _, _, regions = _sauropodomorph_panel("masoretic", "kpg")
    order = [(r.label, round(days_after_onset(r.earliest, chronology), 2))
             for r in sorted(regions, key=lambda r: r.earliest, reverse=True)]
    assert order == [
        ("AFR", 37.88), ("EUR", 37.88), ("SOA", 37.88),
        ("NOA", 40.08), ("ASI", 43.86),
        ("AUS", 43.86), ("ATA", 50.68), ("IOC", 59.17),
    ]


@pytest.mark.parametrize("boundary, spread, bracket", [
    ("kpg", 5.97, 5.49),
    ("nq", 2.99, 2.12),
])
def test_the_dispersal_signal_is_the_size_of_its_own_uncertainty(
        boundary, spread, bracket):
    """**The artifact's result.**  Across the five continents with 20 or more
    cells, the leading edges span about as long as the median pair's dating
    bracket.  The order the continents enter is not resolved by the data that
    produced it, and the page is built to say so rather than to animate a
    front sweeping across the map.

    If a future change makes this ratio comfortably exceed 1, that is a real
    finding and the page's framing has to change with it."""
    import statistics

    from card.ranges import days_after_onset

    chronology, arrivals, _, regions = _sauropodomorph_panel("masoretic", boundary)
    widths = [a.bracket_width * 365.25 for a in arrivals
              if a.bracket_width is not None]
    edges = [days_after_onset(r.earliest, chronology)
             for r in regions if r.cells >= 20]
    assert len(edges) == 5
    assert max(edges) - min(edges) == pytest.approx(spread, abs=0.01)
    assert statistics.median(widths) == pytest.approx(bracket, abs=0.01)
    assert (max(edges) - min(edges)) / statistics.median(widths) < 1.5
