"""
Run configuration: one YAML (or JSON) file describing a whole CARD fit.

A run config is the file form of what `examples/run_card_mcmc.py` hardcodes —
the chronology, the matched date pairs, which parameters are pinned, the
priors, and the sampler settings.  `card fit config.yaml` (see cli.py) reads it
and produces the same chain, figures and summary the driver script does, so
exploring a different chronology or a different constraint set is an edit to a
config file rather than an edit to a script.

Example::

    chronology:                 # optional; omitted means DEFAULT_CHRONOLOGY
      age_of_earth: 6056
      flood_start_date: 1656
      flood_end_date: 1657      # a year-long Flood
      ice_age_end_date: 2556    # a DATE: the Ice Age ends 3500 years BP

    constraints:                # matched date pairs; young ages are AGEs
      - young_age: flood_start_age
        secular_age: 540e6
        uncertainty: 1.0e7
        label: Precambrian-Cambrian boundary
      - young_age: ice_age_end_age
        secular_age: 11500
        uncertainty: 30

    fixed:                      # linear units, whatever the sampling space
      lambda_c: 1.0
      k_c: 0.0
      k_F: 0.0
      t_c: 1.0
      t_F: flood_start_date
      t_F2: flood_end_date

    priors:                     # in each parameter's *sampling* space
      lambda_F: {mean: 6.0, sigma: 1.0}   # log-scale, so these are log10
      k_PF: {mean: -3.0, sigma: 1.0}

    sampler:
      n_walkers: 32
      n_steps: 20000
      burn_in: 5000
      seed: 12345               # optional; makes a run reproducible

    output:
      directory: mcmc_output
      figures: true

CONSTRAINTS AS A TABLE — the list may be any length, and each row may be a
mapping (as above) or a compact ``[young_age, secular_age, uncertainty,
label]`` list.  ``constraints:`` may also name a CSV file instead of listing
the rows inline — ``constraints: pairs.csv``, resolved relative to the config
file — with a header row naming the same columns (see `load_pairs_table`).

TIME CONVENTIONS — the config obeys the package's naming rule, and that rule is
what makes the chronology keywords unambiguous.  Anywhere a number is expected
you may instead write the *name* of a chronology quantity: a name ending in
``_age`` resolves to an AGE (years before present) and one ending in ``_date``
to a DATE (years after Day 1 of Creation).  Writing ``t_F: flood_start_date``
is therefore self-checking in a way that ``t_F: 1656`` is not.

Unknown keys are rejected rather than ignored: a misspelled ``uncertianty``
would otherwise silently fall back to a default and change the posterior.
"""

import csv
import json
import warnings
import os
from collections.abc import Mapping as MappingABC
from collections.abc import Sequence as SequenceABC
from dataclasses import dataclass, field
# The ABCs above are for isinstance checks; these are for annotations.  Both
# spellings are needed, and dropping either one is only visible on Python
# <= 3.13: from 3.14 (PEP 649) annotations are evaluated lazily, so a missing
# name in a signature raises nothing until something asks for the type hints.
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Sequence, Tuple

from .chronology import DEFAULT_CHRONOLOGY, Chronology

if TYPE_CHECKING:            # annotation only — keeps this module stdlib-only
    from .calibrate import CalibrationResult
    from .least_squares import LeastSquaresResult

__all__ = [
    "Constraint",
    "RunConfig",
    "SamplerConfig",
    "example_config_text",
    "load_config",
    "load_pairs_table",
]

#: Name of the worked example shipped inside the package (card/data/).
EXAMPLE_CONFIG_NAME = "flood_only.yaml"


def example_config_text() -> str:
    """
    The bundled example run config, comments and all, as text.

    Shipped as package data rather than left in ``examples/``, because that
    directory is not part of the installed distribution: a ``pip install``
    user has no repository to point at.  `card init` writes this out.
    """
    from importlib.resources import files

    return (files("card") / "data" / EXAMPLE_CONFIG_NAME).read_text()

#: Sampler defaults.  Deliberately the driver script's production values, so a
#: config that omits `sampler:` reproduces `examples/run_card_mcmc.py`.
DEFAULT_N_WALKERS = 32
DEFAULT_N_STEPS = 20000
DEFAULT_BURN_IN = 5000

#: How far a constraint's AGE may sit from the chronology's before the
#: exact three-pair solve refuses it (and `RunConfig.calibrate` falls back to
#: least squares).  Years, and generous: the point is to catch a
#: pair aimed at a different event, not to police floating-point noise from a
#: chronology keyword.
_AGE_TOLERANCE = 1e-6


def _chronology_keywords(chronology: Chronology) -> Dict[str, float]:
    """
    Named chronology quantities usable anywhere a number is expected.

    The ``_age``/``_date`` suffix carries the convention, so a config that uses
    these names cannot mix the two up the way bare numbers can.
    """
    return {
        "age_of_earth": chronology.age_of_earth,
        "present_date": chronology.present_date,
        "creation_age": chronology.age_of_earth,
        "flood_start_date": chronology.flood_start_date,
        "flood_end_date": chronology.flood_end_date,
        "ice_age_end_date": chronology.ice_age_end_date,
        "flood_start_age": chronology.flood_start_age,
        "flood_age": chronology.flood_start_age,
        "flood_end_age": chronology.flood_end_age,
        "ice_age_end_age": chronology.ice_age_end_age,
    }


def _resolve(value: Any, chronology: Chronology, where: str) -> float:
    """Turn a config value — a number or a chronology keyword — into a float."""
    if isinstance(value, str):
        text = value.strip()
        keywords = _chronology_keywords(chronology)
        if text in keywords:
            return float(keywords[text])
        try:
            # YAML 1.1 does not read `540.0e6` as a float — it wants
            # `540.0e+6` — so numeric-looking strings are accepted rather than
            # rejected over a missing plus sign.
            return float(text)
        except ValueError:
            raise ValueError(
                f"{where}: {value!r} is not a number or a known chronology "
                f"name.  Known names are {sorted(keywords)}."
            ) from None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where}: expected a number, got {value!r}")
    return float(value)


def _require_mapping(value: Any, where: str) -> Dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, MappingABC):
        raise ValueError(f"{where}: expected a mapping, got {value!r}")
    return dict(value)


def _reject_unknown(data: Mapping[str, Any], known: Sequence[str],
                    where: str) -> None:
    unknown = set(data) - set(known)
    if unknown:
        raise ValueError(
            f"{where}: unrecognized key(s) {sorted(unknown)}; "
            f"expected any of {sorted(known)}."
        )


def _check_renamed_k_F(fixed: Mapping[str, Any],
                       *prior_sections: Mapping[str, Any]) -> None:
    """
    Catch a config written against the old meaning of ``k_F``.

    ``k_F`` used to be the *post-Flood* relaxation constant and is now the
    *in-Flood* one, the post-Flood constant having become ``k_PF``.  Both names
    are valid parameters, so an untouched config would still load, still parse,
    and quietly fit a different quantity than its author meant.

    Naming ``k_PF`` anywhere means the config has been through the rename, and
    it is then taken at its word.  Otherwise:

      * a **prior** on ``k_F`` is an error.  The old config's whole purpose was
        to fit the post-Flood constant, and it would now fit the in-Flood one
        instead while k_PF quietly took a default prior — a wrong answer that
        looks like a right one.
      * a nonzero **fixed** ``k_F`` only warns.  ``k_F: 0.0`` is the new idiom
        for a constant-rate Flood and must stay silent, but any other pinned
        value most likely meant the post-Flood rate.
    """
    priors = set().union(*(set(section) for section in prior_sections))
    if "k_PF" in priors or "k_PF" in fixed:
        return
    if "k_F" in priors:
        raise ValueError(
            "this config puts a prior on k_F but never mentions k_PF, which "
            "means it was written before the two were split.  k_F is now the "
            "relaxation constant *during* the Flood; the post-Flood constant "
            "this config means is k_PF.  Rename the prior — and pin k_F (0.0 "
            "holds the rate constant across the Flood, which is what the old "
            "model did) if you do not want it fitted."
        )
    if "k_F" in fixed and fixed["k_F"] != 0.0:
        warnings.warn(
            f"this config pins k_F to {fixed['k_F']!r} and never mentions "
            "k_PF.  k_F is now the relaxation constant *during* the Flood, "
            "not after it; if this value was meant for the post-Flood "
            "relaxation it should be k_PF.  Pin k_F to 0.0 to hold the rate "
            "constant across the Flood, which is what the old model did.",
            stacklevel=2,
        )


@dataclass(frozen=True)
class Constraint:
    """
    One matched date pair.

    Attributes:
        young_age: AGE (years before present) of the event.
        secular_age: Secular age the rock formed then should appear to have.
        uncertainty: Standard deviation on `secular_age`, in years.  A run
            config requires one on every pair, because the MCMC likelihood
            needs it; ``None`` is allowed only for pairs read with
            `load_pairs_table` for a least-squares fit, which then weights
            each pair by its own secular age.
        label: Optional human-readable name, used in printed output.
    """

    young_age: float
    secular_age: float
    uncertainty: Optional[float]
    label: str = ""

    #: Column names, in the order a compact list row gives them.
    FIELDS = ("young_age", "secular_age", "uncertainty", "label")

    def as_tuple(self) -> Tuple[float, float, float]:
        """The ``(young_age, secular_age, uncertainty)`` triple MCMCFitter wants."""
        if self.uncertainty is None:
            raise ValueError(
                f"the pair at {self.young_age:g} YBP has no uncertainty, which "
                "an MCMC likelihood needs."
            )
        return (self.young_age, self.secular_age, self.uncertainty)

    @classmethod
    def from_dict(cls, data: Any, chronology: Chronology,
                  where: str, require_uncertainty: bool = True
                  ) -> "Constraint":
        """
        Build from a mapping, or from a ``[young_age, secular_age,
        uncertainty, label]`` list (label optional).
        """
        if (isinstance(data, SequenceABC)
                and not isinstance(data, (str, bytes))):
            if not 2 <= len(data) <= len(cls.FIELDS):
                raise ValueError(
                    f"{where}: a list row is [young_age, secular_age, "
                    f"uncertainty, label] (label optional), got {data!r}"
                )
            data = dict(zip(cls.FIELDS, data))
        data = _require_mapping(data, where)
        _reject_unknown(data, cls.FIELDS, where)
        required = cls.FIELDS[:3] if require_uncertainty else cls.FIELDS[:2]
        for key in required:
            if key not in data:
                raise ValueError(f"{where}: missing required key {key!r}")
        uncertainty = data.get("uncertainty")
        if uncertainty is not None and not (isinstance(uncertainty, str)
                                            and not uncertainty.strip()):
            uncertainty = _resolve(uncertainty, chronology,
                                   f"{where}.uncertainty")
            if not uncertainty > 0:
                raise ValueError(f"{where}.uncertainty must be positive, got "
                                 f"{uncertainty!r}")
        elif require_uncertainty:
            raise ValueError(f"{where}: missing required key 'uncertainty'")
        else:
            uncertainty = None
        label = data.get("label")
        return cls(
            young_age=_resolve(data["young_age"], chronology,
                               f"{where}.young_age"),
            secular_age=_resolve(data["secular_age"], chronology,
                                 f"{where}.secular_age"),
            uncertainty=uncertainty,
            label="" if label is None else str(label),
        )


def load_pairs_table(path: str,
                     chronology: Chronology = DEFAULT_CHRONOLOGY,
                     require_uncertainty: bool = False
                     ) -> Tuple[Constraint, ...]:
    """
    Read matched date pairs from a CSV (or, by suffix, tab-separated) table.

    The first non-comment row is a header naming the columns, in any order::

        young_age,secular_age,uncertainty,label
        flood_start_age,540e6,1e7,Precambrian-Cambrian boundary
        flood_end_age,66e6,1e5,K/Pg boundary
        4300,3.0e6,3e5,
        ice_age_end_age,11500,30,end of the Ice Age

    `young_age` and `secular_age` are required; `uncertainty` and `label` are
    optional columns, and a blank uncertainty cell means none.  As in a run
    config, a cell may hold a chronology name instead of a number.  Blank lines
    and lines starting with ``#`` are skipped.  The table may be any length.

    Args:
        path: The file to read.
        chronology: Resolves chronology names in the cells.
        require_uncertainty: Refuse rows without one — set by a run config,
            whose MCMC likelihood needs them.  A least-squares fit does not:
            with no uncertainties at all it weights by relative misfit.

    Returns:
        The pairs, in file order.

    Raises:
        FileNotFoundError: If `path` does not exist.
        ValueError: On a missing or unknown column, an empty table, or a cell
            that is neither a number nor a chronology name.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(f"No matched-pair table at {path!r}")
    delimiter = "\t" if path.lower().endswith((".tsv", ".tab")) else ","
    with open(path, newline="", encoding="utf-8-sig") as handle:
        lines = [line for line in handle
                 if line.strip() and not line.lstrip().startswith("#")]
    reader = csv.reader(lines, delimiter=delimiter)
    try:
        header = [name.strip().lower() for name in next(reader)]
    except StopIteration:
        raise ValueError(f"{path!r} has no header row and no pairs.") from None
    _reject_unknown(dict.fromkeys(header), Constraint.FIELDS, path)
    for key in ("young_age", "secular_age"):
        if key not in header:
            raise ValueError(f"{path!r}: the header has no {key!r} column.")
    if require_uncertainty and "uncertainty" not in header:
        raise ValueError(
            f"{path!r}: the header has no 'uncertainty' column, which a run "
            "config needs on every pair."
        )

    pairs = []
    for number, row in enumerate(reader, start=2):
        if len(row) > len(header):
            raise ValueError(
                f"{path!r} row {number}: {len(row)} cells under a "
                f"{len(header)}-column header."
            )
        cells = {name: cell.strip() for name, cell in zip(header, row)}
        cells = {name: cell for name, cell in cells.items()
                 if cell or name == "label"}
        pairs.append(Constraint.from_dict(
            cells, chronology, f"{os.path.basename(path)} row {number}",
            require_uncertainty=require_uncertainty))
    if not pairs:
        raise ValueError(f"{path!r} has a header but no pairs.")
    return tuple(pairs)


@dataclass(frozen=True)
class SamplerConfig:
    """
    emcee settings for a run.

    `initial_guess` is where the walkers start, in each parameter's **sampling
    space** (log10 for the log-scale ones, like `priors`).  It is either a
    mapping of free-parameter names to values, or the string ``calibrate``,
    which calibrates the config's constraints deterministically and starts
    there — exactly for two pairs (`card.calibrate.solve_flood_only`) or three
    (`card.calibrate.solve_flood_rate`), and by weighted least squares
    (`card.least_squares.fit_least_squares`) for any other set — see
    `RunConfig.calibrate`.  Omitting it starts the walkers at the
    prior means, which is emcee's usual advice and is wrong for this posterior
    — see `MCMCFitter._find_stuck_walkers`.
    """

    n_walkers: int = DEFAULT_N_WALKERS
    n_steps: int = DEFAULT_N_STEPS
    burn_in: int = DEFAULT_BURN_IN
    seed: Optional[int] = None
    init_spread: float = 1e-4
    progress: bool = True
    initial_guess: Optional[Any] = None

    #: The one string `initial_guess` accepts in place of explicit values.
    CALIBRATE = "calibrate"

    def __post_init__(self):
        for name in ("n_walkers", "n_steps"):
            if getattr(self, name) < 1:
                raise ValueError(f"sampler.{name} must be positive, got "
                                 f"{getattr(self, name)!r}")
        if self.burn_in < 0:
            raise ValueError(f"sampler.burn_in must be >= 0, got "
                             f"{self.burn_in!r}")
        if self.init_spread <= 0:
            raise ValueError(f"sampler.init_spread must be positive, got "
                             f"{self.init_spread!r}")
        guess = self.initial_guess
        if guess is not None and not isinstance(guess, MappingABC):
            if guess != self.CALIBRATE:
                raise ValueError(
                    f"sampler.initial_guess must be a mapping of parameter "
                    f"names to starting values, or the string "
                    f"{self.CALIBRATE!r}; got {guess!r}."
                )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SamplerConfig":
        data = _require_mapping(data, "sampler")
        _reject_unknown(data, [f for f in cls.__dataclass_fields__], "sampler")
        kwargs: Dict[str, Any] = {}
        for name in ("n_walkers", "n_steps", "burn_in"):
            if name in data:
                kwargs[name] = int(data[name])
        if data.get("seed") is not None:
            kwargs["seed"] = int(data["seed"])
        if "init_spread" in data:
            kwargs["init_spread"] = float(data["init_spread"])
        if "progress" in data:
            kwargs["progress"] = bool(data["progress"])
        if data.get("initial_guess") is not None:
            guess = data["initial_guess"]
            kwargs["initial_guess"] = (
                {name: float(value) for name, value in guess.items()}
                if isinstance(guess, MappingABC) else guess
            )
        return cls(**kwargs)


@dataclass(frozen=True)
class RunConfig:
    """
    A complete fit, described by data rather than by code.

    Attributes:
        chronology: Chronology the ages are measured against.
        constraints: Matched date pairs to fit.
        fixed_params: Parameters pinned to a value, in linear units.
        prior_means: Gaussian prior centers, in each parameter's sampling space.
        prior_sigmas: Gaussian prior widths, same spaces.
        sampler: emcee settings.
        output_dir: Directory for `chain.h5`, figures and the summary.
        figures: Whether `card fit` writes figures as well as the chain.
    """

    constraints: Tuple[Constraint, ...]
    chronology: Chronology = DEFAULT_CHRONOLOGY
    fixed_params: Dict[str, float] = field(default_factory=dict)
    prior_means: Dict[str, float] = field(default_factory=dict)
    prior_sigmas: Dict[str, float] = field(default_factory=dict)
    sampler: SamplerConfig = field(default_factory=SamplerConfig)
    output_dir: str = "mcmc_output"
    figures: bool = True

    def __post_init__(self):
        if not self.constraints:
            raise ValueError(
                "A run config needs at least one constraint: a matched date "
                "pair of a young AGE and the secular age it should appear."
            )
        for i, constraint in enumerate(self.constraints):
            if constraint.uncertainty is None:
                raise ValueError(
                    f"constraints[{i}] ({constraint.label or ''}"
                    f"{' at ' if constraint.label else 'at '}"
                    f"{constraint.young_age:g} YBP) has no uncertainty; a run "
                    "config needs one on every pair, because `card fit` "
                    "samples a Gaussian likelihood."
                )

    # ------------------------------------------------------------- loading
    @classmethod
    def from_dict(cls, data: Mapping[str, Any],
                  base_dir: Optional[str] = None) -> "RunConfig":
        """
        Build from an already-parsed config mapping.

        Args:
            data: The parsed config.
            base_dir: Directory a ``constraints: table.csv`` path is resolved
                against.  `from_file` passes the config file's own directory;
                the default is the current one.

        Raises:
            ValueError: On unknown keys, missing constraints, or a value that
                is neither a number nor a chronology keyword.
            FileNotFoundError: If ``constraints`` names a table that does not
                exist.
        """
        data = _require_mapping(data, "config")
        _reject_unknown(data, ("chronology", "constraints", "fixed", "priors",
                               "sampler", "output"), "config")

        chronology = (Chronology.from_dict(_require_mapping(
            data["chronology"], "chronology"))
            if data.get("chronology") is not None else DEFAULT_CHRONOLOGY)

        raw_constraints = data.get("constraints")
        if isinstance(raw_constraints, str):
            # A path to a table of pairs rather than the pairs themselves.
            table = os.path.join(base_dir or os.getcwd(),
                                 os.path.expanduser(raw_constraints))
            constraints = load_pairs_table(table, chronology,
                                           require_uncertainty=True)
        elif isinstance(raw_constraints, SequenceABC) and not isinstance(
                raw_constraints, bytes):
            constraints = tuple(
                Constraint.from_dict(row, chronology, f"constraints[{i}]")
                for i, row in enumerate(raw_constraints)
            )
        else:
            raise ValueError(
                "config.constraints must be a list of matched date pairs, or "
                f"the path of a CSV table of them; got {raw_constraints!r}"
            )

        fixed = {
            name: _resolve(value, chronology, f"fixed.{name}")
            for name, value in _require_mapping(data.get("fixed"),
                                                "fixed").items()
        }

        prior_means: Dict[str, float] = {}
        prior_sigmas: Dict[str, float] = {}
        for name, spec in _require_mapping(data.get("priors"),
                                           "priors").items():
            where = f"priors.{name}"
            spec = _require_mapping(spec, where)
            _reject_unknown(spec, ("mean", "sigma"), where)
            if "mean" in spec:
                prior_means[name] = _resolve(spec["mean"], chronology,
                                             f"{where}.mean")
            if "sigma" in spec:
                sigma = _resolve(spec["sigma"], chronology, f"{where}.sigma")
                if sigma <= 0:
                    raise ValueError(
                        f"{where}.sigma must be positive, got {sigma!r}")
                prior_sigmas[name] = sigma

        _check_renamed_k_F(fixed, prior_means, prior_sigmas)

        output = _require_mapping(data.get("output"), "output")
        _reject_unknown(output, ("directory", "figures"), "output")

        return cls(
            constraints=constraints,
            chronology=chronology,
            fixed_params=fixed,
            prior_means=prior_means,
            prior_sigmas=prior_sigmas,
            sampler=SamplerConfig.from_dict(data.get("sampler")),
            output_dir=str(output.get("directory", "mcmc_output")),
            figures=bool(output.get("figures", True)),
        )

    @classmethod
    def from_file(cls, path: str) -> "RunConfig":
        """
        Load a config from a ``.yaml``/``.yml`` or ``.json`` file.

        Raises:
            FileNotFoundError: If `path` does not exist.
            ValueError: If the suffix is not recognized, the file does not
                parse, or the contents fail validation.
        """
        if not os.path.exists(path):
            raise FileNotFoundError(f"No run config at {path!r}")

        suffix = os.path.splitext(path)[1].lower()
        with open(path) as handle:
            if suffix in (".yaml", ".yml"):
                try:
                    import yaml
                except ImportError:  # pragma: no cover - depends on install
                    raise ValueError(
                        "Reading a YAML config needs PyYAML "
                        "(`pip install pyyaml`), or write the config as JSON."
                    ) from None
                data = yaml.safe_load(handle)
            elif suffix == ".json":
                data = json.load(handle)
            else:
                raise ValueError(
                    f"Unrecognized config format {suffix!r} for {path!r}; "
                    "expected .yaml, .yml or .json."
                )

        if data is None:
            raise ValueError(f"{path!r} is empty.")
        return cls.from_dict(data,
                             base_dir=os.path.dirname(os.path.abspath(path)))

    # -------------------------------------------------------------- using
    def build_fitter(self):
        """
        Construct the `MCMCFitter` this config describes.

        The chronology is passed through as `present_time`, so a non-default
        chronology governs the forward ages as well as the constraint ages.
        """
        from .inference import MCMCFitter

        return MCMCFitter(
            [c.as_tuple() for c in self.constraints],
            prior_means=self.prior_means or None,
            prior_sigmas=self.prior_sigmas or None,
            fixed_params=self.fixed_params or None,
            present_time=self.chronology.present_date,
        )

    def ordered_constraints(self) -> Tuple[Constraint, ...]:
        """
        The constraints by AGE, oldest first.

        The order every calibration reports its residuals in — exact solve or
        least squares — so a caller can zip the two together.
        """
        return tuple(sorted(self.constraints, key=lambda c: c.young_age,
                            reverse=True))

    def _three_pair_mismatch(self) -> Optional[str]:
        """
        Why three pairs cannot go to `solve_flood_rate`, or None if they can.

        That solve takes the Flood's onset and end AGEs from the chronology,
        so the two oldest pairs must sit exactly there; the third is generic —
        any AGE after the Flood's end.  It also determines `k_F`, so `k_F`
        must not be pinned.
        """
        if "k_F" in self.fixed_params:
            return (
                "three matched date pairs determine k_F, but this config "
                f"also pins it (fixed.k_F = {self.fixed_params['k_F']!r}).  "
                "Remove it to solve for it, or drop a constraint to solve two "
                "pairs at that fixed k_F."
            )
        pre, post, third = self.ordered_constraints()
        roles = (
            (pre, self.chronology.flood_start_age, "the Flood's onset",
             "flood_start_age"),
            (post, self.chronology.flood_end_age, "the Flood's end",
             "flood_end_age"),
        )
        for constraint, expected, role, keyword in roles:
            if abs(constraint.young_age - expected) > _AGE_TOLERANCE:
                return (
                    f"the three-pair solve matches {role} at {expected:g} YBP "
                    f"under this chronology, but the constraint there has "
                    f"young_age {constraint.young_age:g}.  Write `young_age: "
                    f"{keyword}` so the pair follows the chronology."
                )
        if not 0.0 <= third.young_age < (self.chronology.flood_end_age
                                         - _AGE_TOLERANCE):
            return (
                f"the third pair (young_age {third.young_age:g}) must "
                f"post-date the Flood's end at "
                f"{self.chronology.flood_end_age:g} YBP for the exact "
                "three-pair solve."
            )
        return None

    def calibration_method(self) -> str:
        """
        Which deterministic calibration `calibrate` will run.

        ``"exact-2"`` (`solve_flood_only`), ``"exact-3"``
        (`solve_flood_rate`) or ``"least-squares"`` (`fit_least_squares`).
        """
        n = len(self.constraints)
        if n == 2:
            return "exact-2"
        if n == 3 and self._three_pair_mismatch() is None:
            return "exact-3"
        return "least-squares"

    def calibrate(self) -> "CalibrationResult":
        """
        Calibrate this config's constraints deterministically, with no sampling.

        This is the **single** dispatch behind `card calibrate`, `card series`
        and ``sampler.initial_guess: calibrate``, so one file cannot mean two
        different problems:

          * two pairs, or three that fit the exact three-pair solve, are
            solved exactly — see `solve_exactly`;
          * any other set — four pairs or forty, three with `k_F` pinned, a
            third pair inside the Flood — is fitted by weighted least squares
            over the config's free parameters (`fit_least_squares`), which
            returns a `card.least_squares.LeastSquaresResult`.

        Residuals come back in `ordered_constraints` order.
        """
        if self.calibration_method() == "least-squares":
            return self.fit_least_squares()
        return self.solve_exactly()

    def fit_least_squares(self, **kwargs: Any) -> "LeastSquaresResult":
        """
        Weighted least-squares fit of this config's constraints.

        Free parameters are the ones the MCMC fitter would sample — everything
        fittable that `fixed` does not pin — so the result is the peak of the
        same likelihood `card fit` explores, and its `theta` is a ready-made
        starting point for the walkers.  Extra keyword arguments go to
        `card.least_squares.fit_least_squares` (``n_starts``, ``seed``, ...).
        """
        from .least_squares import fit_least_squares

        return fit_least_squares(
            [(c.young_age, c.secular_age, c.uncertainty, c.label)
             for c in self.ordered_constraints()],
            chronology=self.chronology,
            fixed_params=self.fixed_params,
            **kwargs,
        )

    def solve_exactly(self) -> "CalibrationResult":
        """
        Solve this config's constraints exactly, with no sampling.

        The number of matched pairs picks the solve, because each pair is one
        equation:

          * **two** pairs determine `lambda_F` and `k_PF`, holding `k_F` at
            whatever the config pinned it to (0 if unpinned — a constant-rate
            Flood).  Starting the walkers from a solve that assumed a different
            `k_F` would put them somewhere the posterior does not peak.
          * **three** pairs determine `k_F` as well, via `solve_flood_rate`.
            The three are read by AGE, oldest first: the Flood's onset, the
            Flood's end, and a generic third pair at any AGE after the Flood.

        Most callers want `calibrate`, which falls back to least squares where
        this refuses.

        Returns:
            The `card.calibrate.CalibrationResult` for whichever solve applies.

        Raises:
            ValueError: If the config has any other number of constraints, if a
                three-pair config also pins `k_F`, or if its two oldest AGEs are
                not the Flood's onset and end or its third does not post-date
                the Flood.
        """
        from .calibrate import solve_flood_only, solve_flood_rate

        ordered = self.ordered_constraints()
        if len(ordered) == 2:
            flood, second = ordered
            return solve_flood_only(
                flood_age=flood.young_age,
                flood_secular_age=flood.secular_age,
                second_age=second.young_age,
                second_secular_age=second.secular_age,
                chronology=self.chronology,
                k_F=float(self.fixed_params.get("k_F", 0.0)),
            )
        if len(ordered) == 3:
            # `solve_flood_rate` reads the Flood's AGEs from the chronology,
            # so a config whose pairs sit anywhere else would be solved as a
            # problem it does not describe.  Check rather than substitute.
            mismatch = self._three_pair_mismatch()
            if mismatch is not None:
                raise ValueError(
                    mismatch + "  Or calibrate by least squares, which "
                    "accepts pairs anywhere (RunConfig.calibrate)."
                )
            pre, post, third = ordered
            return solve_flood_rate(
                pre_flood_secular_age=pre.secular_age,
                post_flood_secular_age=post.secular_age,
                third_secular_age=third.secular_age,
                third_age=third.young_age,
                chronology=self.chronology,
            )
        raise ValueError(
            f"an exact solve needs two matched date pairs (lambda_F and k_PF) "
            f"or three (k_F as well), but this config has {len(ordered)}.  "
            "Use RunConfig.calibrate (or `card calibrate`), which fits any "
            "number by least squares, or `card fit` for the full posterior."
        )

    def calibrated_start(self) -> Dict[str, float]:
        """
        Calibrate this config's constraints, in **linear** units.

        Goes through `calibrate`: an exact solve where one applies, a
        least-squares fit otherwise.

        Raises:
            ValueError: If neither can apply — e.g. fewer pairs than free
                parameters.
        """
        from .least_squares import LeastSquaresResult

        try:
            result = self.calibrate()
        except ValueError as error:
            raise ValueError(
                f"sampler.initial_guess: {SamplerConfig.CALIBRATE!r} could not "
                f"calibrate this config.  {error}  Give explicit starting "
                "values instead."
            ) from error
        if isinstance(result, LeastSquaresResult):
            return dict(result.params)
        start = {"lambda_F": result.lambda_F, "k_PF": result.k_PF}
        if len(self.constraints) == 3:
            start["k_F"] = result.k_F
        return start

    def initial_guess_for(self, fitter) -> Optional[list]:
        """
        Starting position for `fitter`, ordered by its free parameters.

        Returns None when the config does not ask for one, which leaves emcee
        starting at the prior means.

        Raises:
            ValueError: If the guess omits a free parameter or names one the
                fitter is not sampling.
        """
        import math

        guess = self.sampler.initial_guess
        if guess is None:
            return None

        if isinstance(guess, MappingABC):
            values = dict(guess)          # already in sampling space
        else:
            # `calibrate` returns model values, so convert each into the space
            # its parameter is sampled in.
            values = {
                name: (math.log10(value) if fitter.specs[name].log_scale
                       else value)
                for name, value in self.calibrated_start().items()
            }

        missing = set(fitter.free_param_names) - set(values)
        unknown = set(values) - set(fitter.free_param_names)
        if missing or unknown:
            raise ValueError(
                f"sampler.initial_guess must give a starting value for every "
                f"free parameter and nothing else.  Free: "
                f"{sorted(fitter.free_param_names)}; missing: "
                f"{sorted(missing)}; unexpected: {sorted(unknown)}."
            )
        return [float(values[name]) for name in fitter.free_param_names]

    def to_dict(self) -> Dict[str, Any]:
        """Round-trippable plain-dict form (all keywords resolved to numbers)."""
        return {
            "chronology": self.chronology.to_dict(),
            "constraints": [
                {"young_age": c.young_age, "secular_age": c.secular_age,
                 "uncertainty": c.uncertainty, "label": c.label}
                for c in self.constraints
            ],
            "fixed": dict(self.fixed_params),
            "priors": {
                name: {"mean": self.prior_means.get(name),
                       "sigma": self.prior_sigmas.get(name)}
                for name in sorted(set(self.prior_means) | set(self.prior_sigmas))
            },
            "sampler": {
                "n_walkers": self.sampler.n_walkers,
                "n_steps": self.sampler.n_steps,
                "burn_in": self.sampler.burn_in,
                "seed": self.sampler.seed,
                "init_spread": self.sampler.init_spread,
                "progress": self.sampler.progress,
                "initial_guess": (dict(self.sampler.initial_guess)
                                  if isinstance(self.sampler.initial_guess,
                                                MappingABC)
                                  else self.sampler.initial_guess),
            },
            "output": {"directory": self.output_dir, "figures": self.figures},
        }


def load_config(path: str) -> RunConfig:
    """Load a run config from a YAML or JSON file.  See `RunConfig.from_file`."""
    return RunConfig.from_file(path)
