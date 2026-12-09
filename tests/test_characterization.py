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

from collections import Counter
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
from card.grid import intervals_for_cells, load_occurrences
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
    assert len(data.occurrences) == 1657
    assert len(data.taxa) == 178
    assert data.labels == ("AFR", "ASI", "NOA")
    assert len(data.cells()) == 334
    assert len(cell_intervals()) == 675


def test_proboscidea_cells_are_thin_and_that_is_the_first_caveat():
    """§2.3 and §7: 138 of 334 cells rest on a single occurrence, 458 of the
    675 (taxon, cell) pairs do, and 85 of 178 species never leave one cell --
    so half the data cannot show movement at all, and the widest-ranging
    species are the two late-Pleistocene North American ones."""
    data = occurrence_dataset()
    per_cell = Counter(o.cell(2.0) for o in data.occurrences)
    assert sum(1 for n in per_cell.values() if n == 1) == 138
    assert median(sorted(per_cell.values())) == 2.0
    assert max(per_cell.values()) == 173
    intervals = cell_intervals()
    assert sum(i.occurrences == 1 for i in intervals) == 458
    cells_per_taxon = Counter(i.group for i in intervals)
    assert sum(1 for n in cells_per_taxon.values() if n == 1) == 85
    assert sum(1 for n in cells_per_taxon.values() if 2 <= n <= 4) == 62
    assert sum(1 for n in cells_per_taxon.values() if n >= 5) == 31
    assert cells_per_taxon.most_common(2) == [
        ("Mammut americanum", 70), ("Mammuthus columbi", 66)]


@pytest.mark.parametrize("label, cells, pairs", [
    ("AFR", 66, 188),
    ("ASI", 124, 240),
    ("NOA", 144, 247),
])
def test_proboscidea_grid_counts_per_continent(label, cells, pairs):
    """§2.7's cell counts, which its arrival table reads. They partition the
    334 cells exactly: no cell holds occurrences from two continents."""
    intervals = cell_intervals(label=label)
    assert len({i.id.split("@")[1] for i in intervals}) == cells
    assert len(intervals) == pairs


def test_the_continents_partition_the_cells():
    assert 66 + 124 + 144 == len(occurrence_dataset().cells())


def test_proboscidea_has_only_66_distinct_first_appearances():
    """§2.5, the finding that constrains the deliverable most, in the one form
    that needs no calibration: the 675 pairs carry 66 distinct midpoint FADs,
    the two largest shared by 106 and 102 pairs, because those occurrences
    share a PBDB stratigraphic bin.  A map that animated smoothly would be
    asserting resolution this data does not have."""
    fads = Counter(round(i.range_for("midpoint")[0], 3)
                   for i in cell_intervals())
    assert len(fads) == 66
    assert [n for _, n in fads.most_common(2)] == [106, 102]
    assert sum(n for n in fads.values() if n >= 5) == 612


def test_proboscidea_brackets_are_wide_in_secular_years_too():
    """§2.6 before the compression.  Not one of the 1,657 occurrences is a
    point -- the narrowest bracket is 11.7 kyr -- and aggregating them widens
    rather than narrows the result, because a pair's FAD bracket spans its
    oldest occurrence's whole bin."""
    data = occurrence_dataset()
    occurrence_widths = sorted(o.early - o.late for o in data.occurrences)
    assert min(occurrence_widths) == pytest.approx(11700.0)
    assert median(occurrence_widths) == pytest.approx(1.02e6, rel=1e-3)
    assert max(occurrence_widths) == pytest.approx(23.0283e6, rel=1e-3)
    widths = sorted(i.fad_early - i.fad_late for i in cell_intervals())
    assert median(widths) == pytest.approx(2.5683e6, rel=1e-4)
    assert max(widths) == pytest.approx(20.46e6, rel=1e-4)


def test_regridding_needs_no_refetch():
    """§3.1: the cell size is declared intent, not baked into the data, so
    asking the resolution question is a re-grid and not a re-fetch."""
    assert len(cell_intervals(degrees=1.0)) == 777
    assert len(cell_intervals(degrees=2.0)) == 675
    assert len(cell_intervals(degrees=5.0)) == 541
    assert len(cell_intervals(degrees=10.0)) == 434
    data = occurrence_dataset()
    assert [len(data.cells(degrees=d)) for d in (1.0, 2.0, 5.0, 10.0)] == [
        454, 334, 196, 106]
