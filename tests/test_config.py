"""
Tests for the YAML/JSON run configuration.

The config file is the only place a user describes a fit without writing
Python, so the things worth pinning here are the ones a silent default would
hide: that a misspelled key is rejected rather than ignored, that the
chronology keywords resolve on the right side of the DATE/AGE divide, and that
a non-default chronology reaches the fitter's `present_time` instead of being
read for the constraint ages only.
"""

import json
from pathlib import Path

import numpy as np
import pytest
import yaml

from card import Chronology, RunConfig, SamplerConfig, load_config

MINIMAL = {
    "constraints": [
        {"young_age": "flood_start_age", "secular_age": 540e6,
         "uncertainty": 1e7},
        {"young_age": "ice_age_end_age", "secular_age": 11500.0,
         "uncertainty": 30.0},
    ],
    "fixed": {"lambda_c": 1.0, "k_c": 0.0, "k_F": 0.0, "t_c": 1.0,
              "t_F": "flood_start_date", "t_F2": "flood_end_date"},
    "priors": {"lambda_F": {"mean": 6.0, "sigma": 1.0},
               "k_PF": {"mean": -3.0, "sigma": 1.0}},
}

#: The three-pair form: k_F is fitted, so it is absent from `fixed`.
_THREE_PAIR_FIXED = {"lambda_c": 1.0, "k_c": 0.0, "t_c": 1.0,
                     "t_F": "flood_start_date", "t_F2": "flood_end_date"}


def _three_pair_config(**overrides):
    """MINIMAL with the Flood's end added as a third pair."""
    data = {
        "constraints": [
            {"young_age": "flood_start_age", "secular_age": 540e6,
             "uncertainty": 1e7},
            {"young_age": "flood_end_age", "secular_age": 66e6,
             "uncertainty": 1e5},
            {"young_age": "ice_age_end_age", "secular_age": 11500.0,
             "uncertainty": 30.0},
        ],
        "fixed": dict(_THREE_PAIR_FIXED),
        "priors": {"lambda_F": {"mean": 9.7, "sigma": 1.0},
                   "k_F": {"mean": 9.6, "sigma": 5.0},
                   "k_PF": {"mean": -2.3, "sigma": 1.0}},
    }
    data.update(overrides)
    return data


def write(tmp_path, data, name="run.yaml"):
    path = tmp_path / name
    if name.endswith(".json"):
        path.write_text(json.dumps(data))
    else:
        path.write_text(yaml.safe_dump(data))
    return str(path)


# ----------------------------------------------------------------------------
# Parsing
# ----------------------------------------------------------------------------

def test_minimal_config_parses():
    config = RunConfig.from_dict(MINIMAL)
    assert len(config.constraints) == 2
    assert config.fixed_params["lambda_c"] == 1.0
    assert config.prior_means == {"lambda_F": 6.0, "k_PF": -3.0}
    assert config.output_dir == "mcmc_output"


def test_yaml_and_json_agree(tmp_path):
    from_yaml = load_config(write(tmp_path, MINIMAL, "run.yaml"))
    from_json = load_config(write(tmp_path, MINIMAL, "run.json"))
    assert from_yaml.to_dict() == from_json.to_dict()


def test_bundled_example_config_loads(tmp_path):
    """The example ships as package data — `examples/` is not installed, so a
    pip user has no repository to point at.  It is what `card init` writes, so
    it must stay valid."""
    from card.config import example_config_text

    path = tmp_path / "bundled.yaml"
    path.write_text(example_config_text())

    config = load_config(str(path))
    assert config.chronology == Chronology()
    # Three pairs: the Flood's onset, its end one year later, and the Ice Age.
    assert [c.young_age for c in config.constraints] == [4400.0, 4399.0, 3500.0]
    # k_F is what the third pair buys, so the shipped config must not pin it.
    assert "k_F" not in config.fixed_params
    assert config.sampler.seed is not None       # must be reproducible
    assert config.sampler.initial_guess == "calibrate"  # must not get stuck


def test_chronology_keywords_respect_the_date_age_rule():
    """`*_age` resolves to years before present, `*_date` to years after
    Creation; the two must not come out equal."""
    config = RunConfig.from_dict(MINIMAL)
    flood = config.constraints[0]
    assert flood.young_age == 4400.0            # AGE
    assert config.fixed_params["t_F"] == 1656.0  # DATE
    assert flood.young_age + config.fixed_params["t_F"] == 6056.0


def test_keywords_follow_a_custom_chronology():
    data = dict(MINIMAL, chronology={"age_of_earth": 7000.0,
                                     "flood_start_date": 2000.0,
                                     "flood_end_date": 2000.0,
                                     "ice_age_end_date": 3600.0})
    config = RunConfig.from_dict(data)
    assert config.constraints[0].young_age == 5000.0
    assert config.constraints[1].young_age == 3400.0
    assert config.fixed_params["t_F"] == 2000.0


def test_numeric_strings_are_accepted(tmp_path):
    """YAML 1.1 reads `540.0e6` as a string, not a float, because it lacks the
    plus sign.  Rejecting that would be a trap, not a safety feature."""
    path = tmp_path / "run.yaml"
    path.write_text(
        "constraints:\n"
        "  - young_age: flood_start_age\n"
        "    secular_age: 540.0e6\n"
        "    uncertainty: 1.0e7\n"
    )
    config = load_config(str(path))
    assert config.constraints[0].secular_age == 540e6


def test_sampler_defaults_match_the_driver():
    config = RunConfig.from_dict(MINIMAL)
    assert (config.sampler.n_walkers, config.sampler.n_steps,
            config.sampler.burn_in) == (32, 20000, 5000)
    assert config.sampler.seed is None


# ----------------------------------------------------------------------------
# Validation — a config typo must be loud
# ----------------------------------------------------------------------------

def test_unknown_top_level_key_is_rejected():
    with pytest.raises(ValueError, match="unrecognized key"):
        RunConfig.from_dict(dict(MINIMAL, smapler={"n_steps": 10}))


def test_unknown_constraint_key_is_rejected():
    bad = dict(MINIMAL, constraints=[
        {"young_age": 4400.0, "secular_age": 540e6, "uncertianty": 1e7}])
    with pytest.raises(ValueError, match="unrecognized key"):
        RunConfig.from_dict(bad)


def test_missing_constraint_key_is_rejected():
    bad = dict(MINIMAL, constraints=[{"young_age": 4400.0,
                                      "secular_age": 540e6}])
    with pytest.raises(ValueError, match="missing required key"):
        RunConfig.from_dict(bad)


def test_unknown_chronology_keyword_names_the_alternatives():
    bad = dict(MINIMAL, constraints=[
        {"young_age": "flood", "secular_age": 540e6, "uncertainty": 1e7}])
    with pytest.raises(ValueError, match="known chronology name"):
        RunConfig.from_dict(bad)


def test_no_constraints_is_rejected():
    with pytest.raises(ValueError, match="at least one constraint"):
        RunConfig.from_dict(dict(MINIMAL, constraints=[]))


def test_non_positive_prior_sigma_is_rejected():
    bad = dict(MINIMAL, priors={"lambda_F": {"mean": 6.0, "sigma": 0.0}})
    with pytest.raises(ValueError, match="sigma must be positive"):
        RunConfig.from_dict(bad)


@pytest.mark.parametrize("sampler, match", [
    ({"n_walkers": 0}, "n_walkers must be positive"),
    ({"n_steps": -1}, "n_steps must be positive"),
    ({"burn_in": -5}, "burn_in must be >= 0"),
])
def test_bad_sampler_settings_are_rejected(sampler, match):
    with pytest.raises(ValueError, match=match):
        RunConfig.from_dict(dict(MINIMAL, sampler=sampler))


def test_unknown_format_is_rejected(tmp_path):
    path = tmp_path / "run.toml"
    path.write_text("nope")
    with pytest.raises(ValueError, match="Unrecognized config format"):
        load_config(str(path))


def test_missing_file_says_so(tmp_path):
    with pytest.raises(FileNotFoundError, match="No run config"):
        load_config(str(tmp_path / "absent.yaml"))


def test_empty_file_says_so(tmp_path):
    path = tmp_path / "run.yaml"
    path.write_text("")
    with pytest.raises(ValueError, match="is empty"):
        load_config(str(path))


# ----------------------------------------------------------------------------
# Handing off to the fitter
# ----------------------------------------------------------------------------

def test_build_fitter_frees_the_unpinned_parameters():
    fitter = RunConfig.from_dict(MINIMAL).build_fitter()
    assert fitter.free_param_names == ("lambda_F", "k_PF")
    assert fitter.prior_means["lambda_F"] == 6.0


def test_custom_chronology_reaches_present_time():
    """Otherwise the constraint ages would come from the config's chronology
    while forward_age measured them against the default one."""
    data = dict(MINIMAL, chronology={"age_of_earth": 7000.0,
                                     "flood_start_date": 2000.0,
                                     "flood_end_date": 2000.0,
                                     "ice_age_end_date": 3600.0})
    fitter = RunConfig.from_dict(data).build_fitter()
    assert fitter.present_time == 7000.0


def test_initial_guess_defaults_to_none():
    fitter = RunConfig.from_dict(MINIMAL).build_fitter()
    assert RunConfig.from_dict(MINIMAL).initial_guess_for(fitter) is None


def test_calibrate_keyword_starts_at_the_exact_solution():
    """In sampling space, so log10 for these two — the conversion is the whole
    point of resolving the guess against the fitter rather than the config."""
    from card import solve_flood_only

    config = RunConfig.from_dict(
        dict(MINIMAL, sampler={"initial_guess": "calibrate"}))
    guess = config.initial_guess_for(config.build_fitter())

    truth = solve_flood_only(4400.0, 540e6, 3500.0, 11500.0)
    assert guess == pytest.approx([np.log10(truth.lambda_F),
                                   np.log10(truth.k_PF)])


def test_calibrate_keyword_needs_as_many_pairs_as_free_parameters():
    """One pair cannot pin two rates, exactly or by least squares."""
    config = RunConfig.from_dict(dict(
        MINIMAL, constraints=MINIMAL["constraints"][:1],
        sampler={"initial_guess": "calibrate"}))
    with pytest.raises(ValueError, match="cannot determine 2 free"):
        config.initial_guess_for(config.build_fitter())


def test_calibrate_keyword_solves_three_pairs_including_k_F():
    """Three pairs determine k_F, so the starting position must include it —
    and linearly, because k_F is the one rate not sampled in log10."""
    from card import solve_flood_rate

    config = RunConfig.from_dict(_three_pair_config(
        sampler={"initial_guess": "calibrate"}))
    fitter = config.build_fitter()
    assert fitter.free_param_names == ("lambda_F", "k_F", "k_PF")

    truth = solve_flood_rate(540e6, 66e6, 11500.0)
    assert config.initial_guess_for(fitter) == pytest.approx(
        [np.log10(truth.lambda_F), truth.k_F, np.log10(truth.k_PF)])


def test_three_pairs_reject_a_pinned_k_F():
    config = RunConfig.from_dict(_three_pair_config(
        fixed=dict(_THREE_PAIR_FIXED, k_F=0.0)))
    with pytest.raises(ValueError, match="also pins it"):
        config.solve_exactly()


def test_three_pairs_with_a_pinned_k_F_are_fitted_by_least_squares():
    """...but `calibrate` does not refuse them: three pairs for two rates is
    an over-determined fit, which least squares answers."""
    config = RunConfig.from_dict(_three_pair_config(
        fixed=dict(_THREE_PAIR_FIXED, k_F=0.0)))
    assert config.calibration_method() == "least-squares"
    result = config.calibrate()
    assert result.free_param_names == ("lambda_F", "k_PF")
    assert result.k_F == 0.0
    assert result.dof == 1


def test_three_pairs_reject_a_pair_aimed_elsewhere():
    """`solve_flood_rate` takes the Flood's AGEs from the chronology, so a
    pair sitting somewhere else would be solved as a problem the file never
    described.  The exact solve must refuse it, not silently relocate it."""
    data = _three_pair_config()
    data["constraints"][1] = dict(data["constraints"][1], young_age=4000.0)
    with pytest.raises(ValueError, match="the Flood's end"):
        RunConfig.from_dict(data).solve_exactly()


def test_a_pair_aimed_elsewhere_is_calibrated_where_it_actually_is():
    """`calibrate` answers the problem the file describes — by least squares,
    with every pair at its own AGE — rather than refusing it."""
    from card import fit_least_squares

    data = _three_pair_config()
    data["constraints"][1] = dict(data["constraints"][1], young_age=4300.0,
                                  secular_age=3e6, uncertainty=3e4)
    config = RunConfig.from_dict(data)
    assert config.calibration_method() == "least-squares"
    result = config.calibrate()
    direct = fit_least_squares([(4400.0, 540e6, 1e7), (4300.0, 3e6, 3e4),
                                (3500.0, 11500.0, 30.0)])
    assert result.theta == pytest.approx(direct.theta, rel=1e-9)
    assert result.chi_squared < 1e-10


def test_the_third_pair_need_not_be_the_ice_age():
    """Any AGE after the Flood's end goes to the exact three-pair solve."""
    from card import solve_flood_rate

    data = _three_pair_config()
    data["constraints"][2] = {"young_age": 4300.0, "secular_age": 2.0e6,
                              "uncertainty": 2e4, "label": "a later layer"}
    config = RunConfig.from_dict(data)
    assert config.calibration_method() == "exact-3"
    result = config.calibrate()
    truth = solve_flood_rate(540e6, 66e6, third_secular_age=2.0e6,
                             third_age=4300.0)
    assert result.k_F == truth.k_F
    assert result.max_abs_residual < 1e-12


def test_a_third_pair_inside_the_flood_goes_to_least_squares():
    data = _three_pair_config()
    data["constraints"][2] = {"young_age": 4399.5, "secular_age": 2.0e8,
                              "uncertainty": 1e6}
    config = RunConfig.from_dict(data)
    assert config.calibration_method() == "least-squares"
    # Sorted by AGE, the in-Flood pair is second, where the exact solve wants
    # the Flood's end -- and its refusal points at the fallback.
    with pytest.raises(ValueError, match="calibrate by least squares"):
        config.solve_exactly()
    assert config.calibrate().chi_squared >= 0


# ----------------------------------------------------------------------------
# More than three pairs
# ----------------------------------------------------------------------------

def _five_pair_config(**overrides):
    data = _three_pair_config(**overrides)
    data["constraints"] = data["constraints"] + [
        {"young_age": 4300.0, "secular_age": 41.5e6, "uncertainty": 1e6,
         "label": "a century after"},
        {"young_age": 3500.0, "secular_age": 8.5e5, "uncertainty": 2e4},
    ]
    return data


def test_five_pairs_are_fitted_by_least_squares():
    from card import LeastSquaresResult

    config = RunConfig.from_dict(_five_pair_config())
    assert config.calibration_method() == "least-squares"
    result = config.calibrate()
    assert isinstance(result, LeastSquaresResult)
    assert result.n_pairs == 5 and result.dof == 2
    # Residuals in ordered_constraints order, oldest first.
    ordered = config.ordered_constraints()
    assert [c.young_age for c in ordered] == sorted(
        (c.young_age for c in config.constraints), reverse=True)
    for constraint, predicted, residual in zip(ordered, result.predicted,
                                               result.residuals):
        assert predicted / constraint.secular_age - 1 == pytest.approx(
            residual)


def test_five_pairs_cannot_be_solved_exactly():
    with pytest.raises(ValueError, match="fits any number by least squares"):
        RunConfig.from_dict(_five_pair_config()).solve_exactly()


def test_calibrate_keyword_starts_many_pairs_at_the_least_squares_fit():
    config = RunConfig.from_dict(_five_pair_config(
        sampler={"initial_guess": "calibrate"}))
    fitter = config.build_fitter()
    guess = config.initial_guess_for(fitter)
    assert guess == pytest.approx(list(config.calibrate().theta))
    assert np.isfinite(fitter.log_posterior(np.array(guess)))


def test_least_squares_frees_whatever_the_config_does_not_pin():
    """Same rule as the MCMC fitter, so the fit is the peak of the likelihood
    `card fit` samples."""
    config = RunConfig.from_dict(_five_pair_config())
    assert config.fit_least_squares(n_starts=2).free_param_names == \
        config.build_fitter().free_param_names


# ----------------------------------------------------------------------------
# Constraints as a table
# ----------------------------------------------------------------------------

def test_constraint_rows_may_be_compact_lists():
    data = dict(MINIMAL, constraints=[
        ["flood_start_age", 540e6, 1e7, "Precambrian-Cambrian"],
        ["ice_age_end_age", 11500.0, 30.0],
    ])
    config = RunConfig.from_dict(data)
    assert config.constraints == RunConfig.from_dict(dict(MINIMAL, constraints=[
        {"young_age": "flood_start_age", "secular_age": 540e6,
         "uncertainty": 1e7, "label": "Precambrian-Cambrian"},
        {"young_age": "ice_age_end_age", "secular_age": 11500.0,
         "uncertainty": 30.0},
    ])).constraints


@pytest.mark.parametrize("row, match", [
    (["flood_start_age", 540e6], "missing required key 'uncertainty'"),
    (["flood_start_age", 540e6, 1e7, "label", "extra"], "a list row is"),
    (["flood_start_age", 540e6, -1.0], "must be positive"),
])
def test_malformed_list_rows_are_rejected(row, match):
    with pytest.raises(ValueError, match=match):
        RunConfig.from_dict(dict(MINIMAL, constraints=[row]))


PAIRS_CSV = """\
# matched date pairs for the five-pair fit
young_age,secular_age,uncertainty,label
flood_start_age,540e6,1e7,Precambrian-Cambrian boundary
flood_end_age,66e6,1e5,"Cretaceous-Paleogene boundary, K/Pg"

4300,41.5e6,1e6,a century after
3500,8.5e5,2e4,
ice_age_end_age,11500,30,end of the Ice Age
"""


def test_constraints_may_name_a_csv_table_beside_the_config(tmp_path):
    (tmp_path / "pairs.csv").write_text(PAIRS_CSV)
    data = _five_pair_config()
    data["constraints"] = "pairs.csv"
    config = load_config(write(tmp_path, data))

    inline = RunConfig.from_dict(_five_pair_config())
    assert sorted(c.as_tuple() for c in config.constraints) == sorted(
        c.as_tuple() for c in inline.constraints)
    assert config.constraints[1].label == "Cretaceous-Paleogene boundary, K/Pg"
    assert config.constraints[3].label == ""


def test_a_table_round_trips_through_to_dict_as_inline_rows(tmp_path):
    (tmp_path / "pairs.csv").write_text(PAIRS_CSV)
    data = _five_pair_config()
    data["constraints"] = "pairs.csv"
    config = load_config(write(tmp_path, data))
    again = RunConfig.from_dict(config.to_dict())
    assert again.constraints == config.constraints


def test_a_config_table_needs_an_uncertainty_column(tmp_path):
    (tmp_path / "pairs.csv").write_text(
        "young_age,secular_age\nflood_start_age,540e6\n")
    data = dict(MINIMAL, constraints="pairs.csv")
    with pytest.raises(ValueError, match="no 'uncertainty' column"):
        load_config(write(tmp_path, data))


def test_a_missing_table_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="No matched-pair table"):
        load_config(write(tmp_path, dict(MINIMAL, constraints="absent.csv")))


def test_load_pairs_table_allows_missing_uncertainties(tmp_path):
    """For a least-squares fit, which then weights by relative misfit."""
    from card import fit_least_squares, load_pairs_table

    path = tmp_path / "pairs.csv"
    path.write_text("label,young_age,secular_age\n"
                    "onset,flood_start_age,540e6\n"
                    "end,flood_end_age,66e6\n"
                    "ice,ice_age_end_age,11500\n")
    pairs = load_pairs_table(str(path))
    assert [p.uncertainty for p in pairs] == [None, None, None]
    assert pairs[0].young_age == 4400.0 and pairs[0].label == "onset"
    assert fit_least_squares(pairs, n_starts=2).weighting == "relative"


def test_load_pairs_table_reads_tab_separated_files(tmp_path):
    from card import load_pairs_table

    path = tmp_path / "pairs.tsv"
    path.write_text("young_age\tsecular_age\tuncertainty\n"
                    "4400\t540e6\t1e7\n2556\t11500\t30\n")
    assert [p.as_tuple() for p in load_pairs_table(str(path))] == [
        (4400.0, 540e6, 1e7), (2556.0, 11500.0, 30.0)]


@pytest.mark.parametrize("text, match", [
    ("", "no header row"),
    ("young_age,secular_age\n", "no pairs"),
    ("young_age,secular_age,sigma\n4400,1,1\n", "unrecognized key"),
    ("young_age,uncertainty\n4400,1\n", "no 'secular_age' column"),
    ("young_age,secular_age\n4400,1,2\n", "cells under a 2-column header"),
    ("young_age,secular_age\nflood_onset,1\n", "not a number or a known"),
])
def test_malformed_tables_are_rejected(tmp_path, text, match):
    from card import load_pairs_table

    path = tmp_path / "pairs.csv"
    path.write_text(text)
    with pytest.raises(ValueError, match=match):
        load_pairs_table(str(path))


def test_a_run_config_refuses_a_pair_without_uncertainty():
    from card import Constraint

    with pytest.raises(ValueError, match="has no uncertainty"):
        RunConfig(constraints=(Constraint(4400.0, 540e6, None),))


def test_two_pairs_still_solve_at_a_pinned_k_F():
    """The two-pair solve is not superseded — it is what you use when k_F is
    known rather than fitted."""
    from card import solve_flood_only

    config = RunConfig.from_dict(MINIMAL)
    result = config.solve_exactly()
    truth = solve_flood_only(4400.0, 540e6, 3500.0, 11500.0)
    assert result.lambda_F == pytest.approx(truth.lambda_F)
    assert result.k_F == 0.0


def test_explicit_initial_guess_is_ordered_by_free_parameters():
    config = RunConfig.from_dict(dict(
        MINIMAL, sampler={"initial_guess": {"k_PF": -2.2, "lambda_F": 6.5}}))
    fitter = config.build_fitter()
    assert fitter.free_param_names == ("lambda_F", "k_PF")
    assert config.initial_guess_for(fitter) == [6.5, -2.2]


def test_incomplete_initial_guess_is_rejected():
    config = RunConfig.from_dict(dict(
        MINIMAL, sampler={"initial_guess": {"lambda_F": 6.5}}))
    with pytest.raises(ValueError, match="missing: \\['k_PF'\\]"):
        config.initial_guess_for(config.build_fitter())


def test_unknown_initial_guess_keyword_is_rejected():
    with pytest.raises(ValueError, match="initial_guess must be a mapping"):
        RunConfig.from_dict(dict(MINIMAL,
                                 sampler={"initial_guess": "somewhere"}))


def test_to_dict_round_trips():
    config = RunConfig.from_dict(MINIMAL)
    assert RunConfig.from_dict(config.to_dict()).to_dict() == config.to_dict()


def test_sampler_config_is_replaceable():
    """`card fit --steps N` overrides by dataclasses.replace, so the sampler
    settings must stay a plain frozen dataclass."""
    import dataclasses

    sampler = dataclasses.replace(SamplerConfig(), n_steps=10)
    assert sampler.n_steps == 10 and sampler.n_walkers == 32


# ----------------------------------------------------------------------------
# The k_F / k_PF rename
#
# Both names are valid parameters, so a config written against the old meaning
# of k_F still parses.  These pin the guard that stops it being fitted silently.
# ----------------------------------------------------------------------------

def test_legacy_prior_on_k_F_is_rejected():
    """The dangerous case: k_F used to *be* the post-Flood constant."""
    legacy = dict(MINIMAL,
                  fixed={"lambda_c": 1.0, "k_c": 0.0, "t_c": 1.0,
                         "t_F": "flood_start_date"},
                  priors={"lambda_F": {"mean": 6.0, "sigma": 1.0},
                          "k_F": {"mean": -3.0, "sigma": 1.0}})
    with pytest.raises(ValueError, match="written before the two were split"):
        RunConfig.from_dict(legacy)


def test_legacy_nonzero_fixed_k_F_warns():
    legacy = dict(MINIMAL,
                  fixed={"lambda_c": 1.0, "k_c": 0.0, "k_F": 8.04e-3,
                         "t_c": 1.0, "t_F": "flood_start_date"},
                  priors={"lambda_F": {"mean": 6.0, "sigma": 1.0}})
    with pytest.warns(UserWarning, match="not after it"):
        RunConfig.from_dict(legacy)


def test_pinning_k_F_to_zero_is_the_new_idiom_and_is_silent(recwarn):
    """A constant-rate Flood is what the old model did, and says so clearly."""
    config = RunConfig.from_dict(dict(
        MINIMAL,
        fixed={"lambda_c": 1.0, "k_c": 0.0, "k_F": 0.0, "t_c": 1.0,
               "t_F": "flood_start_date"},
        priors={"lambda_F": {"mean": 6.0, "sigma": 1.0}}))
    assert config.fixed_params["k_F"] == 0.0
    assert [w for w in recwarn if "k_F" in str(w.message)] == []


def test_naming_k_PF_anywhere_takes_the_config_at_its_word(recwarn):
    config = RunConfig.from_dict(dict(
        MINIMAL,
        fixed={"lambda_c": 1.0, "k_c": 0.0, "k_F": 2.0, "t_c": 1.0,
               "t_F": "flood_start_date"},
        priors={"lambda_F": {"mean": 6.0, "sigma": 1.0},
                "k_PF": {"mean": -3.0, "sigma": 1.0}}))
    assert config.fixed_params["k_F"] == 2.0
    assert [w for w in recwarn if "k_F" in str(w.message)] == []


def test_t_F2_may_be_pinned_but_is_never_fitted():
    """The Flood's length is settable and structural: pinned, never free."""
    config = RunConfig.from_dict(dict(
        MINIMAL,
        fixed={"lambda_c": 1.0, "k_c": 0.0, "k_F": 0.0, "t_c": 1.0,
               "t_F": "flood_start_date", "t_F2": "flood_end_date"},
        priors={"lambda_F": {"mean": 6.0, "sigma": 1.0},
                "k_PF": {"mean": -3.0, "sigma": 1.0}}))
    fitter = config.build_fitter()
    assert config.fixed_params["t_F2"] == 1657.0
    assert "t_F2" not in fitter.free_param_names
    assert fitter.theta_to_params(np.array([6.0, -3.0])).t_F2 == 1657.0


# ---------------------------------------------------------- worked example
EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_the_ice_age_example_table_is_fitted_by_least_squares():
    """`examples/ice_age_pairs.{csv,yaml}` -- the shipped three pairs plus the
    start of the Ice Age -- load, dispatch to least squares, and say what their
    comments say: the fourth pair misses the three-pair solution by ~2.0 sigma
    and barely moves it.

    Re-pinned 2026-12-28.  The start pair moved from 3700 to 4059 YBP with the
    Ice Age end date correction; at 3700 it would have missed by 12.6 sigma and
    left the Ice Age 200 years long."""
    from card.calibrate import solve_flood_rate

    config = load_config(EXAMPLES / "ice_age_pairs.yaml")
    labels = [c.label for c in config.ordered_constraints()]
    assert len(labels) == 4 and "Ice Age start" in labels[2]
    assert config.calibration_method() == "least-squares"

    fit = config.calibrate()
    assert fit.success and fit.dof == 1 and not fit.at_bounds
    assert fit.chi_squared == pytest.approx(3.9304, rel=1e-3)
    assert fit.normalized_residuals[2] == pytest.approx(-1.98, abs=0.01)
    assert all(abs(z) < 0.05 for i, z in enumerate(fit.normalized_residuals)
               if i != 2)

    exact = solve_flood_rate(540e6, 66e6, 11500.0)
    assert exact.model.forward_age(4059.0) == pytest.approx(2.183e6, rel=1e-3)
    for name in ("lambda_F", "k_F", "k_PF"):
        assert getattr(fit, name) == pytest.approx(getattr(exact, name),
                                                   rel=1e-3)
