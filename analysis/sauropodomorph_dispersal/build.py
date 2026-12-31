#!/usr/bin/env python3
"""
Build the static sauropodomorph dispersal artifact.

Every terrestrial Sauropodomorpha occurrence PaleobioDB holds, gridded into
2-degree cells on reconstructed paleocoordinates, mapped through CARD at two
post-Flood contacts and two chronologies, on the continents as they stood.

**This page reports a null result, deliberately.**  The question it was built
to ask is whether a continent-to-continent pattern emerges inside the Flood
year.  The answer the data gives is that the order in which continents begin
to receive burials spans about as long as the median occurrence's own dating
bracket -- 5.97 days against 5.49 at the K/Pg contact -- and that Africa,
Europe and South America are tied exactly, their earliest pairs sharing one
PaleobioDB stratigraphic bin.  So the page puts that comparison on its face
instead of animating a front that the data cannot support.

The clade was chosen over six others because it is the only well-sampled
terrestrial Mesozoic group whose geography is not dominated by one continent:
no continent holds more than 30% of it, against 50% for non-avian dinosaurs
and 54% for an eight-clade assemblage.  See `sauropodomorph_dispersal_plan.md`.

Run `python analysis/sauropodomorph_dispersal/build.py --check` to confirm the
committed page is exactly what this script produces.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
ROOT = ANALYSIS.parent
DATA = ANALYSIS / "data"
OUT = HERE / "out" / "index.html"
DATA_NAME = "data.json"

OCCURRENCES = DATA / "sauropodomorpha-occs.json"
COASTLINES = DATA / "ammonoid-coastlines.json"
PRESETS = ROOT / "web" / "presets" / "presets.json"

sys.path.insert(0, str(ANALYSIS / "tools"))
import paleomap                                            # noqa: E402

#: The two post-Flood contacts the artifact compares, as `presets.json` keys.
BOUNDARIES = ("kpg", "nq")

#: The chronologies the toggle offers.  `presets.json` marks the Septuagint
#: provisional, which the page repeats rather than presenting them as equals.
CHRONOLOGIES = ("masoretic", "septuagint")

VIEW = {"west": -180.0, "east": 180.0, "south": -90.0, "north": 90.0}
SCALE = 2.2

#: A region with fewer cells than this has its leading edge shown but kept
#: out of the spread.  A first arrival drawn from four cells is noise with a
#: number attached, and including Antarctica (one cell) and the Indian Ocean
#: region (four) would triple the headline figure for free.
MIN_CELLS_FOR_SPREAD = 20

#: A cell whose bracket is wider than this fraction of the window is faded.
WIDE_BRACKET = 0.25

DAYS_PER_YEAR = 365.25

#: The kinds of evidence that require the ground to have been exposed above
#: water, however briefly: an animal has to walk on a surface to leave a
#: trackway, and eggs have to be laid on one.  A bone requires nothing of the
#: sort -- a carcass can be deposited under water, and can have travelled.
#: So these cells say something about water level that the others do not,
#: and the map draws them in their own colours.
EXPOSURE_KINDS = ("track", "nest")

TITLE = "Sauropodomorph burial order in the Flood year"

#: Phanerozoic periods spanned by the clade, as (name, base, top) in Ma,
#: ICS v2023/09.  A boundary age takes the older period: see
#: `paleomap.period_for` for why that is the right side of the line here.
PERIODS = (
    ("Permian", 298.9, 251.902),
    ("Triassic", 251.902, 201.4),
    ("Jurassic", 201.4, 143.1),
    ("Cretaceous", 143.1, 66.0),
)

to_ma = paleomap.to_ma
split_at_antimeridian = paleomap.split_at_antimeridian


def project(lat: float, lng: float) -> Tuple[float, float]:
    return paleomap.project(lat, lng, VIEW, SCALE)


def coast_paths(rings: Sequence[Sequence[Sequence[float]]]) -> List[str]:
    return paleomap.coast_paths(rings, VIEW, SCALE)


def period_for(secular_ma: float) -> Optional[str]:
    return paleomap.period_for(secular_ma, PERIODS)


def nearest_slice(coastlines: Dict[str, Any], secular_ma: float) -> int:
    return paleomap.nearest_slice(coastlines, secular_ma)


# ------------------------------------------------------------ calibration

def chronology_for(key: str, presets: Dict[str, Any]):
    from card.chronology import Chronology

    spec = presets["chronologies"][key]
    return Chronology(
        age_of_earth=float(spec["age_of_earth"]),
        flood_start_date=float(spec["flood_start_date"]),
        flood_end_date=float(spec["flood_end_date"]),
        ice_age_end_date=float(spec["ice_age_end_date"]),
    ), spec


def calibration(key: str, presets: Dict[str, Any], chronology):
    from card.calibrate import solve_flood_rate

    anchors = presets["calibration"]
    spec = presets["post_flood_boundaries"][key]
    result = solve_flood_rate(
        pre_flood_secular_age=float(anchors["flood_start"]["secular_age"]),
        post_flood_secular_age=float(spec["secular_age"]),
        ice_age_secular_age=float(anchors["ice_age_end"]["secular_age"]),
        chronology=chronology,
    )
    return spec["label"], result.model


#: Bins for the burials-per-day strip, in days after the Flood's onset.
FLOOD_DAY_BINS = (0.0, 20.0, 30.0, 40.0, 50.0, 60.0, 75.0, 90.0, 110.0,
                  130.0, 150.0, 170.0, 190.0, 220.0, 260.0, 310.0, 365.25)


def kinds_by_taxon(occ_doc: Dict[str, Any]) -> Dict[str, str]:
    """Which kind of evidence each taxon is, from the raw dataset.

    `card.grid` carries `kind` through unread, so it never reaches an
    `Occurrence`.  Reading it by taxon is sound because the kinds are
    parataxonomic: an ichnogenus names footprints and an oogenus names
    eggshell, so no taxon in this dataset carries two kinds, and the build
    asserts that rather than assuming it.
    """
    kinds: Dict[str, str] = {}
    for row in occ_doc["occurrences"]:
        kind = row.get("kind")
        if kind is None:
            continue
        if kinds.setdefault(row["taxon"], kind) != kind:
            raise SystemExit(
                f"{row['taxon']!r} is recorded as both {kinds[row['taxon']]!r} "
                f"and {kind!r}; the per-taxon lookup is not sound")
    return kinds


def panel(key: str, presets: Dict[str, Any], dataset, coastlines: Dict[str, Any],
          chronology_key: str, kinds: Dict[str, str],
          order: Optional[List[Tuple[float, float]]] = None) -> Dict[str, Any]:
    """Everything one map panel needs, as plain JSON-able values."""
    from card.grid import (arrival_bins, cell_frames, first_arrival_by_label,
                           map_arrivals)
    from card.ranges import days_after_onset

    chronology, chron_spec = chronology_for(chronology_key, presets)
    label, model = calibration(key, presets, chronology)
    arrivals = map_arrivals(model, chronology, dataset)
    frames = cell_frames(arrivals)

    placed = [a for a in arrivals if a.true_age is not None]
    outside = [a for a in placed if a.true_age < chronology.flood_end_age]
    if outside or len(placed) != len(arrivals):
        raise SystemExit(
            f"{chronology_key}/{key}: {len(arrivals) - len(placed)} pairs out "
            f"of range and {len(outside)} outside the Flood year; this clade "
            "was chosen because both contacts place all of it inside")

    taxa_in: Dict[Tuple[float, float], int] = {}
    for arrival in placed:
        pair = (arrival.cell.lat, arrival.cell.lng)
        taxa_in[pair] = taxa_in.get(pair, 0) + 1

    def day_of(true_age: float) -> float:
        return days_after_onset(true_age, chronology)

    # Every instant at which a cell carries evidence that its ground was
    # exposed -- not the first and not a span.  A trackway dates one moment:
    # the animal crossed that surface then.  It says nothing about the next
    # instant, so the mark is drawn at its own step and nowhere else.
    exposure: Dict[Tuple[float, float], List[Dict[str, Any]]] = {}
    for arrival in placed:
        kind = kinds.get(arrival.taxon)
        if kind not in EXPOSURE_KINDS:
            continue
        pair = (arrival.cell.lat, arrival.cell.lng)
        exposure.setdefault(pair, []).append(
            {"age": arrival.true_age, "kind": kind, "taxon": arrival.taxon})

    cells: Dict[Tuple[float, float], Dict[str, Any]] = {}
    for arrival in placed:
        pair = (arrival.cell.lat, arrival.cell.lng)
        current = cells.get(pair)
        # Against the full-precision age, not the rounded one that goes into
        # the page: comparing a candidate with a rounded incumbent lets a
        # later pair displace an earlier one that rounded down to it.
        if current is None or arrival.true_age > current["exact"]:
            width = arrival.bracket_width
            secular = to_ma(arrival.arrival.fad_secular_age)
            cells[pair] = {
                "lat": arrival.cell.lat,
                "lng": arrival.cell.lng,
                "exact": arrival.true_age,
                "day": round(day_of(arrival.true_age), 2),
                "secular": round(secular, 3),
                "period": period_for(secular),
                "taxon": arrival.taxon,
                "region": arrival.label,
                "occurrences": arrival.occurrences,
                "bracket": (None if width is None
                            else round(width * DAYS_PER_YEAR, 2)),
            }
    for pair, cell in cells.items():
        cell["taxa"] = taxa_in[pair]
        marks = exposure.get(pair, [])
        cell["exposureKinds"] = sorted({m["kind"] for m in marks})
        cell["exposureTaxa"] = sorted({m["taxon"] for m in marks})
        del cell["exact"]

    if order is None:
        order = sorted(cells, key=lambda pair: (cells[pair]["lat"], pair[1]))
    else:
        missing = [pair for pair in order if pair not in cells]
        if missing or len(order) != len(cells):
            raise SystemExit(
                f"{chronology_key}/{key}: cells do not match the shared order")
    ordered = [cells[pair] for pair in order]

    steps = []
    for frame in frames:
        secular_ma = to_ma(frame.secular_age)
        index = nearest_slice(coastlines, secular_ma)
        steps.append({
            "secular": round(secular_ma, 3),
            "period": period_for(secular_ma),
            "slice": index,
            "sliceAge": float(coastlines["slices"][index]["age"]),
            "day": round(day_of(frame.true_age), 2),
            "cells": len(frame.entered),
            "ties": frame.ties,
            "occupied": frame.occupied,
        })

    regions = []
    exact_first = {}
    for r in first_arrival_by_label(arrivals):
        exact_first[r.label] = day_of(r.earliest)
        regions.append({
            "region": r.label,
            "cells": r.cells,
            "first": round(day_of(r.earliest), 2),
            "median": round(day_of(r.middle), 2),
            "last": round(day_of(r.latest), 2),
            # The spread is computed from these alone; the rest are shown
            # greyed, because a leading edge drawn from four cells is noise.
            "counted": r.cells >= MIN_CELLS_FOR_SPREAD,
        })

    # Both halves of the comparison are measured on the same population.
    # A region's leading edge is the earliest of its (taxon, cell) PAIRS, so
    # the uncertainty it should be read against is the pairs' bracket, not
    # the brackets of the 340 cells the map draws. Mixing the two made the
    # page quote 5.91 days where the pinned figure is 5.49.
    counted = [exact_first[r["region"]] for r in regions if r["counted"]]
    widths = [a.bracket_width * DAYS_PER_YEAR for a in placed
              if a.bracket_width is not None]
    median_bracket = statistics.median(widths) if widths else None
    spread = max(counted) - min(counted) if len(counted) > 1 else 0.0

    days = [c["day"] for c in ordered]
    day_span = max(max(days) - min(days), 1e-9)

    # Which cells carry exposure evidence at which step. The step order is
    # the same in every panel (the build asserts it), and an arrival lands on
    # the same step whatever the calibration, so this is shared rather than
    # per-panel: only the step's date moves.
    #
    # A step is an instant at which some cell is FIRST occupied, so a later
    # arrival in an already-occupied cell has no step of its own: 208 of the
    # 218 exposure arrivals land exactly on one and the other 10 are snapped
    # to the nearest, by at most 1.71 days against a 5.49-day median dating
    # bracket. `markSnap` records the worst of it so the page can say so.
    index_of = {pair: i for i, pair in enumerate(order)}
    step_days = [s["day"] for s in steps]
    step_marks: List[List[int]] = [[] for _ in steps]
    snap = 0.0
    for pair, marks in exposure.items():
        for mark in marks:
            day = day_of(mark["age"])
            at = min(range(len(step_days)), key=lambda i: abs(step_days[i] - day))
            snap = max(snap, abs(step_days[at] - day))
            step_marks[at].append(index_of[pair])
    step_marks = [sorted(set(s)) for s in step_marks]

    marked = [c for c in ordered if c["exposureKinds"]]
    exposure_days = [s["day"] for i, s in enumerate(steps) if step_marks[i]]
    bins = arrival_bins(arrivals, chronology, flood_bins=FLOOD_DAY_BINS)

    return {
        "key": f"{chronology_key}-{key}",
        "boundary": key,
        "chronology": chronology_key,
        "label": label,
        "boundarySecular": f"{to_ma(float(presets['post_flood_boundaries'][key]['secular_age'])):g} Ma",
        "chronologyLabel": chron_spec["label"],
        "provisional": bool(chron_spec.get("provisional")),
        "floodEndAge": chronology.flood_end_age,
        "floodDays": round(chronology.flood_duration * DAYS_PER_YEAR, 2),
        "cells": ordered,
        "steps": steps,
        "regions": regions,
        "bins": [
            {"phase": b.phase, "lo": b.lo, "hi": b.hi, "unit": b.unit,
             "buried": b.originations, "rate": b.origination_rate}
            for b in bins if b.originations
        ],
        "firstDay": round(min(days), 2),
        "lastDay": round(max(days), 2),
        "daySpan": round(day_span, 4),
        "spread": round(spread, 2),
        "medianBracket": None if median_bracket is None else round(median_bracket, 2),
        "ratio": (None if not median_bracket
                  else round(spread / median_bracket, 2)),
        "countedRegions": len(counted),
        "exposureCells": len(marked),
        "exposureMarks": sum(len(s) for s in step_marks),
        "exposureFirstDay": round(min(exposure_days), 2) if marked else None,
        "exposureLastDay": round(max(exposure_days), 2) if marked else None,
        "exposureInstants": len([s for s in step_marks if s]),
        "markSnap": round(snap, 2),
        "stepMarks": step_marks,
        "wideCells": sum(1 for c in ordered if c["bracket"] is not None
                         and c["bracket"] > WIDE_BRACKET * day_span),
        "order": order,
    }


# -------------------------------------------------------------------- page

SEARCH_TEXT = " ".join("""
Sauropodomorph burial order under the CARD accelerated-decay model: every
terrestrial sauropodomorph occurrence in the Paleobiology Database, gridded
into 2-degree cells on reconstructed paleocoordinates and placed in the Flood
year at two post-Flood contacts, the Cretaceous-Paleogene and the
Neogene-Quaternary, under the Masoretic and Septuagint chronologies. It tests
whether a continent-to-continent dispersal pattern emerges inside the Flood
year, and reports that it does not: the order the continents enter is the
same size as the dating uncertainty behind it.
""".split())


def shared_tables(panels: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The cell and step facts every panel agrees on.

    The mapping is monotone, so a chronology or a contact moves every date
    without reordering anything.  `build` asserts the agreement rather than
    assuming it.
    """
    base = panels[0]
    return {
        # exposureKind and exposureTaxon are shared: which evidence marks a
        # cell does not depend on the calibration, only when it does.
        "cells": [{k: c[k] for k in ("lat", "lng", "taxon", "region",
                                     "occurrences", "taxa", "secular", "period",
                                     "exposureKinds", "exposureTaxa")}
                  for c in base["cells"]],
        "steps": [{k: s[k] for k in ("secular", "period", "slice", "sliceAge",
                                     "cells", "ties", "occupied")}
                  for s in base["steps"]],
        "stepMarks": base["stepMarks"],
    }


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="claude:search" content="__SEARCH__">
<meta name="description" content="__SEARCH__">
<style>
:root {
  --ink: #1b1d21; --muted: #5d6470; --faint: #8b929e; --rule: #dcdfe5;
  --page: #fbfbfc; --card: #ffffff; --sea: #eef3f8; --land: #ded9cf;
  --landline: #c3bcae; --early: #2c5f8a; --late: #c0442c; --warn: #a3321c;
  --signal: #2c5f8a; --noise: #b9b2a6;
  --exp-early: #2f7d4f; --exp-late: #d9a227;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 16px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
        Helvetica, Arial, sans-serif; -webkit-font-smoothing: antialiased; }
main { max-width: 860px; margin: 0 auto; padding: 48px 20px 96px; }
h1 { font-size: 30px; line-height: 1.25; margin: 0 0 12px; letter-spacing: -0.01em; }
h2 { font-size: 20px; margin: 44px 0 10px; letter-spacing: -0.01em; }
h3 { font-size: 15px; margin: 24px 0 8px; }
p { margin: 0 0 14px; }
.lede { font-size: 18px; color: var(--muted); margin-bottom: 28px; }
.note { font-size: 14px; color: var(--muted); }
.card { background: var(--card); border: 1px solid var(--rule);
        border-radius: 10px; padding: 18px 20px; margin: 18px 0; }
.finding { border-left: 3px solid var(--signal); }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: right; padding: 6px 8px; border-bottom: 1px solid var(--rule); }
th:first-child, td:first-child { text-align: left; }
thead th { color: var(--muted); font-weight: 600; font-size: 12px;
           text-transform: uppercase; letter-spacing: 0.04em; }
td { font-variant-numeric: tabular-nums; }
tr.uncounted td { color: var(--faint); }

.toggle { display: flex; margin: 0 0 6px; }
.toggle button { font: inherit; font-size: 14px; padding: 7px 16px;
  cursor: pointer; background: var(--card); color: var(--muted);
  border: 1px solid var(--rule); margin-right: -1px; }
.toggle button:first-child { border-radius: 7px 0 0 7px; }
.toggle button:last-child { border-radius: 0 7px 7px 0; margin-right: 0; }
.toggle button[aria-pressed="true"] { background: var(--ink); color: #fff;
  border-color: var(--ink); }
#chronology-note { font-size: 13px; color: var(--muted); margin: 0 0 22px; }
#chronology-note .provisional { color: var(--warn); }

/* the signal-to-noise panel */
.sn { margin: 10px 0 4px; }
.sn-row { display: grid; grid-template-columns: 170px 1fr 86px;
          align-items: center; gap: 10px; margin-bottom: 8px; }
.sn-row .lbl { font-size: 13px; color: var(--muted); }
.sn-row .val { font-size: 13px; font-variant-numeric: tabular-nums;
               color: var(--ink); }
.sn-bar { height: 16px; border-radius: 3px; }
.sn-bar.signal { background: var(--signal); }
.sn-bar.noise { background: var(--noise); }
.sn-verdict { font-size: 14px; margin-top: 10px; }

.panel { margin: 26px 0 8px; }
.panel-head { display: flex; align-items: baseline; justify-content: space-between;
              gap: 12px; margin-bottom: 8px; flex-wrap: wrap; }
.panel-head h2 { margin: 0; }
.panel-head .where { font-size: 13px; color: var(--faint); }
.map-wrap { background: var(--sea); border: 1px solid var(--rule);
            border-radius: 8px; overflow: hidden; }
svg { display: block; width: 100%; height: auto; }
.coast { fill: var(--land); stroke: var(--landline); stroke-width: 0.5; }
.cell { stroke: rgba(255,255,255,0.6); stroke-width: 0.4; }
/* A mark is a transient event -- most steps have one or two among several
   hundred cells -- so it is drawn a little larger with a dark edge, or a
   reader stepping through would never find it. */
.cell.exposed { stroke: #1b1d21; stroke-width: 1.1; }
.controls { display: flex; align-items: center; gap: 12px; margin: 10px 0 4px; }
.controls button { font: inherit; font-size: 14px; padding: 6px 14px;
  cursor: pointer; background: var(--ink); color: #fff; border: 0;
  border-radius: 6px; min-width: 78px; }
.controls input[type=range] { flex: 1; min-width: 120px; }
.readout { font-size: 14px; color: var(--muted); font-variant-numeric: tabular-nums;
           display: flex; gap: 16px; flex-wrap: wrap; }
.readout b { color: var(--ink); font-weight: 600; }
.strip { display: flex; gap: 2px; align-items: flex-end; height: 42px;
         margin: 12px 0 2px; }
.strip div { flex: 1; background: var(--early); opacity: 0.75;
             border-radius: 1px 1px 0 0; }
.strip-axis { display: flex; justify-content: space-between; font-size: 11px;
              color: var(--faint); }
.legend { display: flex; align-items: center; gap: 10px; font-size: 13px;
          color: var(--muted); margin: 14px 0 0; flex-wrap: wrap; }
.ramp { width: 140px; height: 10px; border-radius: 5px;
        background: linear-gradient(90deg, var(--early), var(--late)); }
.ramp.exposure { background: linear-gradient(90deg, var(--exp-early),
                 var(--exp-late)); }
.swatch { display: inline-block; width: 11px; height: 11px; border-radius: 2px;
          vertical-align: -1px; }
details.caveats { border: 1px solid var(--rule); border-radius: 10px;
                  background: var(--card); padding: 0 20px; margin: 34px 0 18px; }
details.caveats > summary { cursor: pointer; padding: 16px 0; font-weight: 600;
  font-size: 16px; list-style: none; }
details.caveats > summary::-webkit-details-marker { display: none; }
details.caveats > summary::before { content: "\\25B8  "; color: var(--faint); }
details.caveats[open] > summary::before { content: "\\25BE  "; }
details.caveats ol { padding-left: 20px; margin: 0 0 8px; }
details.caveats li { margin-bottom: 10px; font-size: 15px; }
footer { margin-top: 52px; padding-top: 20px; border-top: 1px solid var(--rule);
         font-size: 13px; color: var(--faint); }
footer a { color: var(--muted); }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
@media (max-width: 680px) { .cols { grid-template-columns: 1fr; }
  .sn-row { grid-template-columns: 120px 1fr 72px; } }
</style>
</head>
<body>
<main>
<h1>__TITLE__</h1>
<p class="lede">Every terrestrial sauropodomorph PaleobioDB holds, placed in
the Flood year by the CARD accelerated-decay model, on the continents as the
PALEOMAP reconstruction has them at the time. It asks whether the continents
begin receiving burials in an order — and answers that the order is not
resolved by the data behind it.</p>

<div class="card finding">
<p style="margin:0 0 10px"><strong>The question: does a continent-to-continent
pattern emerge inside the Flood year?</strong> Both post-Flood contacts place
this whole clade inside the Flood, so the question can be put to the Flood
year itself — which neither of the earlier artifacts could do.</p>
<p style="margin:0 0 6px"><strong>The answer: no, and here is why.</strong>
The continents do enter in an order. That order is the same size as the
uncertainty in the dates that produced it.</p>
<div class="sn" id="signal-noise"></div>
<p class="sn-verdict" id="sn-verdict"></p>
</div>

<h2>Chronology</h2>
<div class="toggle" id="chronology-toggle"></div>
<p id="chronology-note"></p>

<div id="panels"></div>

<div class="legend">
  <span>burial</span><span>day 0</span><span class="ramp"></span>
  <span>day 365</span>
  <span>&mdash; a bone: the ground need not have been dry.</span>
</div>
<div class="legend">
  <span><b>tracks or nests</b></span><span>day 0</span>
  <span class="ramp exposure"></span><span>day 365</span>
  <span>&mdash; <b>the ground was exposed</b>.</span>
</div>
<div class="legend">
  <span><span class="swatch" style="background:#ded9cf"></span> land at the
  step&rsquo;s nearest reconstruction</span>
  <span><span class="swatch" style="background:#2c5f8a;opacity:0.45"></span>
  faded: bracket wider than a quarter of the window</span>
  <span><span class="swatch" style="background:#2f7d4f;outline:1px solid #1b1d21"></span>
  a mark is drawn larger and outlined: it is a moment, not a state</span>
</div>

<div class="card">
<p style="margin:0 0 8px"><strong>Why two colour ramps.</strong> A trackway
records an animal walking on a surface and a nest records eggs laid on one,
so both require that surface to have been exposed above water, however
briefly. A bone requires nothing of the sort: a carcass can be deposited
under water, and can have travelled. So the green-to-gold cells say something
about water level that the blue-to-red ones do not.</p>
<p class="note" style="margin:0">__TRACKS__ trackway and __NESTS__ eggshell
occurrences mark <b>__EXPOSURE__ of the __CELLS__ cells</b> (__EXPOSUREPCT__%)
— but only at the step where that evidence sits, never afterwards. A trackway
dates one moment: the animal crossed that surface then. Exposure at that
instant is not exposure at the next, so the mark does not persist, and a cell
can be green at one step and blue again at the following one.
<b data-fill="marks"></b> marks fall on <b data-fill="instants"></b>.</p>
</div>

<h2>When each region begins</h2>
<p class="note">Regions are PaleobioDB's continents, which say where the
<em>outcrop is today</em> — not where it was. Regions with fewer than
__MINCELLS__ cells are greyed and excluded from the spread above: a first
arrival drawn from a handful of cells is noise with a number attached.</p>
<div class="cols" id="regions"></div>

<details class="caveats">
<summary>What this does and does not show</summary>
<div>
<ol>
<li><b>The headline is a null result, not a failure to find one.</b> The
leading edges span <b data-fill="spreadOnly"></b> and the median cell's
dating bracket is <b data-fill="bracketOnly"></b>. Africa, Europe and South
America are tied <em>exactly</em>, because their earliest pairs share one
PaleobioDB stratigraphic bin — which is what a record looks like when every
continent's section starts at the same stratigraphic level.</li>
<li><b>One detail cuts the other way.</b> Asia enters last while having the
most cells. Later arrival with more sampling is the opposite of what a
sampling artifact produces, so that one difference is worth something — and
it is one region out of __COUNTED__, with an error bar as wide as the
effect.</li>
<li><b>The continents are one landmass for most of the window.</b> Africa and
South America sit a fixed 3,435 km apart from 230 to 150 Ma — a distance
across Pangaea, not across ocean — reaching 6,236 km only by 70 Ma. For the
Triassic and most of the Jurassic, "continent to continent" names regions of
a single landmass.</li>
<li><b>The calibration is imposed, not tested.</b> The decay model is solved
from three matched date pairs and then applied. Nothing here is evidence for
the model.</li>
<li><b>This is burial, not range.</b> A cell marks where the Flood is
modelled to have laid a sauropodomorph down — where a carcass came to rest,
possibly after transport, not where the animal lived.</li>
<li><b>Exposure is evidence about one place at one instant, not about the
whole map and not about a span.</b> A trackway says that patch of ground was
out of the water while the animal crossed it; it says nothing about the next
cell, nothing about how long, and nothing about the next step — which is why
the mark is drawn once and not carried forward. The marks run from
<b data-fill="exposureWindow"></b>, so they are not confined to one phase of
the year.</li>
<li><b>A mark is drawn at the nearest step, which is not always its own.</b>
A step is an instant at which some cell is first occupied, so later evidence
in an already-occupied cell has no step of its own: most marks land exactly
on one and the rest are moved by at most <b data-fill="markSnap"></b>,
against a median dating bracket of <b data-fill="bracketOnly"></b>.</li>
<li><b>__CELLS__ cells over eight regions is a sparse map.</b> Empty ground
usually means no sampled terrestrial section, not no animals.
<b data-fill="singleCell"></b> cells take their earliest burial from a single
occurrence.</li>
<li><b>Positions are a model's output at one age.</b> Coordinates are
reconstructed by the GPlates Web Service under PALEOMAP, each occurrence
placed at the midpoint of its own bracket. The coastline is the nearest of
__SLICES__ reconstructions, shown beside each step so the gap is visible.</li>
<li><b>The grid is equal-angle, so cells are not equal-area</b>, and a
paleo-grid inherits that at every latitude a plate has occupied.</li>
</ol>
</div>
</details>

<footer>
<p>Occurrences: <a href="https://paleobiodb.org/">The Paleobiology Database</a>,
CC0 — __OCC_COUNT__ terrestrial occurrences of __TAXA__ genera, retrieved
__OCC_RETRIEVED__.</p>
<p>Reconstruction and coastlines: <a href="https://gws.gplates.org">GPlates Web
Service</a>, PALEOMAP model, data by the EarthByte Group, The University of
Sydney, licensed
<a href="https://creativecommons.org/licenses/by/3.0/">CC BY 3.0</a>. Please
cite the references listed at
<a href="https://www.earthbyte.org/gplates-2-4-software-and-data-sets/">earthbyte.org</a>.
Retrieved __COAST_RETRIEVED__.</p>
<p>Built by <code>analysis/sauropodomorph_dispersal/build.py</code> from the
CARD package__VERSION__. Period boundaries are ICS v2023/09.</p>
</footer>
</main>
<script>
var D = null;

function fmtDay(day) {
  if (day === null || day === undefined) return "\\u2014";
  return day < 100 ? "day " + day.toFixed(1) : "day " + Math.round(day);
}

function view(panel) {
  var cells = D.cells.map(function (cell, i) {
    var bracket = panel.cellBrackets[i];
    return {
      lat: cell.lat, lng: cell.lng, taxon: cell.taxon, region: cell.region,
      occurrences: cell.occurrences, taxa: cell.taxa, period: cell.period,
      secular: cell.secular, day: panel.cellDays[i], bracket: bracket,
      exposureKinds: cell.exposureKinds, exposureTaxa: cell.exposureTaxa,
      wide: bracket !== null && bracket > D.wideBracket * panel.daySpan
    };
  });
  var steps = D.steps.map(function (step, i) {
    return {
      secular: step.secular, period: step.period, slice: step.slice,
      sliceAge: step.sliceAge, cells: step.cells, ties: step.ties,
      occupied: step.occupied, day: panel.stepDays[i]
    };
  });
  return { cells: cells, steps: steps };
}

var state = { chronology: null, step: {}, timer: {} };

// Two ramps, both running dark-cool to light-warm with the day, so time
// still reads inside each family while the families stay apart by hue.
// Blue-to-red is an ordinary burial; green-to-gold means the cell carries a
// trackway or a nest, which needs ground that was exposed above water.
var RAMPS = {
  burial: [[44, 95, 138], [192, 68, 44]],
  exposure: [[47, 125, 79], [217, 162, 39]]
};

function colour(day, ramp) {
  var t = Math.max(0, Math.min(1, day / D.floodDays));
  var pair = RAMPS[ramp || "burial"];
  return "rgb(" + pair[0].map(function (v, i) {
    return Math.round(v + (pair[1][i] - v) * t);
  }).join(",") + ")";
}

function draw(panel, joined, index) {
  var step = joined.steps[index];
  var slice = D.coast[step.slice];
  var size = D.cellDegrees * D.scale;
  var parts = ['<svg viewBox="0 0 ' + D.width + ' ' + D.height + '" role="img" '
    + 'aria-label="' + panel.label + ' at ' + fmtDay(step.day) + '">'];
  parts.push('<rect width="' + D.width + '" height="' + D.height
    + '" fill="var(--sea)"/>');
  for (var p = 0; p < slice.length; p++) {
    parts.push('<path class="coast" d="' + slice[p] + '"/>');
  }
  var shown = 0, marked = 0;
  var here = {};
  (D.stepMarks[index] || []).forEach(function (i) { here[i] = true; });
  for (var c = 0; c < joined.cells.length; c++) {
    var cell = joined.cells[c];
    if (cell.day > step.day + 1e-9) continue;
    shown++;
    // Marked at THIS step only, never from it onwards. A trackway dates one
    // moment -- the animal crossed that surface then -- and says nothing
    // about the next instant, so exposure is not carried forward.
    var exposed = here[c] === true;
    if (exposed) marked++;
    var grow = exposed ? 1.6 : 0;
    var x = (cell.lng - D.view.west) * D.scale - grow;
    var y = (D.view.north - cell.lat - D.cellDegrees) * D.scale - grow;
    var box = size + 2 * grow;
    parts.push('<rect class="cell' + (exposed ? " exposed" : "")
      + '" x="' + x.toFixed(1) + '" y="' + y.toFixed(1)
      + '" width="' + box.toFixed(1) + '" height="' + box.toFixed(1)
      + '" fill="'
      + colour(cell.day, exposed ? "exposure" : "burial") + '"'
      + (cell.wide ? ' opacity="0.45"' : '')
      + '><title>' + cell.taxon + " \\u2014 " + fmtDay(cell.day) + ", "
      + cell.secular + " Ma (" + (cell.period || "?") + "), " + cell.region
      + ", " + cell.occurrences + " occurrence"
      + (cell.occurrences === 1 ? "" : "s")
      + (exposed ? " \\u00b7 " + cell.exposureKinds.join(" and ") + " ("
         + cell.exposureTaxa.join(", ") + "): ground exposed at this step"
         : "")
      + '</title></rect>');
  }
  parts.push("</svg>");

  var top = Math.max.apply(null, panel.bins.map(function (b) { return b.buried; }));
  var strip = panel.bins.map(function (bin) {
    return '<div style="height:' + Math.max(2, 100 * bin.buried / top)
      + '%" title="' + bin.lo + "\\u2013" + bin.hi + " " + bin.unit + ": "
      + bin.buried + ' cells"></div>';
  }).join("");

  return {
    svg: parts.join(""), strip: strip,
    readout: "<span>Step <b>" + (index + 1) + "</b> of " + joined.steps.length
      + "</span><span><b>" + fmtDay(step.day) + "</b> of the Flood year</span>"
      + "<span><b>" + step.secular + " Ma</b>"
      + (step.period ? " \\u00b7 " + step.period : "") + "</span>"
      + "<span>coastline <b>" + step.sliceAge + " Ma</b></span>"
      + "<span><b>" + shown + "</b> cells buried</span>"
      + "<span><b>" + marked + "</b> with tracks or nests</span>"
  };
}

function panelHtml(panel, i) {
  return '<section class="panel" data-panel="' + i + '">'
    + '<div class="panel-head"><h2>' + panel.label + "</h2>"
    + '<span class="where">the Flood ends here at ' + panel.boundarySecular
    + "</span></div>"
    + '<div class="map-wrap" data-map="' + i + '"></div>'
    + '<div class="controls"><button data-play="' + i + '">Play</button>'
    + '<input type="range" min="0" max="0" value="0" data-slider="' + i
    + '" aria-label="step through the Flood year"></div>'
    + '<div class="readout" data-readout="' + i + '"></div>'
    + '<div class="strip" data-strip="' + i + '"></div>'
    + '<div class="strip-axis"><span>Flood onset</span>'
    + "<span>cells first buried per bin</span><span>end of the year</span></div>"
    + "</section>";
}

function regionHtml(panel) {
  var rows = panel.regions.map(function (r) {
    return '<tr class="' + (r.counted ? "" : "uncounted") + '"><td>' + r.region
      + (r.counted ? "" : " \\u00b7 too few") + "</td><td>" + r.cells
      + "</td><td>" + r.first.toFixed(1) + "</td><td>"
      + r.median.toFixed(1) + "</td></tr>";
  }).join("");
  return "<div><h3>" + panel.label + "</h3><table><thead><tr><th>Region</th>"
    + "<th>Cells</th><th>First</th><th>Median</th></tr></thead><tbody>"
    + rows + "</tbody></table></div>";
}

function signalNoise(panels) {
  var widest = Math.max.apply(null, panels.map(function (p) {
    return Math.max(p.spread, p.medianBracket);
  }));
  return panels.map(function (p) {
    function row(kind, label, value) {
      return '<div class="sn-row"><span class="lbl">' + label
        + '</span><span class="sn-bar ' + kind + '" style="width:'
        + (100 * value / widest).toFixed(1) + '%"></span>'
        + '<span class="val">' + value.toFixed(2) + " days</span></div>";
    }
    return row("signal", p.label.replace(/ \\(.*/, "") + ": order",
               p.spread)
      + row("noise", "\\u00a0\\u00a0\\u00a0\\u00a0dating bracket",
            p.medianBracket);
  }).join("");
}

function panelsFor(chronology) {
  return D.panels.filter(function (p) { return p.chronology === chronology; });
}

function render() {
  var panels = panelsFor(state.chronology);
  document.getElementById("panels").innerHTML = panels.map(panelHtml).join("");
  document.getElementById("regions").innerHTML = panels.map(regionHtml).join("");
  document.getElementById("signal-noise").innerHTML = signalNoise(panels);

  panels.forEach(function (panel, i) {
    var joined = view(panel);
    panel._joined = joined;
    var slider = document.querySelector('[data-slider="' + i + '"]');
    slider.max = joined.steps.length - 1;
    if (state.step[i] === undefined || state.step[i] > slider.max) {
      state.step[i] = joined.steps.length - 1;
    }
    slider.value = state.step[i];
    slider.oninput = function () {
      state.step[i] = Number(slider.value); paint(i);
    };
    document.querySelector('[data-play="' + i + '"]').onclick =
      function () { toggle(i); };
    paint(i);
  });

  var byBoundary = {};
  panels.forEach(function (p) { byBoundary[p.boundary] = p; });
  var kpg = byBoundary.kpg;
  document.getElementById("sn-verdict").innerHTML =
    "At the " + kpg.label.replace(/ \\(.*/, "") + " contact the order spans <b>"
    + kpg.spread.toFixed(2) + " days</b> against a <b>"
    + kpg.medianBracket.toFixed(2) + "-day</b> median bracket \\u2014 a ratio of <b>"
    + kpg.ratio.toFixed(2) + "</b>. A pattern you cannot distinguish from its "
    + "own error bars is not a pattern.";

  var fills = {
    spreadOnly: kpg.spread.toFixed(2) + " days",
    bracketOnly: kpg.medianBracket.toFixed(2) + " days",
    singleCell: D.singleCell,
    marks: String(kpg.exposureMarks),
    instants: kpg.exposureInstants + " of the " + D.steps.length + " steps",
    markSnap: kpg.markSnap.toFixed(2) + " days",
    exposureWindow: fmtDay(kpg.exposureFirstDay) + " to "
      + fmtDay(kpg.exposureLastDay)
  };
  Object.keys(fills).forEach(function (key) {
    var nodes = document.querySelectorAll('[data-fill="' + key + '"]');
    for (var n = 0; n < nodes.length; n++) nodes[n].textContent = fills[key];
  });

  var first = panels[0];
  var note = [first.chronologyLabel + ": the Flood ends "
    + Math.round(first.floodEndAge).toLocaleString() + " years before present."];
  if (first.provisional) {
    note.push('<span class="provisional">Provisional \\u2014 these figures are '
      + "not settled, and the Masoretic set is the one to quote.</span>");
  }
  document.getElementById("chronology-note").innerHTML = note.join(" ");
}

function paint(i) {
  var panel = panelsFor(state.chronology)[i];
  var out = draw(panel, panel._joined, state.step[i]);
  document.querySelector('[data-map="' + i + '"]').innerHTML = out.svg;
  document.querySelector('[data-readout="' + i + '"]').innerHTML = out.readout;
  document.querySelector('[data-strip="' + i + '"]').innerHTML = out.strip;
}

function toggle(i) {
  var play = document.querySelector('[data-play="' + i + '"]');
  if (state.timer[i]) {
    clearInterval(state.timer[i]); state.timer[i] = null;
    play.textContent = "Play"; return;
  }
  var total = panelsFor(state.chronology)[i]._joined.steps.length;
  if (state.step[i] >= total - 1) state.step[i] = 0;
  play.textContent = "Pause";
  state.timer[i] = setInterval(function () {
    state.step[i] += 1;
    if (state.step[i] >= total - 1) {
      state.step[i] = total - 1; paint(i); toggle(i); return;
    }
    var slider = document.querySelector('[data-slider="' + i + '"]');
    if (slider) slider.value = state.step[i];
    paint(i);
  }, 140);
}

function buildToggle() {
  var host = document.getElementById("chronology-toggle");
  host.innerHTML = D.chronologies.map(function (e) {
    return '<button data-chronology="' + e[0] + '" aria-pressed="'
      + (e[0] === state.chronology) + '">' + e[1] + (e[2] ? " \\u2020" : "")
      + "</button>";
  }).join("");
  var buttons = host.querySelectorAll("button");
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].onclick = function () {
      var key = this.getAttribute("data-chronology");
      if (key === state.chronology) return;
      Object.keys(state.timer).forEach(function (k) {
        if (state.timer[k]) { clearInterval(state.timer[k]); state.timer[k] = null; }
      });
      state.chronology = key; state.step = {};
      for (var b = 0; b < buttons.length; b++) {
        buttons[b].setAttribute("aria-pressed",
          buttons[b].getAttribute("data-chronology") === key);
      }
      render();
    };
  }
}

fetch("__DATA__")
  .then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  })
  .then(function (data) {
    D = data;
    state.chronology = D.chronologies[0][0];
    buildToggle();
    render();
  })
  .catch(function (error) {
    document.getElementById("panels").innerHTML =
      '<p class="note">Could not load __DATA__, so the maps are not drawn: '
      + String(error) + "</p>";
  });
</script>
</body>
</html>
"""


def build() -> Tuple[str, str]:
    """The page and its payload, as (html, json)."""
    import card
    from card.grid import load_occurrences

    presets = json.loads(PRESETS.read_text(encoding="utf-8"))
    coastlines = json.loads(COASTLINES.read_text(encoding="utf-8"))
    dataset = load_occurrences(OCCURRENCES)
    occ_doc = json.loads(OCCURRENCES.read_text(encoding="utf-8"))
    kinds = kinds_by_taxon(occ_doc)

    panels: List[Dict[str, Any]] = []
    order: Optional[List[Tuple[float, float]]] = None
    for chronology_key in CHRONOLOGIES:
        for boundary in BOUNDARIES:
            built = panel(boundary, presets, dataset, coastlines,
                          chronology_key, kinds, order)
            order = built["order"]
            panels.append(built)

    base = panels[0]
    for other in panels[1:]:
        for field in ("taxon", "region", "occurrences", "taxa", "secular",
                      "period", "lat", "lng", "exposureKinds", "exposureTaxa"):
            if [c[field] for c in base["cells"]] != [c[field] for c in other["cells"]]:
                raise SystemExit(
                    f"{other['key']}: cells disagree with {base['key']} on "
                    f"{field!r}; the panels cannot share one cell table")
        if base["stepMarks"] != other["stepMarks"]:
            raise SystemExit(
                f"{other['key']}: exposure marks fall on different steps than "
                f"{base['key']}; they are shared and must not depend on the "
                "calibration")
        for field in ("secular", "period", "slice", "cells", "ties", "occupied"):
            if [s[field] for s in base["steps"]] != [s[field] for s in other["steps"]]:
                raise SystemExit(
                    f"{other['key']}: steps disagree with {base['key']} on "
                    f"{field!r}; the panels cannot share one step table")

    tables = shared_tables(panels)

    # Only the slices the record actually reaches. The committed coastline
    # set runs 419.2-66 Ma for the ammonoid artifact; this clade starts at
    # 247 Ma, so six of the thirteen are never drawn and would be close to
    # half the payload. Step indices are remapped to the trimmed list.
    used = sorted({s["slice"] for s in tables["steps"]})
    remap = {old: new for new, old in enumerate(used)}
    for step in tables["steps"]:
        step["slice"] = remap[step["slice"]]

    payload = {
        "view": VIEW,
        "scale": SCALE,
        "width": round((VIEW["east"] - VIEW["west"]) * SCALE, 1),
        "height": round((VIEW["north"] - VIEW["south"]) * SCALE, 1),
        "cellDegrees": dataset.cell_degrees,
        "wideBracket": WIDE_BRACKET,
        "floodDays": base["floodDays"],
        "minCells": MIN_CELLS_FOR_SPREAD,
        "coast": [coast_paths(coastlines["slices"][i]["rings"]) for i in used],
        "coastAges": [float(coastlines["slices"][i]["age"]) for i in used],
        "cells": tables["cells"],
        "steps": tables["steps"],
        "stepMarks": tables["stepMarks"],
        "singleCell": f"{sum(1 for c in base['cells'] if c['occurrences'] == 1):,}",
        "chronologies": [
            [key, presets["chronologies"][key]["label"],
             bool(presets["chronologies"][key].get("provisional"))]
            for key in CHRONOLOGIES
        ],
        "panels": [
            {k: p[k] for k in (
                "key", "boundary", "chronology", "label", "boundarySecular",
                "chronologyLabel", "provisional", "floodEndAge", "floodDays",
                "firstDay", "lastDay", "daySpan", "spread", "medianBracket",
                "ratio", "countedRegions", "wideCells", "bins", "regions",
                "exposureCells", "exposureMarks", "exposureInstants",
                "exposureFirstDay", "exposureLastDay", "markSnap")}
            | {
                "cellDays": [c["day"] for c in p["cells"]],
                "cellBrackets": [c["bracket"] for c in p["cells"]],
                "stepDays": [s["day"] for s in p["steps"]],
            }
            for p in panels
        ],
    }

    data = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    ages = [float(s["age"]) for s in coastlines["slices"]]
    version = getattr(card, "__version__", "")
    replacements = {
        "__TITLE__": TITLE,
        "__SEARCH__": SEARCH_TEXT,
        "__DATA__": DATA_NAME,
        "__CELLS__": f"{len(base['cells']):,}",
        "__EXPOSURE__": f"{base['exposureCells']:,}",
        "__EXPOSUREPCT__": f"{100 * base['exposureCells'] / len(base['cells']):.0f}",
        "__TRACKS__": f"{occ_doc['review']['by_kind']['track']:,}",
        "__NESTS__": f"{occ_doc['review']['by_kind']['nest']:,}",
        "__MINCELLS__": str(MIN_CELLS_FOR_SPREAD),
        "__COUNTED__": str(base["countedRegions"]),
        "__SLICES__": str(len(used)),
        "__OCC_COUNT__": f"{occ_doc['filtering']['kept']:,}",
        "__TAXA__": f"{occ_doc['summary']['taxa']:,}",
        "__OCC_RETRIEVED__": occ_doc["source"]["retrieved"][:10],
        "__COAST_RETRIEVED__": coastlines["source"]["retrieved"][:10],
        "__VERSION__": f" {version}" if version else "",
    }
    page = PAGE
    for needle, value in replacements.items():
        page = page.replace(needle, value)
    left = [n for n in replacements if n in page]
    if left:
        raise SystemExit(f"unreplaced placeholder(s): {left}")
    return page, data


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--check", action="store_true",
                        help="is the committed page exactly what this builds?")
    parser.add_argument("-o", "--out", type=Path, default=OUT)
    args = parser.parse_args(argv)

    page, data = build()
    data_path = args.out.with_name(DATA_NAME)
    if args.check:
        stale = []
        for path, built in ((args.out, page), (data_path, data)):
            if not path.exists():
                print(f"{path} does not exist; run without --check",
                      file=sys.stderr)
                return 1
            if path.read_text(encoding="utf-8") != built:
                stale.append(f"{path.name} ({path.stat().st_size:,} bytes "
                             f"checked in, {len(built):,} built)")
        if stale:
            print("stale: " + "; ".join(stale) + "; run without --check",
                  file=sys.stderr)
            return 1
        print(f"{args.out.parent} matches the build "
              f"({len(page):,} + {len(data):,} bytes)")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page, encoding="utf-8")
    data_path.write_text(data, encoding="utf-8")
    print(f"wrote {args.out} ({len(page):,} bytes) and "
          f"{data_path.name} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
