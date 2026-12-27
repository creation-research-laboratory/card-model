"""
Weighted least-squares calibration from any number of matched date pairs.

`card.calibrate` *solves*: two pairs for two rates, three for three, each one
an exact root with every residual at machine precision.  That stops working the
moment there are more pairs than unknowns — or pairs where the exact solves
cannot reach them, such as a third pair inside the Flood year — because then no
parameter set honors every pair and the question becomes which one misses them
*least*.  This module answers that question:

    minimize   chi^2 = sum_i ((predicted_i - secular_i) / sigma_i)^2

over whichever model parameters are free, for a list of pairs of any length.
That is the maximum-likelihood point of the same Gaussian likelihood
`card.inference.MCMCFitter` samples, so with the same pairs and the same pinned
parameters the two agree: this is the posterior's peak under flat priors, in
milliseconds, and `card fit` is the full posterior around it.  With exactly as
many pairs as free parameters the minimum is chi^2 = 0, and the fit reproduces
the exact solves (`tests/test_least_squares.py` pins that).

Each pair is a ``(young_age, secular_age[, uncertainty[, label]])`` row: a
tuple, a mapping with those keys, or a `card.config.Constraint`.  Leave the
uncertainty out of *every* row and each pair is weighted by its own secular
age, so the fit minimizes the sum of squared *relative* misfits — the natural
choice when ages span 11.5 kyr to 540 Myr and no error bars are to hand.  A
table on disk is read by `card.config.load_pairs_table`.

**Free parameters** follow the same rule as the MCMC fitter: every fittable
parameter not in `fixed_params` is free, and each is searched in its sampling
space (log10 for the `log_scale` ones, linear otherwise) within its declared
bounds.  `fixed_params` defaults to the flood-only limit for the given
chronology (`flood_only_fixed_params`), which leaves `lambda_F`, `k_F` and
`k_PF` free.

**The search is screened multi-start**, because the problem is not convex.
The two-rate form of this fit has a far local minimum (tiny `lambda_F`, a
`k_PF` too small ever to relax) that traps a single local descent just as it
traps MCMC walkers, and a set of pairs no model honors can have competing
minima whose basins are small: on one five-pair test set the better of two
minima is reached from fewer than one random start in twenty.  So chi^2 is
first evaluated at ~a thousand quasi-random (Halton) points — each one only a
handful of closed-form forward ages, so this costs milliseconds — and local
searches (bounded Levenberg-Marquardt) start from the best of those as well as
from random points, the spec defaults and any guess given.
The best local result is kept.  The points come from a seeded *local*
generator, so a fit is reproducible and touches no global random state.

Like `card.calibrate`, this is **standard library only** — no numpy, no
scipy.  The fit has a handful of free parameters, so the linear algebra is a
few small matrices, and writing it out is what lets the Pyodide web build
(which ships without either library) fit tables of pairs too.
`tests/test_package_structure.py` runs a fit with both blocked.
"""

import math
import random
from collections.abc import Mapping as MappingABC
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from .calibrate import CalibrationResult
from .chronology import DEFAULT_CHRONOLOGY, Chronology
from .models import GeneralModel, GeneralModelParams
from .parameters import (
    bounds_for_chronology,
    parameter_specs,
    split_fixed_and_free,
)

__all__ = [
    "LeastSquaresResult",
    "fit_least_squares",
    "flood_only_fixed_params",
]

#: Lower search bound, in log10, for a log-scale parameter whose declared
#: minimum is 0 (the relaxation constants).  1e-12/year is "never relaxes" for
#: every practical purpose; the bound only has to be finite.
LOG10_FLOOR = -12.0

#: Starting points are drawn from at most this many decades below a log-scale
#: parameter's upper bound.  The search itself still spans the full range; this
#: only keeps the *starts* away from the flat region where a rate of 1e-12 and
#: one of 1e-10 are indistinguishable and the gradient is no guide.
START_DECADES = 8.0

#: Residual returned for a parameter set the model rejects (mis-ordered dates
#: and the like).  Far larger than any honest misfit, so such a point can never
#: be the minimum, but finite, so the optimizer can step back out of it.
_REJECTED_RESIDUAL = 1e15

#: A parameter within this fraction of its search range of a bound is
#: reported in `LeastSquaresResult.at_bounds`.
_AT_BOUND_FRACTION = 1e-6

#: Two starts are counted as having found the same minimum when their chi^2
#: agree to this relative tolerance (or both sit below `_ZERO_CHI2`).
_SAME_MINIMUM_RTOL = 1e-6
_ZERO_CHI2 = 1e-12


def flood_only_fixed_params(
        chronology: Chronology = DEFAULT_CHRONOLOGY) -> Dict[str, float]:
    """
    The pinned parameters of the flood-only limit, for `chronology`.

    No Creation-week acceleration (``lambda_c = 1``, ``k_c = 0``, ``t_c = 1``),
    and the Flood placed by the chronology — `t_F` at its onset and the
    structural `t_F2` at its end.  What is left free is `lambda_F`, `k_F` and
    `k_PF`.  Add ``"k_F": 0.0`` to hold the rate constant across the Flood and
    fit the other two.
    """
    return {
        "lambda_c": 1.0,
        "k_c": 0.0,
        "t_c": 1.0,
        "t_F": float(chronology.flood_start_date),
        "t_F2": float(chronology.flood_end_date),
    }


@dataclass(frozen=True)
class LeastSquaresResult(CalibrationResult):
    """
    Outcome of `fit_least_squares`.

    A `CalibrationResult`, so anything that consumes an exact solve — the CLI,
    `card.series`, a run config's calibrated start — consumes a fit unchanged:
    `lambda_F`, `k_F`, `k_PF`, `model` and `residuals` mean what they mean
    there.  `residuals` are relative (``predicted / target - 1``), in the order
    the pairs were given.

    Attributes:
        params: Fitted value of each free parameter, in **linear** units.
        free_param_names: The free parameters, in declaration order.
        log_scale: Per free parameter, whether it was searched in log10.
        theta: The fitted point in **sampling space** (log10 where
            `log_scale`), which is what `covariance` describes and what an MCMC
            run wants as its initial guess.
        std_errors: One-sigma uncertainty of each free parameter, in sampling
            space, from the curvature of chi^2 at the minimum.  ``nan`` when
            the curvature does not determine it.
        covariance: Covariance of `theta`, as a tuple of rows.
        predicted: Model secular age at each pair.
        normalized_residuals: ``(predicted - secular) / sigma`` per pair.
        chi_squared: Sum of the squared normalized residuals.
        n_pairs: Number of matched pairs fitted.
        weighting: ``"uncertainty"`` when the pairs carried uncertainties,
            ``"relative"`` when each was weighted by its own secular age.
        at_bounds: Free parameters that finished on a search bound.  The fit is
            then constrained by the bound rather than by the data; widen it or
            question the pairs.
        n_starts: Local searches run.
        n_starts_at_best: How many of them reached the best minimum.  Close to
            `n_starts` means the landscape is benign; a small fraction means it
            has competing minima and the search was worth doing.
        success: Whether the best local search reported convergence.
        message: Why that local search stopped.
    """

    params: Dict[str, float] = field(default_factory=dict)
    free_param_names: Tuple[str, ...] = ()
    log_scale: Tuple[bool, ...] = ()
    theta: Tuple[float, ...] = ()
    std_errors: Dict[str, float] = field(default_factory=dict)
    covariance: Tuple[Tuple[float, ...], ...] = ()
    predicted: Tuple[float, ...] = ()
    normalized_residuals: Tuple[float, ...] = ()
    chi_squared: float = 0.0
    n_pairs: int = 0
    weighting: str = "uncertainty"
    at_bounds: Tuple[str, ...] = ()
    n_starts: int = 0
    n_starts_at_best: int = 0
    success: bool = True
    message: str = ""

    @property
    def dof(self) -> int:
        """Degrees of freedom: pairs minus free parameters."""
        return self.n_pairs - len(self.free_param_names)

    @property
    def reduced_chi_squared(self) -> float:
        """chi^2 per degree of freedom; ``nan`` for an exactly determined fit."""
        return self.chi_squared / self.dof if self.dof > 0 else math.nan

    @property
    def initial_guess(self) -> List[float]:
        """`theta` as a list — ready for `MCMCFitter.run_mcmc(initial_guess=)`."""
        return list(self.theta)


# ---------------------------------------------------------------- pairs
def _coerce_pair(row: Any, index: int) -> Tuple[float, float, Optional[float],
                                                str]:
    """One pair, in whichever form it came, as ``(age, secular, sigma, label)``."""
    where = f"pairs[{index}]"
    if isinstance(row, MappingABC):
        unknown = set(row) - {"young_age", "secular_age", "uncertainty",
                              "label"}
        if unknown:
            raise ValueError(f"{where}: unrecognized key(s) {sorted(unknown)}")
        try:
            values = (row["young_age"], row["secular_age"],
                      row.get("uncertainty"), row.get("label", ""))
        except KeyError as missing:
            raise ValueError(f"{where}: missing required key {missing}") \
                from None
    elif hasattr(row, "young_age") and hasattr(row, "secular_age"):
        values = (row.young_age, row.secular_age,
                  getattr(row, "uncertainty", None), getattr(row, "label", ""))
    elif isinstance(row, (str, bytes)):
        raise ValueError(f"{where}: expected a pair, got the string {row!r}")
    else:
        row = tuple(row)
        if not 2 <= len(row) <= 4:
            raise ValueError(
                f"{where}: expected (young_age, secular_age[, uncertainty"
                f"[, label]]), got {row!r}"
            )
        values = row + (None, "")[len(row) - 2:]

    young_age, secular_age, sigma, label = values
    young_age, secular_age = float(young_age), float(secular_age)
    sigma = None if sigma is None else float(sigma)
    for name, value in (("young_age", young_age),
                        ("secular_age", secular_age)):
        if not math.isfinite(value):
            raise ValueError(f"{where}: {name} must be finite, got {value!r}")
    if young_age < 0:
        raise ValueError(
            f"{where}: young_age {young_age!r} is negative.  It is an AGE — "
            "years before present."
        )
    if secular_age <= 0:
        raise ValueError(
            f"{where}: secular_age must be positive, got {secular_age!r}")
    if sigma is not None and not (math.isfinite(sigma) and sigma > 0):
        raise ValueError(
            f"{where}: uncertainty must be positive and finite, got {sigma!r}")
    return young_age, secular_age, sigma, str(label or "")


def _coerce_pairs(pairs: Iterable[Any], present_date: float
                  ) -> Tuple[List[Tuple[float, float, float, str]], str]:
    """
    Validate the pairs and settle their weights.

    Returns the pairs with a definite sigma each, and the weighting used.
    """
    if pairs is None or isinstance(pairs, (str, bytes, MappingABC)):
        raise ValueError(
            "pairs must be a list of matched date pairs, got "
            f"{type(pairs).__name__}.  Read a table from disk with "
            "card.config.load_pairs_table."
        )
    rows = [_coerce_pair(row, i) for i, row in enumerate(pairs)]
    if not rows:
        raise ValueError("pairs is empty; a fit needs at least one pair.")
    for i, (young_age, *_rest) in enumerate(rows):
        if young_age > present_date:
            raise ValueError(
                f"pairs[{i}]: young_age {young_age:g} is older than the Earth "
                f"({present_date:g} years under this chronology)."
            )

    given = [sigma is not None for _, _, sigma, _ in rows]
    if all(given):
        return [(a, s, sig, lab) for a, s, sig, lab in rows], "uncertainty"
    if not any(given):
        return [(a, s, s, lab) for a, s, _, lab in rows], "relative"
    missing = [i for i, g in enumerate(given) if not g]
    raise ValueError(
        f"pairs {missing} have no uncertainty but the others do.  Give every "
        "pair an uncertainty, or none (each is then weighted by its own "
        "secular age, i.e. relative misfit)."
    )


# ----------------------------------------------------------------- fit
# ------------------------------------------- small dense linear algebra
# The fit has a handful of free parameters (three for the flood-only limit,
# nine at most), so every matrix below is tiny and plain lists are both
# simpler and faster than an array library.  That is also what lets the fit run
# in the Pyodide web build, which ships without numpy and scipy.

def _dot(a: List[float], b: List[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b))


def _solve(matrix: List[List[float]], rhs: List[float]
           ) -> Optional[List[float]]:
    """Solve a small dense system by Gaussian elimination with partial
    pivoting; None if it is singular."""
    n = len(rhs)
    rows = [list(row) + [value] for row, value in zip(matrix, rhs)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        if not (math.isfinite(rows[pivot][col]) and rows[pivot][col] != 0.0):
            return None
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(col + 1, n):
            factor = rows[r][col] / rows[col][col]
            if factor:
                for c in range(col, n + 1):
                    rows[r][c] -= factor * rows[col][c]
    solution = [0.0] * n
    for r in reversed(range(n)):
        tail = math.fsum(rows[r][c] * solution[c] for c in range(r + 1, n))
        solution[r] = (rows[r][n] - tail) / rows[r][r]
    return solution


def _svd(jac: List[List[float]]) -> Tuple[List[float], List[List[float]]]:
    """
    Singular values and right singular vectors of a tall matrix, by one-sided
    (Hestenes) Jacobi rotations.

    Works on `jac` itself rather than on ``jac^T jac``, whose condition number
    is the square of `jac`'s: that is what keeps the rank test meaningful when
    the parameters are poorly determined.  Returns ``(s, v)`` with ``v[k][i]``
    the k-th component of the i-th singular vector.
    """
    n = len(jac[0])
    columns = [list(col) for col in zip(*jac)]
    v = [[1.0 if i == k else 0.0 for i in range(n)] for k in range(n)]
    for _sweep in range(60):
        rotated = False
        for p in range(n - 1):
            for q in range(p + 1, n):
                alpha = _dot(columns[p], columns[p])
                beta = _dot(columns[q], columns[q])
                gamma = _dot(columns[p], columns[q])
                if gamma == 0.0 or abs(gamma) <= 1e-15 * math.sqrt(alpha
                                                                    * beta):
                    continue
                rotated = True
                zeta = (beta - alpha) / (2.0 * gamma)
                t = math.copysign(1.0, zeta) / (abs(zeta)
                                                + math.sqrt(1.0 + zeta * zeta))
                c = 1.0 / math.sqrt(1.0 + t * t)
                s = c * t
                up, uq = columns[p], columns[q]
                for k in range(len(up)):
                    a, b = up[k], uq[k]
                    up[k], uq[k] = c * a - s * b, s * a + c * b
                for row in v:
                    a, b = row[p], row[q]
                    row[p], row[q] = c * a - s * b, s * a + c * b
        if not rotated:
            break
    return [math.sqrt(_dot(col, col)) for col in columns], v


# ------------------------------------------------------- starting points
def _first_primes(count: int) -> List[int]:
    primes: List[int] = []
    candidate = 2
    while len(primes) < count:
        if all(candidate % p for p in primes if p * p <= candidate):
            primes.append(candidate)
        candidate += 1
    return primes


def _halton(n_points: int, ndim: int, rng: random.Random
            ) -> List[List[float]]:
    """
    `n_points` quasi-random points in the unit cube: a Halton sequence under a
    random Cranley-Patterson shift.

    Low-discrepancy points cover the box far more evenly than independent
    uniform draws, which is the property the screening needs — no region of
    the search box goes unsampled by bad luck.  The shift comes from `rng`, so
    different seeds give different (equally even) point sets.
    """
    bases = _first_primes(ndim)
    shifts = [rng.random() for _ in range(ndim)]
    points = []
    for index in range(1, n_points + 1):
        point = []
        for base, shift in zip(bases, shifts):
            value, scale, i = 0.0, 1.0 / base, index
            while i:
                i, digit = divmod(i, base)
                value += digit * scale
                scale /= base
            point.append((value + shift) % 1.0)
        points.append(point)
    return points


# ------------------------------------------------------------ local search
#: Finite-difference steps, relative to max(1, |x|): the cube root of machine
#: epsilon balances truncation against rounding for a central difference, the
#: square root for a one-sided one (used only against a bound).
_CENTRAL_STEP = 2.220446049250313e-16 ** (1.0 / 3.0)
_ONE_SIDED_STEP = 2.220446049250313e-16 ** 0.5
#: Convergence tolerances: relative change in chi^2, and in the parameters.
_FTOL = 1e-15
_XTOL = 1e-15
#: Local-search iteration limit, per free parameter.
_ITERATIONS_PER_PARAMETER = 100


def _jacobian(fun, x: List[float], lower: List[float], upper: List[float]
              ) -> List[List[float]]:
    """Finite-difference Jacobian, central where both sides are in bounds and
    one-sided (pointing inward) against a bound."""
    columns = []
    for j, xj in enumerate(x):
        h = _CENTRAL_STEP * max(1.0, abs(xj))
        if lower[j] <= xj - h and xj + h <= upper[j]:
            plus, minus = list(x), list(x)
            plus[j], minus[j] = xj + h, xj - h
            r_plus, r_minus = fun(plus), fun(minus)
            width = plus[j] - minus[j]
        else:
            h = _ONE_SIDED_STEP * max(1.0, abs(xj))
            plus, minus = list(x), list(x)
            if xj + h <= upper[j]:
                plus[j] = xj + h
            else:
                minus[j] = xj - h
            r_plus, r_minus = fun(plus), fun(minus)
            width = plus[j] - minus[j]
        columns.append([(a - b) / width for a, b in zip(r_plus, r_minus)])
    return [list(row) for row in zip(*columns)]


@dataclass
class _LocalFit:
    x: List[float]
    cost: float                 # 0.5 * chi^2
    jac: List[List[float]]
    active: List[bool]          # held at a bound at the end
    success: bool
    message: str


def _levenberg_marquardt(fun, x0: List[float], lower: List[float],
                         upper: List[float], max_iterations: int) -> _LocalFit:
    """
    Minimize ``0.5 * sum(fun(x)**2)`` within box bounds by Levenberg-Marquardt.

    Each step solves the damped Gauss-Newton system
    ``(J^T J + mu * diag(J^T J)) step = -J^T r``.  The diagonal scaling makes
    the search indifferent to the units of each parameter, as scipy's
    ``x_scale="jac"`` did, and the damping is adapted by Nielsen's rule.
    Bounds are handled by an active set: a parameter sitting on a bound with
    the gradient pushing it outward is held there for that step, and the
    others are solved for without it; any step that would leave the box is
    clipped back to it.
    """
    n = len(x0)
    x = [min(max(v, lo), hi) for v, lo, hi in zip(x0, lower, upper)]
    r = fun(x)
    cost = 0.5 * _dot(r, r)
    mu: Optional[float] = None
    nu = 2.0
    active = [False] * n

    def finish(success: bool, message: str) -> _LocalFit:
        return _LocalFit(x, cost, _jacobian(fun, x, lower, upper), active,
                         success, message)

    for _iteration in range(max_iterations):
        if cost == 0.0:
            return finish(True, "chi^2 is zero")
        jac = _jacobian(fun, x, lower, upper)
        grad = [_dot([row[j] for row in jac], r) for j in range(n)]
        normal = [[_dot([row[j] for row in jac], [row[k] for row in jac])
                   for k in range(n)] for j in range(n)]
        active = [(x[j] <= lower[j] and grad[j] > 0)
                  or (x[j] >= upper[j] and grad[j] < 0) for j in range(n)]
        free = [j for j in range(n) if not active[j]]
        if not free:
            return finish(True, "every parameter is held at a bound")
        if max(abs(grad[j]) * math.sqrt(normal[j][j]) for j in free) == 0.0:
            return finish(True, "the gradient is zero")
        diag = {j: normal[j][j] if normal[j][j] > 0 else 1.0 for j in free}
        if mu is None:
            mu = 1e-3       # relative to diag(J^T J), so dimensionless
        while True:
            system = [[normal[j][k] + (mu * diag[j] if j == k else 0.0)
                       for k in free] for j in free]
            solved = _solve(system, [-grad[j] for j in free])
            if solved is None:
                mu *= nu
                nu *= 2.0
                if not math.isfinite(mu) or mu > 1e300:
                    return finish(True, "no step decreases chi^2")
                continue
            trial = list(x)
            for j, delta in zip(free, solved):
                trial[j] = min(max(x[j] + delta, lower[j]), upper[j])
            step = [t - v for t, v in zip(trial, x)]
            if math.sqrt(_dot(step, step)) <= _XTOL * (
                    _XTOL + math.sqrt(_dot(x, x))):
                return finish(True, "the step fell below tolerance")
            r_trial = fun(trial)
            cost_trial = 0.5 * _dot(r_trial, r_trial)
            if cost_trial < cost:
                predicted = -(_dot(grad, step) + 0.5 * _dot(
                    step, [_dot(row, step) for row in normal]))
                rho = (cost - cost_trial) / predicted if predicted > 0 else 1.0
                mu *= max(1.0 / 3.0, 1.0 - (2.0 * rho - 1.0) ** 3)
                nu = 2.0
                decrease = cost - cost_trial
                x, r, cost = trial, r_trial, cost_trial
                if decrease <= _FTOL * cost:
                    return finish(True, "chi^2 stopped decreasing")
                break
            mu *= nu
            nu *= 2.0
            if not math.isfinite(mu) or mu > 1e300:
                return finish(True, "no step decreases chi^2")
    return finish(False, f"stopped after {max_iterations} iterations "
                         "without converging")


# ----------------------------------------------------------------- fit
def fit_least_squares(
    pairs: Iterable[Any],
    chronology: Chronology = DEFAULT_CHRONOLOGY,
    fixed_params: Optional[Mapping[str, float]] = None,
    initial_guess: Optional[Mapping[str, float]] = None,
    n_starts: Optional[int] = None,
    n_screen: Optional[int] = None,
    seed: int = 0,
    params_class: type = GeneralModelParams,
    model_class: type = GeneralModel,
) -> LeastSquaresResult:
    """
    Fit the model to a list of matched date pairs of any length.

    Args:
        pairs: The matched date pairs.  Each is ``(young_age, secular_age)``,
            ``(young_age, secular_age, uncertainty)`` or the same with a
            trailing label — as a tuple, a mapping with those keys, or a
            `card.config.Constraint`.  `young_age` is an AGE (years before
            present).  Give every pair an uncertainty or none: without them
            the fit weights each pair by its own secular age.
        chronology: Chronology the ages are measured against; its present
            DATE is where forward ages are evaluated, and its age of the Earth
            bounds the date parameters.
        fixed_params: Parameters to pin, in **linear** units.  Everything
            fittable that is not here is free.  Defaults to
            `flood_only_fixed_params(chronology)` — `lambda_F`, `k_F`, `k_PF`
            free.
        initial_guess: Optional extra starting point, in **linear** units,
            naming every free parameter.  It is tried first, alongside the
            multi-start set.
        n_starts: Number of local searches besides the ones started at
            `initial_guess` and the spec defaults.  Half start at the best
            screened points, half at uniform random ones.  Defaults to
            ``max(16, 8 * n_free)``.
        n_screen: Number of quasi-random points chi^2 is evaluated at to pick
            the screened starts.  Defaults to a power of two no smaller than
            ``256 * n_free`` (1024 for the flood-only fit); 0 skips screening
            and makes every start random.
        seed: Seed for the local generator that places the starts.  Same
            inputs and seed, same answer.
        params_class: Parameter dataclass carrying ParamSpec metadata.
        model_class: Model built from those parameters.

    Returns:
        LeastSquaresResult — the best fit across all starts.

    Raises:
        ValueError: If the pairs are malformed, if there are fewer pairs than
            free parameters (the minimum would not be unique — pin more, or use
            MCMC, whose priors regularize it), if nothing is free, or if
            `initial_guess` does not match the free parameters.
    """
    present = float(chronology.present_date)
    rows, weighting = _coerce_pairs(pairs, present)

    fixed = dict(flood_only_fixed_params(chronology) if fixed_params is None
                 else fixed_params)
    specs = parameter_specs(params_class)
    for name, spec in specs.items():
        if not spec.is_fittable and name not in fixed:
            fixed[name] = spec.default          # lambda_bg
    free, _ = split_fixed_and_free(params_class, fixed)
    ndim = len(free)
    if ndim == 0:
        raise ValueError("every parameter is fixed; there is nothing to fit.")
    if len(rows) < ndim:
        raise ValueError(
            f"{len(rows)} matched pair(s) cannot determine {ndim} free "
            f"parameters ({', '.join(free)}): the least-squares minimum would "
            "not be unique.  Pin more parameters in fixed_params, add pairs, "
            "or use MCMC (card fit), whose priors make the problem well posed."
        )

    log_scale = tuple(specs[name].log_scale for name in free)
    bounds = bounds_for_chronology(params_class, chronology)
    lower, upper = [], []
    for name, is_log in zip(free, log_scale):
        lo, hi = bounds[name]
        if is_log:
            lo = math.log10(lo) if lo > 0 else LOG10_FLOOR
            hi = math.log10(hi)
        lower.append(float(lo))
        upper.append(float(hi))

    def to_values(theta) -> Dict[str, float]:
        return {name: (10.0 ** float(x) if is_log else float(x))
                for name, x, is_log in zip(free, theta, log_scale)}

    def build(theta):
        return model_class(params_class(**fixed, **to_values(theta)))

    ages = [row[0] for row in rows]
    targets = [row[1] for row in rows]
    sigmas = [row[2] for row in rows]

    def residuals(theta) -> List[float]:
        try:
            model = build(theta)
            return [(model.forward_age(age, present) - target) / sigma
                    for age, target, sigma in zip(ages, targets, sigmas)]
        except ValueError:
            # Outside the model's support (mis-ordered dates and the like) —
            # the same narrow catch MCMCFitter.log_likelihood uses, so any
            # other exception is a bug and surfaces.
            return [_REJECTED_RESIDUAL] * len(ages)

    def chi2(theta) -> float:
        r = residuals(theta)
        return _dot(r, r)

    # --- starting points: the caller's, the spec defaults, then a seeded set.
    starts: List[List[float]] = []
    if initial_guess is not None:
        missing = set(free) - set(initial_guess)
        unknown = set(initial_guess) - set(free)
        if missing or unknown:
            raise ValueError(
                f"initial_guess must name every free parameter and nothing "
                f"else.  Free: {list(free)}; missing: {sorted(missing)}; "
                f"unexpected: {sorted(unknown)}."
            )
        starts.append([
            math.log10(max(float(initial_guess[name]), 10.0 ** LOG10_FLOOR))
            if is_log else float(initial_guess[name])
            for name, is_log in zip(free, log_scale)
        ])
    starts.append([
        math.log10(specs[name].default) if is_log and specs[name].default > 0
        else (LOG10_FLOOR if is_log else float(specs[name].default))
        for name, is_log in zip(free, log_scale)
    ])
    n_local = max(16, 8 * ndim) if n_starts is None else int(n_starts)
    if n_local < 0:
        raise ValueError(f"n_starts must be >= 0, got {n_starts!r}")
    if n_screen is None:
        n_screen = 1 << max(9, math.ceil(math.log2(256 * ndim)))
    elif n_screen < 0:
        raise ValueError(f"n_screen must be >= 0, got {n_screen!r}")
    rng = random.Random(seed)
    start_lower = [max(lo, hi - START_DECADES) if is_log else lo
                   for lo, hi, is_log in zip(lower, upper, log_scale)]
    span = [hi - lo for lo, hi in zip(start_lower, upper)]

    def place(unit: List[float]) -> List[float]:
        return [lo + w * u for lo, w, u in zip(start_lower, span, unit)]

    n_screened = min(n_local // 2, n_screen) if n_screen else 0
    if n_screened:
        points = [place(u) for u in _halton(int(n_screen), ndim, rng)]
        scores = [chi2(p) for p in points]
        ranked = sorted(range(len(points)), key=scores.__getitem__)
        starts.extend(points[i] for i in ranked[:n_screened])
    starts.extend(place([rng.random() for _ in range(ndim)])
                  for _ in range(n_local - n_screened))

    best: Optional[_LocalFit] = None
    costs = []
    for start in starts:
        fit = _levenberg_marquardt(residuals, start, lower, upper,
                                   _ITERATIONS_PER_PARAMETER * ndim)
        costs.append(2.0 * fit.cost)
        if best is None or fit.cost < best.cost:
            best = fit
    assert best is not None   # there is always the spec-default start

    chi_squared = float(2.0 * best.cost)
    n_at_best = sum(
        1 for c in costs
        if (c <= _ZERO_CHI2 and chi_squared <= _ZERO_CHI2)
        or abs(c - chi_squared) <= _SAME_MINIMUM_RTOL * max(chi_squared,
                                                            _ZERO_CHI2)
    )

    # --- uncertainty from the curvature at the minimum (Gauss-Newton):
    # covariance = pinv(J^T J), built from the SVD of J itself.
    singular, vectors = _svd(best.jac)
    s_max = max(singular)
    kept = [i for i, s in enumerate(singular)
            if s_max > 0 and s * s > 1e-15 * s_max * s_max]
    covariance = [[math.fsum(vectors[j][i] * vectors[k][i] / singular[i] ** 2
                             for i in kept) for k in range(ndim)]
                  for j in range(ndim)]
    dof = len(rows) - ndim
    if weighting == "relative":
        # No error bars were given, so the scatter about the fit is the only
        # estimate of them: scale by the reduced chi^2, and admit there is
        # none when the fit is exactly determined.
        scale = chi_squared / dof if dof > 0 else math.nan
        covariance = [[value * scale for value in row] for row in covariance]
    std = [math.sqrt(max(covariance[j][j], 0.0))
           if not math.isnan(covariance[j][j]) else math.nan
           for j in range(ndim)]
    # A direction the data do not see at all has a zero singular value; the
    # pseudo-inverse reports it as zero variance, which would read as perfect
    # knowledge.
    if min(singular) <= 1e-12 * max(s_max, 1e-300):
        std = [math.nan] * ndim

    theta = best.x
    model = build(theta)
    params = to_values(theta)
    predicted = tuple(model.forward_age(age, present) for age in ages)
    # The search can stop a hair inside a bound the data push against, so
    # check the distance as well as whether it was held there.
    at_bounds = tuple(
        name for name, held, x, lo, hi in zip(
            free, best.active, theta, lower, upper)
        if held or x - lo <= _AT_BOUND_FRACTION * (hi - lo)
        or hi - x <= _AT_BOUND_FRACTION * (hi - lo)
    )

    return LeastSquaresResult(
        lambda_F=model.params.lambda_F,
        k_PF=model.params.k_PF,
        model=model,
        flood_date=model.params.t_F,
        residuals=tuple(p / t - 1.0 for p, t in zip(predicted, targets)),
        k_F=model.params.k_F,
        flood_duration=model.params.t_F2 - model.params.t_F,
        params=params,
        free_param_names=tuple(free),
        log_scale=log_scale,
        theta=tuple(float(x) for x in theta),
        std_errors={name: float(s) for name, s in zip(free, std)},
        covariance=tuple(tuple(float(v) for v in row) for row in covariance),
        predicted=predicted,
        normalized_residuals=tuple(
            (p - t) / s for p, t, s in zip(predicted, targets, sigmas)),
        chi_squared=chi_squared,
        n_pairs=len(rows),
        weighting=weighting,
        at_bounds=at_bounds,
        n_starts=len(starts),
        n_starts_at_best=n_at_best,
        success=bool(best.success),
        message=str(best.message),
    )
