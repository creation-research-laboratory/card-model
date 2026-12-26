"""
Tests for weighted least-squares calibration over any number of matched pairs.

The anchor for everything here is that least squares is a *generalization* of
the exact solves, not a rival to them: with as many pairs as free parameters
its minimum is chi^2 = 0 and it must land on the same answer
`solve_flood_only`/`solve_flood_rate` give.  Past that, the tests check the
things only a fit can do — more pairs than unknowns, pairs where the exact
solves cannot reach — against synthetic pairs generated from a known model, so
the right answer is known exactly rather than eyeballed.
"""

import math

import numpy as np
import pytest

from card import (
    DEFAULT_CHRONOLOGY,
    CalibrationResult,
    Chronology,
    Constraint,
    GeneralModel,
    GeneralModelParams,
    LeastSquaresResult,
    fit_least_squares,
    flood_only_fixed_params,
    solve_flood_only,
    solve_flood_rate,
)

C = DEFAULT_CHRONOLOGY
PRESENT = C.present_date

#: The shipped three-pair constraints, with the run config's uncertainties.
THREE_PAIRS = [
    (C.flood_start_age, 540e6, 1e7, "Precambrian-Cambrian"),
    (C.flood_end_age, 66e6, 1e5, "K/Pg"),
    (C.ice_age_end_age, 11500.0, 30.0, "Ice Age end"),
]

#: A known flood-only model to generate synthetic pairs from.
TRUTH = GeneralModel(GeneralModelParams(
    lambda_c=1.0, lambda_F=3.0e9, lambda_bg=1.0, k_c=0.0, k_F=8.0,
    k_PF=6.0e-3, t_c=1.0, t_F=C.flood_start_date, t_F2=C.flood_end_date))

#: AGEs spread across the Flood and the relaxation after it.
SYNTHETIC_AGES = (C.flood_start_age, C.flood_end_age, 4350.0, 4200.0,
                  3800.0, 3000.0, C.ice_age_end_age, 1500.0)


def synthetic_pairs(ages=SYNTHETIC_AGES, model=TRUTH, rel_sigma=0.01):
    """Pairs the TRUTH model honors exactly, with a relative uncertainty."""
    pairs = []
    for age in ages:
        secular = model.forward_age(age, PRESENT)
        pairs.append((age, secular, rel_sigma * secular))
    return pairs


def theta_of(model):
    """Flood-only free parameters, in sampling space."""
    p = model.params
    return np.array([math.log10(p.lambda_F), p.k_F, math.log10(p.k_PF)])


# ----------------------------------------------------------------------------
# Agreement with the exact solves
# ----------------------------------------------------------------------------

def test_three_pairs_reproduce_the_exact_three_pair_solve():
    """Three pairs, three unknowns: chi^2 = 0 at the exact solution."""
    fit = fit_least_squares(THREE_PAIRS)
    exact = solve_flood_rate(540e6, 66e6, 11500.0)

    assert fit.lambda_F == pytest.approx(exact.lambda_F, rel=1e-9)
    assert fit.k_F == pytest.approx(exact.k_F, rel=1e-9)
    assert fit.k_PF == pytest.approx(exact.k_PF, rel=1e-9)
    assert fit.chi_squared < 1e-12
    assert fit.max_abs_residual < 1e-12
    assert fit.dof == 0
    assert math.isnan(fit.reduced_chi_squared)


def test_two_pairs_at_fixed_k_F_reproduce_solve_flood_only():
    """Pinning k_F leaves the two-rate problem, including its trap mode: a
    single local descent from the wrong place lands in the far minimum, and
    the multi-start has to find the real one anyway."""
    fixed = dict(flood_only_fixed_params(), k_F=0.0)
    pairs = [(C.flood_start_age, 540e6, 1e7), (C.ice_age_end_age, 11500, 30)]
    fit = fit_least_squares(pairs, fixed_params=fixed)
    exact = solve_flood_only(C.flood_start_age, 540e6,
                             C.ice_age_end_age, 11500.0)

    assert fit.free_param_names == ("lambda_F", "k_PF")
    assert fit.lambda_F == pytest.approx(exact.lambda_F, rel=1e-9)
    assert fit.k_PF == pytest.approx(exact.k_PF, rel=1e-9)
    assert fit.k_F == 0.0


def test_a_generic_third_pair_matches_the_exact_solve():
    """The third pair need not be the Ice Age; both routes must agree."""
    pairs = [(C.flood_start_age, 541e6, 1e7), (C.flood_end_age, 66e6, 1e5),
             (4300.0, 2.0e6, 2e4)]
    fit = fit_least_squares(pairs)
    exact = solve_flood_rate(541e6, 66e6, third_secular_age=2.0e6,
                             third_age=4300.0)
    assert fit.lambda_F == pytest.approx(exact.lambda_F, rel=1e-8)
    assert fit.k_F == pytest.approx(exact.k_F, rel=1e-8)
    assert fit.k_PF == pytest.approx(exact.k_PF, rel=1e-8)


def test_follows_a_non_default_chronology():
    septuagint = Chronology(age_of_earth=7500, flood_start_date=2176,
                            flood_end_date=2177, ice_age_end_date=3300)
    pairs = [(septuagint.flood_start_age, 541e6, 1e7),
             (septuagint.flood_end_age, 66e6, 1e5),
             (septuagint.ice_age_end_age, 11500.0, 30.0)]
    fit = fit_least_squares(pairs, chronology=septuagint)
    exact = solve_flood_rate(541e6, 66e6, 11500.0, chronology=septuagint)

    assert fit.model.params.t_F == septuagint.flood_start_date
    assert fit.model.params.t_F2 == septuagint.flood_end_date
    assert fit.k_F == pytest.approx(exact.k_F, rel=1e-8)


# ----------------------------------------------------------------------------
# More pairs than unknowns
# ----------------------------------------------------------------------------

def test_recovers_the_model_that_generated_many_consistent_pairs():
    """Eight pairs a known model honors exactly: the fit must find that model
    and nothing else, with chi^2 at zero despite five degrees of freedom."""
    fit = fit_least_squares(synthetic_pairs())

    assert fit.n_pairs == 8
    assert fit.dof == 5
    assert fit.chi_squared < 1e-12
    np.testing.assert_allclose(fit.theta, theta_of(TRUTH), rtol=1e-8)


def test_noisy_pairs_land_near_the_truth_with_honest_error_bars():
    """With 1% Gaussian noise the fit cannot be exact, but the truth should
    sit within a few of its reported standard errors, and chi^2 per degree of
    freedom should be of order one."""
    rng = np.random.default_rng(7)
    noisy = [(age, secular * (1 + 0.01 * rng.standard_normal()), sigma)
             for age, secular, sigma in synthetic_pairs()]
    fit = fit_least_squares(noisy)

    assert 0 < fit.chi_squared
    assert fit.reduced_chi_squared < 5
    errors = np.array([fit.std_errors[n] for n in fit.free_param_names])
    assert np.all(np.isfinite(errors)) and np.all(errors > 0)
    pulls = (np.array(fit.theta) - theta_of(TRUTH)) / errors
    assert np.all(np.abs(pulls) < 4), pulls
    assert np.diag(np.array(fit.covariance)) == pytest.approx(errors ** 2)


def test_an_inconsistent_extra_pair_is_traded_off_not_honored():
    """A fourth pair no flood-only model can meet: the fit must spread the
    misfit by the weights, so the loosest pair absorbs the most of it."""
    pairs = [row[:3] for row in THREE_PAIRS] + [(4300.0, 3.0e6, 3e6)]
    fit = fit_least_squares(pairs)

    assert fit.chi_squared > 0
    assert fit.dof == 1
    loosest = int(np.argmax(np.abs(fit.residuals)))
    assert loosest == 3
    assert len(fit.normalized_residuals) == 4
    assert fit.chi_squared == pytest.approx(
        sum(r * r for r in fit.normalized_residuals))


def test_a_long_table_of_pairs_fits_quickly():
    """Forty pairs is still milliseconds of model evaluations per start."""
    ages = np.linspace(C.flood_end_age - 1, 100.0, 38)
    pairs = synthetic_pairs((C.flood_start_age, C.flood_end_age, *ages))
    fit = fit_least_squares(pairs, n_starts=4)
    assert fit.n_pairs == 40
    np.testing.assert_allclose(fit.theta, theta_of(TRUTH), rtol=1e-7)


def test_a_third_pair_inside_the_flood_is_within_reach():
    """The exact three-pair solve needs its third pair after the Flood; least
    squares does not, and with three pairs it is still an exact fit."""
    pairs = synthetic_pairs((C.flood_start_age, C.flood_start_age - 0.5,
                             C.flood_end_age))
    fit = fit_least_squares(pairs)
    assert fit.chi_squared < 1e-10
    np.testing.assert_allclose(fit.theta[:2], theta_of(TRUTH)[:2], rtol=1e-6)
    with pytest.raises(ValueError, match="inside the Flood year"):
        solve_flood_rate(pairs[0][1], pairs[2][1],
                         third_secular_age=pairs[1][1],
                         third_age=pairs[1][0])


def test_residuals_follow_the_order_the_pairs_were_given():
    pairs = synthetic_pairs()[:5]
    forward = fit_least_squares(pairs, n_starts=4)
    backward = fit_least_squares(pairs[::-1], n_starts=4)
    np.testing.assert_allclose(forward.theta, backward.theta, rtol=1e-8)
    assert forward.predicted == pytest.approx(backward.predicted[::-1])


# ----------------------------------------------------------------------------
# Weighting and input forms
# ----------------------------------------------------------------------------

def test_pairs_without_uncertainties_are_weighted_by_relative_misfit():
    fit = fit_least_squares([row[:2] for row in THREE_PAIRS])
    assert fit.weighting == "relative"
    assert fit.k_F == pytest.approx(
        solve_flood_rate(540e6, 66e6, 11500.0).k_F, rel=1e-8)
    # Exactly determined with no error bars: nothing to estimate them from.
    assert all(math.isnan(e) for e in fit.std_errors.values())


def test_relative_weighting_estimates_errors_from_the_scatter():
    rng = np.random.default_rng(3)
    noisy = [(age, secular * (1 + 0.01 * rng.standard_normal()))
             for age, secular, _ in synthetic_pairs()]
    fit = fit_least_squares(noisy)
    assert fit.weighting == "relative"
    assert all(math.isfinite(e) and e > 0 for e in fit.std_errors.values())


def test_mixing_pairs_with_and_without_uncertainties_is_refused():
    pairs = [THREE_PAIRS[0][:3], THREE_PAIRS[1][:2], THREE_PAIRS[2][:3]]
    with pytest.raises(ValueError, match=r"pairs \[1\] have no uncertainty"):
        fit_least_squares(pairs)


def test_tuples_mappings_and_constraints_are_interchangeable():
    as_tuples = [row[:3] for row in THREE_PAIRS]
    as_dicts = [{"young_age": a, "secular_age": s, "uncertainty": u,
                 "label": lab} for a, s, u, lab in THREE_PAIRS]
    as_constraints = [Constraint(*row) for row in THREE_PAIRS]
    results = [fit_least_squares(p, n_starts=2)
               for p in (as_tuples, as_dicts, as_constraints)]
    for other in results[1:]:
        assert other.theta == pytest.approx(results[0].theta, rel=1e-12)


@pytest.mark.parametrize("pairs, message", [
    ([], "empty"),
    ("pairs.csv", "load_pairs_table"),
    ([(4400.0,)], "expected"),
    ([(-1.0, 1e6, 1.0)], "negative"),
    ([(7000.0, 1e6, 1.0)], "older than the Earth"),
    ([(4400.0, 0.0, 1.0)], "secular_age must be positive"),
    ([(4400.0, 1e6, 0.0)], "uncertainty must be positive"),
    ([(4400.0, float("nan"), 1.0)], "finite"),
    ([{"young_age": 4400.0, "secular": 1e6}], "unrecognized key"),
])
def test_malformed_pairs_are_refused(pairs, message):
    with pytest.raises(ValueError, match=message):
        fit_least_squares(pairs)


def test_fewer_pairs_than_free_parameters_is_refused():
    """The minimum would be a whole curve, not a point."""
    with pytest.raises(ValueError, match="cannot determine 3 free"):
        fit_least_squares(THREE_PAIRS[:2])


def test_everything_fixed_is_refused():
    fixed = dict(flood_only_fixed_params(), lambda_F=1e9, k_F=1.0, k_PF=1e-3)
    with pytest.raises(ValueError, match="nothing to fit"):
        fit_least_squares(THREE_PAIRS, fixed_params=fixed)


# ----------------------------------------------------------------------------
# Starts, reproducibility, and the result object
# ----------------------------------------------------------------------------

def test_same_seed_same_answer():
    pairs = synthetic_pairs()[:5]
    a = fit_least_squares(pairs, seed=11)
    b = fit_least_squares(pairs, seed=11)
    assert a.theta == b.theta


def test_an_initial_guess_is_tried_and_must_name_the_free_parameters():
    exact = solve_flood_rate(540e6, 66e6, 11500.0)
    guess = {"lambda_F": exact.lambda_F, "k_F": exact.k_F, "k_PF": exact.k_PF}
    # With no random starts the guess (and the spec default) must suffice.
    fit = fit_least_squares(THREE_PAIRS, initial_guess=guess, n_starts=0)
    assert fit.n_starts == 2
    assert fit.k_F == pytest.approx(exact.k_F, rel=1e-9)

    with pytest.raises(ValueError, match="missing: \\['k_PF'\\]"):
        fit_least_squares(THREE_PAIRS,
                          initial_guess={"lambda_F": 1e9, "k_F": 1.0})


def test_result_is_a_calibration_result():
    """So the CLI, card.series and a config's calibrated start consume it
    exactly as they consume an exact solve."""
    fit = fit_least_squares(THREE_PAIRS, n_starts=2)
    assert isinstance(fit, LeastSquaresResult)
    assert isinstance(fit, CalibrationResult)
    assert fit.flood_date == C.flood_start_date
    assert fit.flood_duration == pytest.approx(C.flood_duration)
    assert fit.lambda_F2 == pytest.approx(fit.model.lambda_F2)
    assert fit.params == {"lambda_F": fit.lambda_F, "k_F": fit.k_F,
                          "k_PF": fit.k_PF}
    assert fit.initial_guess == list(fit.theta)
    assert all(isinstance(r, float) for r in fit.residuals)


def test_a_value_pinned_by_the_bound_is_reported():
    """An Ice Age pair demanding more relaxation than k_PF's ceiling of
    1/year allows: the fit pins k_PF at the bound and must say so."""
    pairs = [(C.flood_start_age, 540e6, 1e7), (C.flood_end_age, 66e6, 1e5),
             (C.flood_end_age - 1.0, 10.0, 1.0)]
    fit = fit_least_squares(pairs, n_starts=4)
    assert "k_PF" in fit.at_bounds


def test_flood_only_fixed_params_follow_the_chronology():
    septuagint = Chronology(age_of_earth=7500, flood_start_date=2176,
                            flood_end_date=2178, ice_age_end_date=3300)
    fixed = flood_only_fixed_params(septuagint)
    assert fixed["t_F"] == 2176 and fixed["t_F2"] == 2178
    assert "k_F" not in fixed and "lambda_F" not in fixed


@pytest.mark.parametrize("seed", range(6))
def test_screening_finds_a_minimum_whose_basin_is_small(seed):
    """Five pairs no flood-only model can meet have two minima, chi^2 ~120267
    and ~88977, and the better one is reached from fewer than one random
    start in twenty.  Before the starts were screened, the default 25 random
    ones missed it about a third of the time; with screening, every seed must
    find it."""
    pairs = [(4400.0, 540e6, 1e7), (4399.0, 66e6, 1e5), (4300.0, 1.2e6, 1e5),
             (3500.0, 1.0e5, 1e4), (2556.0, 11500.0, 30.0)]
    fit = fit_least_squares(pairs, seed=seed)
    assert fit.chi_squared == pytest.approx(88976.6, rel=1e-5)


def test_screening_can_be_switched_off():
    fit = fit_least_squares(THREE_PAIRS, n_screen=0, n_starts=8)
    assert fit.n_starts == 9
    assert fit.chi_squared < 1e-12
