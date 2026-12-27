"""
The Python side of the worker boundary.

Deliberately thin: dicts in, dicts out. Everything of substance lives in
`card`, which is already tested, so there is no second implementation of the
model to keep in sync — that is the entire reason for running the real package
in the browser instead of porting it.

Kept as a real .py file rather than a string inside the worker so it is
lintable, diffable, and importable from pytest.

Naming follows the package's rule: `_age` is an AGE (years before present),
`_date` is a DATE (years after Day 1 of Creation).
"""

from __future__ import annotations

import json
import warnings
from datetime import datetime
from typing import Any, Dict, List

from card.calibrate import solve_flood_rate
from card.chronology import Chronology
from card.models import GeneralModel, GeneralModelParams
from card.series import SeriesConstraint, sample_ages, to_csv
from card import ranges
from card.parameters import (
    parameter_specs,
    split_fixed_and_free,
    to_json_schema,
)

__all__ = ["calibrate", "series", "lambda_history", "geologic_column",
           "forward_age", "inverse_age", "map_intervals", "series_csv",
           "ranges_csv", "schema", "environment"]


#: Relative offset used to place a sample just past a discontinuity.  Large
#: enough to survive being rounded to 9 significant figures for the file, small
#: enough to be invisible on a chart spanning thousands of years (~0.0002 yr at
#: the Flood).
_STEP_EPSILON = 1e-7


def _just_after(date: float) -> float:
    """The smallest DATE past `date` that still round-trips through the file."""
    return date * (1.0 + _STEP_EPSILON) if date > 0.0 else _STEP_EPSILON


def _chronology(spec: Dict[str, Any]) -> Chronology:
    return Chronology(
        age_of_earth=float(spec["ageOfEarth"]),
        flood_start_date=float(spec["floodStartDate"]),
        flood_end_date=float(spec["floodEndDate"]),
        ice_age_end_date=float(spec["iceAgeEndDate"]),
    )


def _ok(payload: Dict[str, Any], captured: List[warnings.WarningMessage]) -> str:
    """
    Wrap a successful result, carrying any warnings through to the UI.

    `GeneralModelParams` warns rather than raises for two conditions — a Flood
    longer than 2 years, and a non-unit lambda_bg. Those are exactly the things
    a user fiddling with sliders should see, and dropping them on the floor
    would make the browser quieter than the CLI about the same input.
    """
    payload["warnings"] = [str(w.message) for w in captured]
    return json.dumps(payload)


def _error(exc: Exception) -> str:
    """
    Surface the package's own prose.

    `card` raises ValueError with messages written for a human — they explain
    the DATE/AGE distinction, why a rate below 1 is meaningless, and so on.
    Re-wording them here would be strictly worse.
    """
    return json.dumps({
        "error": {"type": type(exc).__name__, "message": str(exc)},
    })


def calibrate(request_json: str) -> str:
    """Solve the flood-only model against the two matched date pairs."""
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        overrides = request.get("overrides") or {}

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            # Three matched pairs: the Flood's onset at the pre-Flood contact,
            # its end a year later at the selected post-Flood contact, and the
            # end of the Ice Age well into the relaxation.  All three AGEs come
            # from the chronology -- solve_flood_rate reads them there, so
            # passing anything else would silently solve a different problem.
            #
            # This has to stay in step with web/tools/generate_precomputed.py:
            # the two sources answer the same questions, and the live suite
            # fails loudly if they drift.
            flood_age = chronology.flood_start_age
            second_age = chronology.flood_end_age
            result = solve_flood_rate(
                pre_flood_secular_age=float(request["floodStartSecularAge"]),
                post_flood_secular_age=float(request["postFloodSecularAge"]),
                ice_age_secular_age=float(request["iceAgeSecularAge"]),
                chronology=chronology,
            )
            params = result.model.params

            # Overrides apply on top of the solve.
            if overrides:
                merged = params.to_dict()
                merged.update({k: float(v) for k, v in overrides.items()})
                params = GeneralModelParams.from_dict(merged)

            model = GeneralModel(params)
            present = chronology.present_date

            # Residuals are recomputed against the model actually in hand, not
            # taken from the solve.  Once a reader can move lambda_F, k_F or
            # k_PF, the solve's residuals describe a model that is no longer on
            # screen: they would report machine precision while the curve misses
            # every constraint it was fitted to.  (This was safe when only the
            # Creation-week parameters could be overridden, because neither
            # enters a constraint -- every constraint age maps to a formation
            # DATE at or after t_F.  Free parameters ended that.)
            targets = (
                (flood_age, float(request["floodStartSecularAge"])),
                (second_age, float(request["postFloodSecularAge"])),
                (chronology.ice_age_end_age, float(request["iceAgeSecularAge"])),
            )
            residuals = [model.forward_age(age, present) / target - 1.0
                         for age, target in targets]

            return _ok({
                "params": params.to_dict(),
                "residuals": residuals,
                "maxAbsResidual": max(abs(r) for r in residuals),
                "maxSecularAge": model.max_secular_age(present),
                "floodDate": result.flood_date,
                "floodStartAge": chronology.flood_start_age,
                "postFloodBoundaryAge": second_age,
                "iceAgeEndAge": chronology.ice_age_end_age,
                # Pinned by continuity, not free: what the in-Flood exponential
                # has fallen to by t_F2, and where the post-Flood one starts.
                "lambdaF2": params.lambda_F2,
            }, caught)
    except Exception as exc:  # noqa: BLE001 — the boundary reports, never crashes
        return _error(exc)


def series(request_json: str) -> str:
    """
    Sample the calibrated curve on a log-spaced grid.

    Breakpoints and constraint ages are unioned in for the same reason the
    generator does it: without them the Flood discontinuity draws as a diagonal
    and the calibration anchors are interpolated rather than exact.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        params = GeneralModelParams.from_dict(request["params"])
        model = GeneralModel(params)
        present = chronology.present_date
        n = max(2, int(request.get("points", 400)))

        # The grid is `card.series.sample_ages`, not a second copy of it: the
        # chart and the CSV download must sample the same model the same way,
        # and a duplicate here is exactly the drift this repo keeps hitting.
        ordered = sample_ages(model, chronology, n,
                              anchors=request.get("anchors", []))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            secular = [model.forward_age(age, present) for age in ordered]
            return _ok({"trueAge": ordered, "secularAge": secular}, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def lambda_history(request_json: str) -> str:
    """
    Sample lambda(t) against DATE — the decay-rate history.

    Mirrors `card.plotting.plot_lambda_history`: linear in DATE from 0 to the
    present, log in lambda.  This is the one curve whose x axis is a DATE
    (years after Day 1 of Creation) rather than an AGE, and a UI must say so.

    Unlike the age curve, this one is genuinely discontinuous: `forward_age` is
    the integral of a bounded rate and so is continuous, but lambda itself
    steps at t_c, t_F and t_F2.  Each breakpoint therefore needs *two* samples —
    one at the breakpoint and one just after it — or a chart draws the Flood as
    a diagonal ramp instead of a jump.  `lambda_func` uses `<=`, so the value
    at a breakpoint belongs to the earlier region and the partner sample has to
    be on the later side.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        params = GeneralModelParams.from_dict(request["params"])
        model = GeneralModel(params)
        present = chronology.present_date
        n = max(2, int(request.get("points", 400)))

        step = present / (n - 1)
        grid = {i * step for i in range(n)}
        grid.update({0.0, present})
        for date in model.breakpoints():
            if 0.0 <= date <= present:
                grid.add(date)
                after = _just_after(date)
                if after <= present:
                    grid.add(after)
                # A linear grid cannot resolve either relaxation.  k_F reaches
                # ~10/yr, so the in-Flood drop is over inside the Flood year,
                # while a 400-point grid over six millennia samples every
                # fifteen years.  Log-spaced points from each breakpoint
                # capture the shape for any decay constant, which matters more
                # now that k_F and k_PF differ by three orders of magnitude.
                span = present - date
                if span > 0:
                    lo = max(1e-4, span * 1e-9)
                    steps = 120
                    ratio = (span / lo) ** (1.0 / (steps - 1))
                    grid.update(date + lo * ratio ** i for i in range(steps))

        ordered = sorted(grid)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            rates = [model.lambda_func(t) for t in ordered]
            return _ok({
                "date": ordered,
                "lambda": rates,
                # Handed over so a chart can mark the Flood without
                # re-deriving it from the parameters.
                "floodStartDate": params.t_F,
                "floodEndDate": params.t_F2,
                "presentDate": present,
            }, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def geologic_column(request_json: str) -> str:
    """
    Each chronostratigraphic unit's secular span, as a young-earth duration.

    The unit catalogue is passed in rather than read from a file: the browser
    already has it, and `card` has no business knowing about the ICS chart.

    Durations are *differences* of inverse ages, and the older units differ
    only in the fourth or fifth significant figure — which is why the
    precomputed layer cannot approximate this view and ships exact numbers
    instead.  The same reasoning is why this returns durations rather than
    endpoints for the caller to subtract.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        model = GeneralModel(GeneralModelParams.from_dict(request["params"]))
        present = chronology.present_date
        max_secular = model.max_secular_age(present)

        rows: List[Dict[str, Any]] = []
        younger_secular = 0.0
        younger_true = 0.0
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            for unit in request["units"]:
                base_secular = float(unit["baseSecularAge"])
                row: Dict[str, Any] = {
                    "name": unit["name"],
                    "rank": unit.get("rank", "period"),
                    "baseSecularAge": base_secular,
                    "topSecularAge": younger_secular,
                }
                if base_secular <= max_secular:
                    base_true = model.inverse_age(base_secular, present)
                    duration = base_true - younger_true
                    row.update({
                        "inRange": True,
                        "baseTrueAge": base_true,
                        "topTrueAge": younger_true,
                        "durationTrue": duration,
                        "acceleration": ((base_secular - younger_secular) / duration
                                         if duration > 0 else None),
                    })
                    younger_true = base_true
                else:
                    row["inRange"] = False
                younger_secular = base_secular
                rows.append(row)
            return _ok({"units": rows, "maxSecularAge": max_secular}, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def forward_age(request_json: str) -> str:
    """Apparent secular age for a true age."""
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        model = GeneralModel(GeneralModelParams.from_dict(request["params"]))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            value = model.forward_age(float(request["trueAge"]),
                                      chronology.present_date)
            return _ok({"value": value}, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def inverse_age(request_json: str) -> str:
    """True age that would appear as the given secular age."""
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        model = GeneralModel(GeneralModelParams.from_dict(request["params"]))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            value = model.inverse_age(float(request["secularAge"]),
                                      chronology.present_date)
            return _ok({"value": value}, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def _pair(values):
    return None if values is None else list(values)


def _dataset(dataset: Dict[str, Any]) -> ranges.IntervalDataset:
    """
    A browser-parsed dataset, rebuilt as the package's own.

    The rows arrive in years and camelCase, as `ranges.ts` parsed them, and
    are validated again by `IntervalDataset`, because the package does not
    trust its callers.  `source` is carried through as the browser read it.
    """
    source = dataset.get("source")
    return ranges.IntervalDataset(
        label=str(dataset.get("label") or "dataset"),
        rank=dataset.get("rank"),
        group_rank=dataset.get("groupRank"),
        clade_extinct=bool(dataset.get("cladeExtinct", False)),
        unit=str(dataset.get("unit", "yr")),
        source=source if isinstance(source, dict) else None,
        intervals=tuple(
            ranges.Interval(
                label=row["label"],
                group=row.get("group"),
                id=row.get("id"),
                extant=row.get("extant"),
                occurrences=row.get("occurrences"),
                fad_early=row["fadEarly"],
                fad_late=row["fadLate"],
                lad_early=row["ladEarly"],
                lad_late=row["ladLate"],
            )
            for row in dataset["intervals"]
        ),
    )


def _generated(stamp: Any) -> "datetime | None":
    """The header timestamp, from the ISO string the browser sends."""
    return (datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if stamp else None)


def map_intervals(request_json: str) -> str:
    """
    Fossil ranges -- any labelled secular-age intervals -- in young-earth time.

    `card.ranges` does all of it: the mapping under a range policy, the window
    the data needs, and the rate bins.  The browser's precomputed layer has a
    TypeScript port of the window and bin logic, which the live suite holds to
    exactly this output.

    The intervals arrive in years, already parsed and validated by the
    browser, and are validated again here by `IntervalDataset`, because the
    package does not trust its callers.  Only numbers come back, one row per
    interval in input order: the labels, groups and ids are the caller's
    already, and for the 2,836 ammonoid genera echoing them would roughly
    double the payload crossing the worker boundary.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        model = GeneralModel(GeneralModelParams.from_dict(request["params"]))
        intervals = _dataset(request["dataset"]).intervals

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            mapped = ranges.map_intervals(
                model, chronology, intervals,
                str(request.get("policy", "midpoint")))
            window = ranges.window_for(
                mapped, chronology, str(request.get("extent", "data")))
            bins = ranges.rate_bins(
                mapped, chronology,
                flood_bins=(ranges.FLOOD_BINS
                            if chronology.flood_duration > 0 else ()))
            return _ok({
                "intervals": [{
                    "fadSecularAge": m.fad_secular_age,
                    "ladSecularAge": m.lad_secular_age,
                    "inRange": m.in_range,
                    "fadTrueAge": m.fad_true_age,
                    "ladTrueAge": m.lad_true_age,
                    "fadBracketTrue": _pair(m.fad_bracket_true),
                    "ladBracketTrue": _pair(m.lad_bracket_true),
                    "durationTrue": m.duration_true,
                    "acceleration": m.acceleration,
                } for m in mapped],
                "window": {
                    "extent": window.extent,
                    "layout": window.layout,
                    "trueAgeSpan": list(window.true_age_span),
                    "floodDays": _pair(window.flood_days),
                    "postFloodYears": _pair(window.post_flood_years),
                    "floodScale": window.flood_scale,
                    "postFloodScale": window.post_flood_scale,
                    "visible": window.visible,
                    "clippedOld": window.clipped_old,
                    "clippedYoung": window.clipped_young,
                    "outOfRange": window.out_of_range,
                    "preFlood": window.pre_flood,
                    "inFlood": window.in_flood,
                    "postFlood": window.post_flood,
                },
                "bins": [{
                    "phase": b.phase,
                    "lo": b.lo,
                    "hi": b.hi,
                    "originations": b.originations,
                    "extinctions": b.extinctions,
                    "originationRate": b.origination_rate,
                    "extinctionRate": b.extinction_rate,
                    "standingDiversity": b.standing_diversity,
                    "medianDuration": b.median_duration,
                    "turnoverResolved": b.turnover_resolved,
                } for b in bins],
                "constants": {
                    "daysPerYear": ranges.DAYS_PER_YEAR,
                    "boundaryRtol": ranges.BOUNDARY_RTOL,
                },
            }, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def series_csv(request_json: str) -> str:
    """
    The downloadable time series, as CSV.

    Goes through `card.series.to_csv`, which is also what `card series`
    calls -- so a file downloaded here and one produced by the CLI are
    byte-identical for the same model, grid and timestamp.  The live suite
    asserts exactly that.

    `generated` is accepted rather than read from the clock because it is the
    only value in the file that cannot be derived from the model, and pinning
    it is what makes the comparison above testable.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        params = GeneralModelParams.from_dict(request["params"])
        model = GeneralModel(params)

        generated = _generated(request.get("generated"))

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            text = to_csv(
                model,
                chronology,
                points=int(request.get("points", 2000)),
                constraints=[
                    SeriesConstraint(
                        label=str(c["label"]),
                        true_age=float(c["trueAge"]),
                        secular_age=float(c["secularAge"]),
                        residual=float(c["residual"]),
                    )
                    for c in request.get("constraints", [])
                ],
                description=str(request.get("description", "custom parameters")),
                generated=generated,
            )
            return _ok({"csv": text}, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)



def ranges_csv(request_json: str) -> str:
    """
    The fossil-range download, as CSV: rate bins or every range mapped.

    Goes through `card.ranges.to_csv`, which is also what `card ranges`
    calls, so the bytes match the CLI's for the same model, dataset and
    timestamp; the live suite asserts it, loading the dataset in Python from
    the same file the browser parsed.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        model = GeneralModel(GeneralModelParams.from_dict(request["params"]))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            text = ranges.to_csv(
                model,
                chronology,
                _dataset(request["dataset"]),
                policy=str(request.get("policy", "midpoint")),
                table=str(request.get("table", "bins")),
                constraints=[
                    SeriesConstraint(
                        label=str(c["label"]),
                        true_age=float(c["trueAge"]),
                        secular_age=float(c["secularAge"]),
                        residual=float(c["residual"]),
                    )
                    for c in request.get("constraints", [])
                ],
                description=str(request.get("description", "custom parameters")),
                generated=_generated(request.get("generated")),
            )
            return _ok({"csv": text}, caught)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)

def schema(request_json: str) -> str:
    """
    Parameter metadata for the input form, straight from the package.

    This is the payoff for running real `card` in the browser: add a parameter
    to `GeneralModelParams` and a control appears with no frontend change,
    because the bounds, units, log-scale flags and tooltips all come from the
    `ParamSpec` declared on the dataclass field. Date bounds follow the loaded
    chronology rather than the one frozen in at import time.
    """
    try:
        request = json.loads(request_json)
        chronology = _chronology(request["chronology"])
        fixed = request.get("fixed") or {}

        # Resolve chronology *names* the way run configs do, so a mode can say
        # `t_F: flood_start_date` and stay correct across chronologies.
        resolved: Dict[str, float] = {}
        for name, value in fixed.items():
            if isinstance(value, str):
                resolved[name] = float(getattr(chronology, value))
            else:
                resolved[name] = float(value)

        free, pinned = split_fixed_and_free(GeneralModelParams, resolved)
        specs = parameter_specs(GeneralModelParams)

        return json.dumps({
            "schema": to_json_schema(GeneralModelParams, chronology=chronology),
            "free": list(free),
            "fixed": {name: resolved[name] for name in pinned},
            # `is_fittable` is false when minimum == maximum (lambda_bg), so a
            # UI skips it structurally rather than by a hardcoded exclusion.
            "fittable": [n for n, s in specs.items() if s.is_fittable],
            "warnings": [],
        })
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def environment() -> str:
    """Report what the interpreter loaded — the stdlib-only claim, checked."""
    import sys

    import card

    return json.dumps({
        "python": sys.version.split()[0],
        "cardVersion": card.__version__,
        "numpyLoaded": "numpy" in sys.modules,
        "scipyLoaded": "scipy" in sys.modules,
        "warnings": [],
    })
