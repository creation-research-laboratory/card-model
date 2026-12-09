#!/usr/bin/env python3
"""
Build the static ammonoid Flood-burial artifact.

Every Ammonoidea occurrence PaleobioDB holds, gridded into 2-degree cells on
**reconstructed** coordinates, mapped through CARD at two post-Flood contacts
and two biblical chronologies, and drawn on the continents as they stood at
the time.

What makes this different from `analysis/proboscidea_migration/build.py`:

  * **Everything is inside the Flood year.**  Ammonoids run 419.6 to 66 Ma,
    and under every contact and chronology that whole span maps between the
    Flood's onset and its end.  There is no migration reading available, so
    the axis is days of the Flood year and never years.
  * **The continents move.**  The clade spans ~354 Myr of secular time, over
    which the continents are unrecognisable, so each occurrence sits at its
    own reconstructed position and the coastline changes with the step.
  * **The clade is marine.**  A cell is a patch of sea floor.  The coastline
    is context, not substrate, and an empty cell is usually missing section
    rather than missing ammonoids.

Run `python analysis/ammonoid_burial/build.py --check` to confirm the
committed `out/index.html` is exactly what this script produces.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
ROOT = ANALYSIS.parent
DATA = ANALYSIS / "data"
OUT = HERE / "out" / "index.html"
#: The payload lives beside the page, not inside it.  It is about a megabyte
#: of cells, steps and coastline paths, and a page carrying that inline would
#: be unreadable to whoever edits it next.
DATA_NAME = "data.json"

OCCURRENCES = DATA / "ammonoidea-occs.json.gz"
COASTLINES = DATA / "ammonoid-coastlines.json"
PRESETS = ROOT / "web" / "presets" / "presets.json"

#: The two post-Flood contacts the artifact compares, as `presets.json` keys.
BOUNDARIES = ("kpg", "nq")

#: The chronologies the toggle offers, as `presets.json` keys.  The first is
#: the one the page opens on.  Both come from the presets the web app uses,
#: so the page cannot offer a chronology the package never validated -- and
#: `presets.json` marks the Septuagint provisional, which the page repeats.
CHRONOLOGIES = ("masoretic", "septuagint")

#: Paleo-longitude has no fixed relation to modern geography, so there is no
#: Beringia to keep whole and no reason to rotate the map: plain
#: equirectangular, the whole globe.
VIEW = {"west": -180.0, "east": 180.0, "south": -90.0, "north": 90.0}

#: Pixels per degree.
SCALE = 2.2

#: A cell whose burial bracket is wider than this fraction of the drawn
#: window is faded: its place in the sequence is not meaningful.  The median
#: bracket is about a day and a half, but the worst is fourteen young-earth
#: years -- a pair known only as "Jurassic" is unconstrained on a 365-day
#: axis, and the map should not pretend otherwise.
WIDE_BRACKET = 0.25

#: Days in a year, for turning young-earth years into Flood days.  Every
#: duration on this page is a day, so `card`'s years are converted once, at
#: the edge, rather than in each place that prints one.
DAYS_PER_YEAR = 365.25

TITLE = "Ammonoid burial in the Flood year"

#: Phanerozoic periods, as (name, base in Ma, top in Ma), oldest first --
#: International Chronostratigraphic Chart v2023/09.  A burial instant is a
#: secular age, so it lands in one of these; the page names it because
#: "226.65 Ma" means nothing to most readers and "Triassic" does.
#:
#: These are the secular timescale's own divisions, quoted to place the
#: reader, not something the model derives.  Periods rather than epochs
#: because the clade spans seven of them.
#:
#: The Silurian is here because the clade's oldest occurrence is 419.62 Ma
#: and the Silurian/Devonian boundary is 419.2, so by a whisker the record
#: opens in the latest Silurian rather than the Devonian where textbooks
#: start it.  The Paleogene is here because PaleobioDB holds a few ammonoid
#: records dated younger than the K/Pg boundary, which the page does not
#: hide.
PERIODS = (
    ("Silurian", 443.8, 419.2),
    ("Devonian", 419.2, 358.9),
    ("Carboniferous", 358.9, 298.9),
    ("Permian", 298.9, 251.902),
    ("Triassic", 251.902, 201.4),
    ("Jurassic", 201.4, 143.1),
    ("Cretaceous", 143.1, 66.0),
    ("Paleogene", 66.0, 23.03),
)


# ------------------------------------------------------------- projection

def project(lat: float, lng: float) -> Tuple[float, float]:
    """Degrees to pixels in the drawn frame, y increasing downward."""
    return ((lng - VIEW["west"]) * SCALE, (VIEW["north"] - lat) * SCALE)


def split_at_antimeridian(
        ring: Sequence[Sequence[float]]) -> List[List[List[float]]]:
    """Cut a ring wherever it jumps the antimeridian.

    A reconstructed polygon that straddles 180 degrees arrives with a pair of
    adjacent vertices about 360 degrees apart.  Drawn as given it would stripe
    the whole map, so the ring is cut into pieces that each stay on one side.

    The ring is closed, so a ring that crosses an even number of times leaves
    a first and a last piece that are really one piece either side of the
    start vertex; those are rejoined, which is why this returns a list.
    """
    pieces: List[List[List[float]]] = [[]]
    previous: Optional[float] = None
    for point in ring:
        x = float(point[0])
        if previous is not None and abs(x - previous) > 180.0:
            pieces.append([])
        pieces[-1].append([x, float(point[1])])
        previous = x
    if len(pieces) > 1 and previous is not None:
        first_x = pieces[0][0][0]
        if abs(first_x - previous) <= 180.0:
            pieces[0] = pieces.pop() + pieces[0]
    out: List[List[List[float]]] = []
    for piece in pieces:
        # A closed ring repeats its first vertex, and the rejoin above can
        # put that repeat in the middle of a piece.
        trimmed = [point for i, point in enumerate(piece)
                   if i == 0 or point != piece[i - 1]]
        if len(trimmed) > 1:
            out.append(trimmed)
    return out


def coast_paths(rings: Sequence[Sequence[Sequence[float]]]) -> List[str]:
    """One SVG path string per drawable piece of coastline."""
    paths: List[str] = []
    for ring in rings:
        for piece in split_at_antimeridian(ring):
            points = []
            for lng, lat in piece:
                x, y = project(lat, lng)
                points.append(f"{x:.1f} {y:.1f}")
            paths.append("M" + "L".join(points) + "Z")
    return paths


# ------------------------------------------------------------- the periods

#: `card` carries every age in years, whatever unit the source file was
#: written in -- `OccurrenceDataset.unit` records the file's unit, not the
#: data's.  The periods and the coastline slices are quoted in Ma, as geology
#: quotes them, so everything crossing that line goes through here.  Printing
#: a secular age straight out of `card` beside "Ma" is wrong by a factor of a
#: million, and the first build did exactly that: every step drew the 419.2
#: Ma coastline, because 66,930,000 compared against a list of numbers like
#: 419.2 always picks the largest.
def to_ma(secular_years: float) -> float:
    return secular_years / 1e6


def period_for(secular_age: float) -> Optional[str]:
    """The geologic period a secular age falls in.

    A boundary age belongs to the **older** period here, which is the
    opposite of the convention the proboscidean artifact uses, and the reason
    is specific to this one: under the K/Pg calibration the Flood's end *is*
    66.0 Ma, `card.ranges` snaps instants within `BOUNDARY_RTOL` of it to
    exactly that, and so the busiest instant on the whole page carries that
    age.  Calling it Paleogene would file the final Cretaceous ammonoids in
    the Cenozoic.  These are burial ages approached from below, so the older
    unit is the right side of the line.
    """
    for name, base, top in PERIODS:
        if top <= secular_age <= base:
            return name
    return None


def nearest_slice(coastlines: Dict[str, Any], secular_age: float) -> int:
    """Index of the coastline slice closest in age to a burial instant.

    The animation has far more steps than there are slices, so each step is
    drawn on the nearest one.  The page shows the slice's own age beside the
    step's, so the gap is visible rather than implied away.
    """
    ages = [float(s["age"]) for s in coastlines["slices"]]
    best = min(range(len(ages)), key=lambda i: abs(ages[i] - secular_age))
    return best


# ------------------------------------------------------------ calibration

def chronology_for(key: str, presets: Dict[str, Any]):
    """A `Chronology` from a `presets.json` entry, with its own metadata."""
    from card.chronology import Chronology

    spec = presets["chronologies"][key]
    chronology = Chronology(
        age_of_earth=float(spec["age_of_earth"]),
        flood_start_date=float(spec["flood_start_date"]),
        flood_end_date=float(spec["flood_end_date"]),
        ice_age_end_date=float(spec["ice_age_end_date"]),
    )
    return chronology, spec


def calibration(key: str, presets: Dict[str, Any], chronology):
    """Solve one preset exactly, as the web app's precompute does."""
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


#: Bins for the arrivals-per-day strip, in days after the Flood's onset.
#: Finer than `card.grid.FLOOD_BINS`, which was built for a clade that mostly
#: sits outside the Flood: here everything is inside it, so the first two
#: months need resolution rather than one bucket.
FLOOD_DAY_BINS = (0.0, 2.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0, 50.0,
                  60.0, 75.0, 90.0, 120.0, 150.0, 200.0, 250.0, 300.0, 365.25)


def panel(key: str, presets: Dict[str, Any], dataset, coastlines: Dict[str, Any],
          chronology_key: str,
          order: Optional[List[Tuple[float, float]]] = None) -> Dict[str, Any]:
    """
    Everything one map panel needs, as plain JSON-able values.

    Args:
        key: A `post_flood_boundaries` key.
        presets: The parsed `presets.json`.
        dataset: The occurrences.
        coastlines: The parsed `card.paleocoastlines/1` document.
        chronology_key: A `chronologies` key.
        order: The shared cell order, as (lat, lng) pairs, so this panel's
            cells line up with every other panel's and with the page's one
            cell table.  The first panel built passes None and defines it.
    """
    from card.grid import (arrival_bins, cell_frames, first_arrival_by_label,
                           map_arrivals)
    from card.ranges import days_after_onset

    chronology, chron_spec = chronology_for(chronology_key, presets)
    label, model = calibration(key, presets, chronology)
    arrivals = map_arrivals(model, chronology, dataset)
    frames = cell_frames(arrivals)

    placed = [a for a in arrivals if a.true_age is not None]

    # How many (taxon, cell) pairs each cell carries. Grouped in one pass:
    # the obvious per-cell scan is O(cells x arrivals), which is a hundred
    # million comparisons per panel at this clade's size.
    taxa_in: Dict[Tuple[float, float], int] = {}
    for arrival in placed:
        pair = (arrival.cell.lat, arrival.cell.lng)
        taxa_in[pair] = taxa_in.get(pair, 0) + 1

    def flood_day(true_age: float) -> Optional[float]:
        """Day of the Flood year, or None for an instant outside it."""
        if true_age < chronology.flood_end_age:
            return None
        return days_after_onset(true_age, chronology)

    # Cells, each at its EARLIEST burial, with what a reader must be told:
    # how many occurrences it rests on and how wide its bracket is.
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
            day = flood_day(arrival.true_age)
            cells[pair] = {
                "lat": arrival.cell.lat,
                "lng": arrival.cell.lng,
                "exact": arrival.true_age,
                "day": None if day is None else round(day, 2),
                # Years after the Flood, for the handful of occurrences dated
                # younger than the contact. Null for everything in-Flood, so
                # the two can never be read on the same scale.
                "after": (None if day is not None
                          else round(chronology.flood_end_age - arrival.true_age, 1)),
                "secular": round(secular, 3),
                "period": period_for(secular),
                "taxon": arrival.taxon,
                "region": arrival.label,
                "occurrences": arrival.occurrences,
                # In DAYS, like every other duration here. `card` measures
                # it in young-earth years, which on a 365-day axis rounds a
                # typical ammonoid bracket to zero.
                "bracket": (None if width is None
                            else round(width * DAYS_PER_YEAR, 2)),
            }
    for pair, cell in cells.items():
        cell["taxa"] = taxa_in[pair]
        del cell["exact"]          # a comparison key, not page data

    # One order for every panel. The mapping is monotone, so each cell's
    # earliest burial is the same (taxon, cell) pair under every chronology
    # and contact -- only its young-earth date moves. That is what lets the
    # page carry one cell table and four sets of dates.
    if order is None:
        order = sorted(cells, key=lambda pair: (cells[pair]["lat"], pair[1]))
    else:
        missing = [pair for pair in order if pair not in cells]
        if missing:
            raise SystemExit(
                f"{chronology_key}/{key}: {len(missing)} cells are occupied "
                f"under another calibration but not this one, first {missing[0]}; "
                "the panels cannot share one cell table")
        if len(order) != len(cells):
            raise SystemExit(
                f"{chronology_key}/{key}: {len(cells)} cells against "
                f"{len(order)} in the shared order")
    ordered = [cells[pair] for pair in order]

    steps = []
    for frame in frames:
        day = flood_day(frame.true_age)
        secular_ma = to_ma(frame.secular_age)
        index = nearest_slice(coastlines, secular_ma)
        steps.append({
            "secular": round(secular_ma, 3),
            "period": period_for(secular_ma),
            "slice": index,
            "sliceAge": float(coastlines["slices"][index]["age"]),
            "day": None if day is None else round(day, 2),
            "after": (None if day is not None
                      else round(chronology.flood_end_age - frame.true_age, 1)),
            "cells": len(frame.entered),
            "ties": frame.ties,
            "occupied": frame.occupied,
        })

    bins = arrival_bins(arrivals, chronology, flood_bins=FLOOD_DAY_BINS)
    regions = [
        {
            "region": r.label,
            "cells": r.cells,
            "earliest": (None if r.earliest is None
                         else round(flood_day(r.earliest) or 0.0, 2)),
            "median": (None if r.middle is None
                       else round(flood_day(r.middle) or 0.0, 2)),
            "latest": (None if r.latest is None
                       else round(flood_day(r.latest) or 0.0, 2)),
            "outOfRange": r.out_of_range,
        }
        for r in first_arrival_by_label(arrivals)
    ]

    in_flood = sum(1 for c in ordered if c["day"] is not None)
    days = [c["day"] for c in ordered if c["day"] is not None]
    # The same rule the page applies, computed here so the caveat's count and
    # the faded cells cannot disagree.
    day_span = max(max(days) - min(days), 1e-9) if days else 1e-9
    wide_cells = sum(1 for c in ordered if c["bracket"] is not None
                     and c["bracket"] > WIDE_BRACKET * day_span)
    return {
        "key": f"{chronology_key}-{key}",
        "boundary": key,
        "boundarySecular": f"{to_ma(float(presets['post_flood_boundaries'][key]['secular_age'])):g} Ma",
        "chronology": chronology_key,
        "label": label,
        "chronologyLabel": chron_spec["label"],
        "provisional": bool(chron_spec.get("provisional")),
        "chronologyNote": chron_spec.get("note"),
        "floodStartAge": chronology.flood_start_age,
        "floodEndAge": chronology.flood_end_age,
        "floodDays": round(chronology.flood_duration * 365.25, 2),
        "cells": ordered,
        "steps": steps,
        "regions": regions,
        "bins": [
            {"phase": b.phase, "lo": b.lo, "hi": b.hi, "unit": b.unit,
             "buried": b.originations, "rate": b.origination_rate}
            for b in bins if b.originations
        ],
        "firstDay": round(min(days), 2) if days else None,
        "lastDay": round(max(days), 2) if days else None,
        "wideCells": wide_cells,
        "daySpan": round(day_span, 4),
        "inFlood": in_flood,
        "afterFlood": len(ordered) - in_flood,
        "outOfRange": sum(1 for a in arrivals if a.true_age is None),
        "medianBracket": round(
            sorted(c["bracket"] for c in ordered if c["bracket"] is not None)
            [len([c for c in ordered if c["bracket"] is not None]) // 2], 2)
        if any(c["bracket"] is not None for c in ordered) else None,
        "order": order,
    }


# -------------------------------------------------------------------- page

SEARCH_TEXT = " ".join("""
Ammonoid Flood burial map under the CARD accelerated-decay model: every
Ammonoidea occurrence in the Paleobiology Database, gridded into 2-degree
cells on reconstructed paleocoordinates and placed in the Flood year at two
post-Flood contacts, the Cretaceous-Paleogene and the Neogene-Quaternary,
under the Masoretic and Septuagint chronologies. The continents are drawn
where the PALEOMAP reconstruction puts them at each step, so plate motion is
part of the picture rather than an apology for ignoring it.
""".split())


def presets_label(panels: Sequence[Dict[str, Any]], key: str) -> str:
    """A chronology's display label, off the panels that used it."""
    for item in panels:
        if item["chronology"] == key:
            return item["chronologyLabel"]
    return key


def shared_tables(panels: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The cell and step facts that every panel agrees on.

    The mapping from secular age to young-earth age is monotone, so a
    chronology or a contact moves every date without reordering anything:
    each cell's earliest burial is the same (taxon, cell) pair, the step
    instants are the same secular ages in the same order, and every period
    and coastline slice is read off the secular record alone.  So the page
    carries one cell table and one step table, and each panel carries only
    the dates.  `build` asserts the agreement rather than assuming it.
    """
    base = panels[0]
    cells = [{k: cell[k] for k in
              ("lat", "lng", "taxon", "region", "occurrences", "taxa",
               "secular", "period")}
             for cell in base["cells"]]
    steps = [{k: step[k] for k in
              ("secular", "period", "slice", "sliceAge", "cells", "ties",
               "occupied")}
             for step in base["steps"]]
    return {"cells": cells, "steps": steps}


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
  --ink: #1b1d21;
  --muted: #5d6470;
  --faint: #8b929e;
  --rule: #dcdfe5;
  --page: #fbfbfc;
  --card: #ffffff;
  --sea: #eef3f8;
  --land: #ded9cf;
  --landline: #c3bcae;
  --early: #2c5f8a;
  --late: #c0442c;
  --warn: #a3321c;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--page); color: var(--ink);
  font: 16px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
        Helvetica, Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
}
main { max-width: 860px; margin: 0 auto; padding: 48px 20px 96px; }
h1 { font-size: 30px; line-height: 1.25; margin: 0 0 12px; letter-spacing: -0.01em; }
h2 { font-size: 20px; margin: 44px 0 10px; letter-spacing: -0.01em; }
h3 { font-size: 15px; margin: 24px 0 8px; }
p { margin: 0 0 14px; }
.lede { font-size: 18px; color: var(--muted); margin-bottom: 28px; }
.note { font-size: 14px; color: var(--muted); }
.card {
  background: var(--card); border: 1px solid var(--rule); border-radius: 10px;
  padding: 18px 20px; margin: 18px 0;
}
.finding { border-left: 3px solid var(--early); }
.finding strong { font-variant-numeric: tabular-nums; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: right; padding: 6px 8px; border-bottom: 1px solid var(--rule); }
th:first-child, td:first-child { text-align: left; }
thead th { color: var(--muted); font-weight: 600; font-size: 12px;
           text-transform: uppercase; letter-spacing: 0.04em; }
td { font-variant-numeric: tabular-nums; }

.toggle { display: flex; gap: 0; margin: 0 0 6px; }
.toggle button {
  font: inherit; font-size: 14px; padding: 7px 16px; cursor: pointer;
  background: var(--card); color: var(--muted);
  border: 1px solid var(--rule); margin-right: -1px;
}
.toggle button:first-child { border-radius: 7px 0 0 7px; }
.toggle button:last-child { border-radius: 0 7px 7px 0; margin-right: 0; }
.toggle button[aria-pressed="true"] {
  background: var(--ink); color: #fff; border-color: var(--ink); position: relative;
}
#chronology-note { font-size: 13px; color: var(--muted); margin: 0 0 22px; }
#chronology-note .provisional { color: var(--warn); }

.panel { margin: 26px 0 8px; }
.panel-head { display: flex; align-items: baseline; justify-content: space-between;
              gap: 12px; margin-bottom: 8px; flex-wrap: wrap; }
.panel-head h2 { margin: 0; }
.panel-head .where { font-size: 13px; color: var(--faint); }
.map-wrap { background: var(--sea); border: 1px solid var(--rule);
            border-radius: 8px; overflow: hidden; }
svg { display: block; width: 100%; height: auto; }
.coast { fill: var(--land); stroke: var(--landline); stroke-width: 0.5; }
.cell { stroke: rgba(255,255,255,0.55); stroke-width: 0.35; }
.controls { display: flex; align-items: center; gap: 12px; margin: 10px 0 4px; }
.controls button {
  font: inherit; font-size: 14px; padding: 6px 14px; cursor: pointer;
  background: var(--ink); color: #fff; border: 0; border-radius: 6px;
  min-width: 78px;
}
.controls input[type=range] { flex: 1; min-width: 120px; }
.readout { font-size: 14px; color: var(--muted); font-variant-numeric: tabular-nums;
           display: flex; gap: 16px; flex-wrap: wrap; }
.readout b { color: var(--ink); font-weight: 600; }
.strip { display: flex; gap: 2px; align-items: flex-end; height: 46px; margin: 12px 0 2px; }
.strip div { flex: 1; background: var(--early); opacity: 0.75; border-radius: 1px 1px 0 0; }
.strip-axis { display: flex; justify-content: space-between; font-size: 11px;
              color: var(--faint); }
.legend { display: flex; align-items: center; gap: 10px; font-size: 13px;
          color: var(--muted); margin: 14px 0 0; flex-wrap: wrap; }
.ramp { width: 160px; height: 10px; border-radius: 5px;
        background: linear-gradient(90deg, var(--early), var(--late)); }
.swatch { display: inline-block; width: 11px; height: 11px; border-radius: 2px;
          vertical-align: -1px; }

details.caveats { border: 1px solid var(--rule); border-radius: 10px;
                  background: var(--card); padding: 0 20px; margin: 34px 0 18px; }
details.caveats > summary {
  cursor: pointer; padding: 16px 0; font-weight: 600; font-size: 16px;
  list-style: none;
}
details.caveats > summary::-webkit-details-marker { display: none; }
details.caveats > summary::before { content: "\\25B8  "; color: var(--faint); }
details.caveats[open] > summary::before { content: "\\25BE  "; }
details.caveats > div { padding-bottom: 8px; }
details.caveats ol { padding-left: 20px; margin: 0 0 8px; }
details.caveats li { margin-bottom: 10px; font-size: 15px; }
footer { margin-top: 52px; padding-top: 20px; border-top: 1px solid var(--rule);
         font-size: 13px; color: var(--faint); }
footer a { color: var(--muted); }
.cols { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
@media (max-width: 680px) { .cols { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<main>
<h1>__TITLE__</h1>
<p class="lede">Every ammonoid PaleobioDB holds, placed in the Flood year by the
CARD accelerated-decay model, on the continents as the PALEOMAP reconstruction
has them at the time. The two maps differ in one input: where the post-Flood
contact is put.</p>

<div class="card finding">
<p style="margin:0 0 8px"><strong>Every ammonoid occurrence falls inside the
Flood year — under both contacts and both chronologies.</strong> The clade runs
__SECULAR_OLD__ to __SECULAR_YOUNG__ Ma, and all __PAIRS__ gridded
(species, cell) pairs map between the Flood's onset and its end, none before
it and none after. There is no migration reading available here, so this is a
burial map and its axis is days, not years.</p>
<p class="note" style="margin:0">Where the contact is put decides how much of
the year the record occupies. At the K/Pg it runs
<b data-fill="spanKpg"></b>; at N/Q the same fossils in the same order are
compressed into <b data-fill="spanNq"></b>, leaving the rest of the year
empty. Changing the chronology moves those days by under
<b data-fill="chronEffect"></b>, so the contact is the knob that matters and
the toggle below is the one that barely does.</p>
</div>

<h2>Chronology</h2>
<div class="toggle" id="chronology-toggle"></div>
<p id="chronology-note"></p>

<div id="panels"></div>

<div class="legend">
  <span>day 0</span><span class="ramp"></span><span>day 365</span>
  <span>&mdash; the same scale on both maps, so a map that stays blue is a
  record crammed into the first weeks.</span>
</div>
<div class="legend">
  <span><span class="swatch" style="background:#ded9cf"></span> land at the
  step&rsquo;s nearest reconstruction</span>
  <span><span class="swatch" style="background:#2c5f8a;opacity:0.45"></span>
  faded: bracket wider than a quarter of the window</span>
</div>

<h2>By region</h2>
<p class="note">Regions are PaleobioDB's continents, which say where the
<em>outcrop is today</em> — not where it was when the ammonoid was buried. Days
are the earliest burial in each region.</p>
<div class="cols" id="regions"></div>

<details class="caveats">
<summary>What this does and does not show</summary>
<div>
<ol>
<li><b>This is burial, not range.</b> Every cell marks where the Flood is
modelled to have laid an ammonoid down, under an assumed calibration. It is not
where the animal lived, and nothing here measures a rate.</li>
<li><b>The calibration is imposed, not tested.</b> The decay model is solved
from three matched date pairs and then applied. Nothing on this page is
evidence for the model; it shows what the model implies.</li>
<li><b>A day is a mapped stratigraphic age.</b> The bracket on one occurrence
is often tens of millions of secular years, which can be several Flood days
wide. Cells whose bracket exceeds a quarter of the window are hatched; the
median bracket is <b data-fill="medianBracket"></b> on the K/Pg map, but the
worst runs to years — a pair known only as &ldquo;Jurassic&rdquo; is
unconstrained on a 365-day axis. <b data-fill="wideCells"></b> cells exceed a
quarter of the window and are drawn faded.</li>
<li><b>Positions are a model's output.</b> Coordinates are reconstructed by
the GPlates Web Service under PALEOMAP, each occurrence placed at the midpoint
of its own bracket. PaleobioDB publishes its own answer for the same model and
on the Australian plate the two differ by up to ten degrees of latitude — five
grid cells. A different published model would move points further.</li>
<li><b>The coastline is the nearest slice, not the step's own age.</b> There
are __SLICES__ reconstructions across __SLICE_SPAN__ Myr and far more steps
than that, so each step is drawn on the closest one; the gap is shown beside
every step.</li>
<li><b>Most cells rest on one occurrence.</b> <b data-fill="singleCell"></b>
of __CELLS__ occupied cells take their earliest burial from a single
occurrence, so one revised date moves them.</li>
<li><b>Absence is preservation before it is biology.</b> Empty sea on these
maps usually means no preserved, sampled, ammonoid-bearing marine section —
not that ammonoids were absent.</li>
<li><b>The grid is equal-angle, so cells are not equal-area</b>, and a
paleo-grid inherits that at every latitude a plate has occupied.</li>
<li><b>Part of the record cannot be placed at all, and it is not a random
part.</b> __UNPLACED__ occurrences have no reconstructed position because
PALEOMAP does not assign their ground to a plate. Hungary alone accounts for
3,159, then Indonesia, Romania, Serbia, Japan and Turkey — the
Alpine–Carpathian–Tethyan belt and the western Pacific arcs, which are
accreted terranes. That removes part of the richest Jurassic and Cretaceous
ammonoid record there is, so southern Europe is thinner on these maps than
the fossil record warrants.</li>
<li><b>Nothing here lands outside the Flood.</b> PaleobioDB does hold a few
ammonoid records dated younger than 66 Ma, which a K/Pg contact would place
after the Flood — but each sits in a wide bracket whose midpoint is older, and
the midpoint is what is mapped, so no cell on either map falls outside the
Flood year. <b data-fill="afterFlood"></b></li>
</ol>
</div>
</details>

<footer>
<p>Occurrences: <a href="https://paleobiodb.org/">The Paleobiology Database</a>,
CC0 — __OCC_COUNT__ occurrences of __TAXA__ species, retrieved
__OCC_RETRIEVED__.</p>
<p>Reconstruction and coastlines: <a href="https://gws.gplates.org">GPlates Web
Service</a>, PALEOMAP model, data by the EarthByte Group, The University of
Sydney, licensed
<a href="https://creativecommons.org/licenses/by/3.0/">CC BY 3.0</a>. Please
cite the references listed at
<a href="https://www.earthbyte.org/gplates-2-4-software-and-data-sets/">earthbyte.org</a>.
Retrieved __COAST_RETRIEVED__.</p>
<p>Built by <code>analysis/ammonoid_burial/build.py</code> from the CARD
package__VERSION__. Period boundaries are ICS v2023/09.</p>
</footer>
</main>
<script>
// The payload is a megabyte of cells, steps and coastline paths, so it sits
// in data.json beside this file rather than inside it: whoever edits the
// page next reads the HTML, and a megabyte of numbers in the middle of it
// helps nobody.
var D = null;

function fmtSpan(panel) {
  var from = panel.firstDay, to = panel.lastDay;
  if (from === null || to === null) return "\u2014";
  var days = to - from;
  var months = days / 30.4;
  var size = months < 2 ? (Math.round(days / 7) + " weeks")
    : (months < 11 ? (months.toFixed(1) + " months") : "the whole year");
  return "day " + from.toFixed(1) + " to day " + to.toFixed(1)
    + " \u2014 " + size;
}

function fmtDay(day) {
  if (day === null || day === undefined) return "\\u2014";
  if (day < 2) return "day " + day.toFixed(2);
  if (day < 100) return "day " + day.toFixed(1);
  return "day " + Math.round(day);
}

function view(panel) {
  var cells = D.cells.map(function (cell, i) {
    var day = panel.cellDays[i];
    var bracket = panel.cellBrackets[i];
    return {
      lat: cell.lat, lng: cell.lng, taxon: cell.taxon, region: cell.region,
      occurrences: cell.occurrences, taxa: cell.taxa, period: cell.period,
      secular: cell.secular, day: day, after: panel.cellAfters[i],
      bracket: bracket,
      wide: bracket !== null && bracket > D.wideBracket * panel.span
    };
  });
  var steps = D.steps.map(function (step, i) {
    return {
      secular: step.secular, period: step.period, slice: step.slice,
      sliceAge: step.sliceAge, cells: step.cells, ties: step.ties,
      occupied: step.occupied, day: panel.stepDays[i],
      after: panel.stepAfters[i]
    };
  });
  return { cells: cells, steps: steps };
}

// `chronology` is filled once the payload has loaded; it cannot be read off
// D here, because D is still null while this runs.
var state = { chronology: null, step: {}, timer: {} };

// Colour is the ABSOLUTE day of the Flood year, the same scale on both
// maps, not each map normalised to its own range. Normalising per panel
// made the two look alike at the final frame and so hid the only thing the
// comparison is for: at N/Q every cell is buried inside the first eight
// weeks, which on a shared scale is a map that stays blue.
function colour(day) {
  if (day === null) return "#7a6f9c";
  var t = Math.max(0, Math.min(1, day / D.floodDays));
  var a = [44, 95, 138], b = [192, 68, 44];
  return "rgb(" + a.map(function (v, i) {
    return Math.round(v + (b[i] - v) * t);
  }).join(",") + ")";
}

function draw(panel, joined, index) {
  var step = joined.steps[index];
  var slice = D.coast[step.slice];
  var cellSize = D.cellDegrees * D.scale;
  var parts = [];
  parts.push('<svg viewBox="0 0 ' + D.width + ' ' + D.height + '" '
    + 'role="img" aria-label="' + panel.label + ' at ' + fmtDay(step.day) + '">');
  parts.push('<rect width="' + D.width + '" height="' + D.height
    + '" fill="var(--sea)"/>');
  for (var p = 0; p < slice.length; p++) {
    parts.push('<path class="coast" d="' + slice[p] + '"/>');
  }
  var shown = 0;
  for (var c = 0; c < joined.cells.length; c++) {
    var cell = joined.cells[c];
    var visible = cell.day !== null
      ? (step.day !== null && cell.day <= step.day + 1e-9)
      : (step.day === null && cell.after !== null && step.after !== null
         && cell.after >= step.after - 1e-9);
    if (!visible) continue;
    shown++;
    var x = (cell.lng - D.view.west) * D.scale;
    var y = (D.view.north - cell.lat - D.cellDegrees) * D.scale;
    parts.push('<rect class="cell" x="' + x.toFixed(1) + '" y="' + y.toFixed(1)
      + '" width="' + cellSize.toFixed(1) + '" height="' + cellSize.toFixed(1)
      + '" fill="' + colour(cell.day) + '"'
      + (cell.wide ? ' opacity="0.45"' : '')
      + '><title>' + cell.taxon + " \\u2014 " + fmtDay(cell.day)
      + ", " + cell.secular + " Ma (" + (cell.period || "?") + "), "
      + cell.occurrences + " occurrence" + (cell.occurrences === 1 ? "" : "s")
      + '</title></rect>');
  }
  parts.push("</svg>");

  var strip = panel.bins.map(function (bin) {
    var top = Math.max.apply(null, panel.bins.map(function (b) {
      return b.buried;
    }));
    return '<div style="height:' + Math.max(2, 100 * bin.buried / top)
      + '%" title="' + bin.lo + "\\u2013" + bin.hi + " " + bin.unit + ": "
      + bin.buried + ' cells"></div>';
  }).join("");

  return {
    svg: parts.join(""),
    strip: strip,
    readout: "<span>Step <b>" + (index + 1) + "</b> of "
      + joined.steps.length + "</span>"
      + "<span><b>" + fmtDay(step.day) + "</b> of the Flood year</span>"
      + "<span><b>" + step.secular + " Ma</b>"
      + (step.period ? " \\u00b7 " + step.period : "") + "</span>"
      + "<span>coastline <b>" + step.sliceAge + " Ma</b></span>"
      + "<span><b>" + shown + "</b> cells buried</span>"
  };
}

function panelHtml(panel, i) {
  return '<section class="panel" data-panel="' + i + '">'
    + '<div class="panel-head"><h2>' + panel.label + '</h2>'
    + '<span class="where">the Flood ends here at '
    + panel.boundarySecular + '</span></div>'
    + '<div class="map-wrap" data-map="' + i + '"></div>'
    + '<div class="controls">'
    + '<button data-play="' + i + '">Play</button>'
    + '<input type="range" min="0" max="0" value="0" data-slider="' + i + '" '
    + 'aria-label="step through the Flood year">'
    + "</div>"
    + '<div class="readout" data-readout="' + i + '"></div>'
    + '<div class="strip" data-strip="' + i + '"></div>'
    + '<div class="strip-axis"><span>Flood onset</span>'
    + "<span>cells first buried per bin</span>"
    + "<span>end of the year</span></div>"
    + "</section>";
}

function regionHtml(panel) {
  var rows = panel.regions.map(function (r) {
    return "<tr><td>" + r.region + "</td><td>" + r.cells + "</td><td>"
      + fmtDay(r.earliest).replace("day ", "") + "</td><td>"
      + fmtDay(r.median).replace("day ", "") + "</td></tr>";
  }).join("");
  return "<div><h3>" + panel.label + "</h3><table><thead><tr><th>Region</th>"
    + "<th>Cells</th><th>First</th><th>Median</th></tr></thead><tbody>"
    + rows + "</tbody></table></div>";
}

function panelsFor(chronology) {
  return D.panels.filter(function (p) { return p.chronology === chronology; });
}

function render() {
  var panels = panelsFor(state.chronology);
  document.getElementById("panels").innerHTML =
    panels.map(panelHtml).join("");
  document.getElementById("regions").innerHTML =
    panels.map(regionHtml).join("");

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
      state.step[i] = Number(slider.value);
      paint(i);
    };
    var play = document.querySelector('[data-play="' + i + '"]');
    play.onclick = function () { toggle(i); };
    paint(i);
  });

  var first = panels[0];
  var byBoundary = {};
  panels.forEach(function (p) { byBoundary[p.boundary] = p; });
  var fills = {
    spanKpg: fmtSpan(byBoundary.kpg),
    spanNq: fmtSpan(byBoundary.nq),
    chronEffect: D.chronEffect,
    medianBracket: byBoundary.kpg.medianBracket === null ? "\\u2014"
      : byBoundary.kpg.medianBracket + " days",
    wideCells: byBoundary.kpg.wideCells + " of " + D.cells.length
      + " on the K/Pg map and " + byBoundary.nq.wideCells + " on the N/Q",
    singleCell: D.singleCell,
    afterFlood: byBoundary.kpg.afterFlood === 0
      ? "Under this chronology none of them lands after the Flood."
      : byBoundary.kpg.afterFlood + " cell"
        + (byBoundary.kpg.afterFlood === 1 ? "" : "s")
        + " at the K/Pg contact, drawn in violet."
  };
  Object.keys(fills).forEach(function (key) {
    var nodes = document.querySelectorAll('[data-fill="' + key + '"]');
    for (var n = 0; n < nodes.length; n++) nodes[n].textContent = fills[key];
  });

  var note = document.getElementById("chronology-note");
  var parts = [first.chronologyLabel + ": the Flood ends "
    + Math.round(first.floodEndAge).toLocaleString() + " years before present."];
  if (first.provisional) {
    parts.push('<span class="provisional">Provisional \\u2014 these figures are '
      + "not settled, and the Masoretic set is the one to quote.</span>");
  }
  note.innerHTML = parts.join(" ");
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
    clearInterval(state.timer[i]);
    state.timer[i] = null;
    play.textContent = "Play";
    return;
  }
  var panel = panelsFor(state.chronology)[i];
  var total = panel._joined.steps.length;
  if (state.step[i] >= total - 1) state.step[i] = 0;
  play.textContent = "Pause";
  state.timer[i] = setInterval(function () {
    state.step[i] += 1;
    if (state.step[i] >= total - 1) {
      state.step[i] = total - 1;
      paint(i);
      toggle(i);
      return;
    }
    var slider = document.querySelector('[data-slider="' + i + '"]');
    if (slider) slider.value = state.step[i];
    paint(i);
  }, 90);
}

function buildToggle() {
  var host = document.getElementById("chronology-toggle");
  host.innerHTML = D.chronologies.map(function (entry) {
    return '<button data-chronology="' + entry[0] + '" aria-pressed="'
      + (entry[0] === state.chronology) + '">' + entry[1]
      + (entry[2] ? " \\u2020" : "") + "</button>";
  }).join("");
  var buttons = host.querySelectorAll("button");
  for (var i = 0; i < buttons.length; i++) {
    buttons[i].onclick = function () {
      var key = this.getAttribute("data-chronology");
      if (key === state.chronology) return;
      Object.keys(state.timer).forEach(function (k) {
        if (state.timer[k]) { clearInterval(state.timer[k]); state.timer[k] = null; }
      });
      state.chronology = key;
      state.step = {};
      for (var b = 0; b < buttons.length; b++) {
        buttons[b].setAttribute("aria-pressed",
          buttons[b].getAttribute("data-chronology") === key);
      }
      render();
    };
  }
}

function fail(message) {
  document.getElementById("panels").innerHTML =
    '<p class="note">Could not load data.json, so the maps are not drawn: '
    + message + "</p>";
}

fetch("__DATA__")
  .then(function (response) {
    if (!response.ok) throw new Error("HTTP " + response.status);
    return response.json();
  })
  .then(function (data) {
    D = data;
    state.chronology = D.chronologies[0][0];
    buildToggle();
    render();
  })
  .catch(function (error) { fail(String(error)); });
</script>
</body>
</html>
"""


def build() -> Tuple[str, str]:
    """The page and its payload, as (html, json)."""
    import card

    presets = json.loads(PRESETS.read_text(encoding="utf-8"))
    coastlines = json.loads(COASTLINES.read_text(encoding="utf-8"))

    from card.grid import load_occurrences
    dataset = load_occurrences(OCCURRENCES)
    occ_doc = json.loads(
        gzip.decompress(OCCURRENCES.read_bytes()).decode("utf-8"))

    panels: List[Dict[str, Any]] = []
    order: Optional[List[Tuple[float, float]]] = None
    for chronology_key in CHRONOLOGIES:
        for boundary in BOUNDARIES:
            built = panel(boundary, presets, dataset, coastlines,
                          chronology_key, order)
            order = built["order"]
            panels.append(built)

    # The sharing in `shared_tables` is only sound while the panels really do
    # agree on everything but the dates. Asserted, not assumed: a future
    # change to the mapping that broke monotonicity would otherwise show up
    # as cells quietly carrying another calibration's taxon.
    base = panels[0]
    for other in panels[1:]:
        for field in ("taxon", "region", "occurrences", "taxa", "secular",
                      "period", "lat", "lng"):
            mine = [cell[field] for cell in base["cells"]]
            theirs = [cell[field] for cell in other["cells"]]
            if mine != theirs:
                raise SystemExit(
                    f"{other['key']}: cells disagree with {base['key']} on "
                    f"{field!r}; the panels cannot share one cell table")
        for field in ("secular", "period", "slice", "cells", "ties", "occupied"):
            if [s[field] for s in base["steps"]] != \
                    [s[field] for s in other["steps"]]:
                raise SystemExit(
                    f"{other['key']}: steps disagree with {base['key']} on "
                    f"{field!r}; the panels cannot share one step table")

    tables = shared_tables(panels)
    single = sum(1 for cell in base["cells"] if cell["occurrences"] == 1)

    # The largest the chronology moves any day on either map, as a share of
    # the Masoretic value. Measured so the page cannot claim a figure the
    # data stopped supporting.
    worst = 0.0
    by_key = {p["key"]: p for p in panels}
    for boundary in BOUNDARIES:
        first = by_key[f"{CHRONOLOGIES[0]}-{boundary}"]
        for chronology_key in CHRONOLOGIES[1:]:
            other = by_key[f"{chronology_key}-{boundary}"]
            for a, b in zip(first["cells"], other["cells"]):
                if a["day"] and b["day"]:
                    worst = max(worst, abs(b["day"] - a["day"]) / a["day"])

    payload = {
        "view": VIEW,
        "scale": SCALE,
        "width": round((VIEW["east"] - VIEW["west"]) * SCALE, 1),
        "height": round((VIEW["north"] - VIEW["south"]) * SCALE, 1),
        "cellDegrees": dataset.cell_degrees,
        "floodDays": base["floodDays"],
        "wideBracket": WIDE_BRACKET,
        "coast": [coast_paths(s["rings"]) for s in coastlines["slices"]],
        "cells": tables["cells"],
        "steps": tables["steps"],
        "chronologies": [
            [key, presets_label(panels, key),
             bool(presets["chronologies"][key].get("provisional"))]
            for key in CHRONOLOGIES
        ],
        "chronEffect": f"{worst * 100:.0f}%",
        "singleCell": f"{single:,}",
        "panels": [
            {
                "key": p["key"],
                "boundary": p["boundary"],
                "chronology": p["chronology"],
                "label": p["label"],
                "boundarySecular": p["boundarySecular"],
                "chronologyLabel": p["chronologyLabel"],
                "provisional": p["provisional"],
                "floodEndAge": p["floodEndAge"],
                "firstDay": p["firstDay"],
                "lastDay": p["lastDay"],
                "span": p["daySpan"],
                "medianBracket": p["medianBracket"],
                "wideCells": p["wideCells"],
                "afterFlood": p["afterFlood"],
                "outOfRange": p["outOfRange"],
                "bins": p["bins"],
                "regions": p["regions"],
                "cellDays": [c["day"] for c in p["cells"]],
                "cellAfters": [c["after"] for c in p["cells"]],
                "cellBrackets": [c["bracket"] for c in p["cells"]],
                "stepDays": [s["day"] for s in p["steps"]],
                "stepAfters": [s["after"] for s in p["steps"]],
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
        "__SECULAR_OLD__": f"{occ_doc['summary']['oldest_early']:g}",
        "__SECULAR_YOUNG__": f"{occ_doc['summary']['youngest_late']:g}",
        "__PAIRS__": f"{len(base['cells']) and sum(c['taxa'] for c in base['cells']):,}",
        "__CELLS__": f"{len(base['cells']):,}",
        "__SLICES__": str(len(ages)),
        "__SLICE_SPAN__": f"{max(ages) - min(ages):g}",
        "__UNPLACED__": f"{occ_doc['filtering']['dropped'].get('no reconstructed position', 0):,}",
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
