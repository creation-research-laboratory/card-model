#!/usr/bin/env python3
"""
Build the proboscidean migration artifact: one self-contained HTML page.

    python analysis/proboscidea_migration/build.py            # write out/index.html
    python analysis/proboscidea_migration/build.py --check     # fail if it is stale
    python analysis/proboscidea_migration/build.py -o /tmp/x.html

The page has no network access, no CDN and no build step beyond this script:
inline CSS, one inline script, inline data. It opens from the filesystem.

**What it draws.** Two panels side by side, K/Pg and N/Q, each a
Pacific-centred equirectangular map of 2-degree cells coloured by when the
clade first reaches them, with a step control over the distinct arrival
instants, an arrivals-per-year strip and the per-region table. They are two
panels rather than one map with a switch because at K/Pg every arrival is
after the Flood and at N/Q 47% of them are inside the Flood year, where "a
species arrived in this cell" is a burial event and not a migration one. See
`proboscidea_migration_plan.md` section 2.4.

**Why it is static.** The two calibrations are solved exactly at build time by
`card.calibrate.solve_flood_rate`, so there is no Pyodide, no interpolation
grid and no error budget to defend -- the numbers on the page are the ones
`card grid` writes.

**No build timestamp.** The plan asked for one; it is deliberately absent, so
that `--check` can compare bytes. The page records what a reader actually
needs -- when PBDB was queried, and which version of `card` mapped it -- both
of which come from the inputs. A build time would say nothing those do not and
would make the artifact differ from itself on every run.

**The projection.** Longitudes are shifted by `lng + 360 if lng < -30`, which
puts west Africa at the left edge and North America at the right, with
Beringia in the middle. Unshifted, the two continents the Bering crossing
connects sit at opposite edges of the image. Land polygons that straddle the
shift meridian are split at it here, once, at build time.

Stdlib plus `card`. No matplotlib, no cartopy, no tiles.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
ANALYSIS = HERE.parent
ROOT = ANALYSIS.parent
DATA = ANALYSIS / "data"
OUT = HERE / "out" / "index.html"

OCCURRENCES = DATA / "proboscidea-occs.json"
LAND = DATA / "land-110m.json"
PRESETS = ROOT / "web" / "presets" / "presets.json"

#: The two post-Flood contacts the artifact compares, as `presets.json` keys.
BOUNDARIES = ("kpg", "nq")

#: The chronologies the toggle offers, as `presets.json` keys. The first is
#: the one the page opens on. Both are drawn from the same presets the web
#: app uses, so the page cannot offer a chronology the package never
#: validated -- and `presets.json` marks the Septuagint provisional, which
#: the page repeats rather than quietly presenting the two as equals.
CHRONOLOGIES = ("masoretic", "septuagint")

#: Longitudes below this are shifted east by 360, which rotates the map so
#: that Beringia is in the middle instead of torn across the two edges.
SHIFT_MERIDIAN = -30.0

#: Drawn extent in the shifted frame, with a little margin on the data's own
#: -18..322 by -42..74 (plan section 5.3; South America pushed the east edge
#: out from 305 and the south edge down from -42, where a cell sat exactly on
#: the boundary).
VIEW = {"west": -25.0, "east": 332.0, "south": -48.0, "north": 80.0}

#: Pixels per degree.
SCALE = 2.6

#: A cell whose arrival bracket is wider than this fraction of the window is
#: hatched: its place in the sequence is not meaningful.
WIDE_BRACKET = 0.25

TITLE = "Proboscidean arrivals in young-earth time"

SEARCH_TEXT = " ".join("""
Two world maps showing when elephants and their extinct relatives first
appear in each 2-degree grid square, dated under a young-earth radiometric
decay model at two different calibration settings. Step through the arrival
instants with a slider to watch the distribution fill in, hover a cell for
its species, date and uncertainty, and compare the per-region arrival tables
below. A paleontology data visualisation built from Paleobiology Database
occurrence records; a fossil first-appearance map.
""".split())

#: Cenozoic epochs, as (name, base in Ma, top in Ma), oldest first --
#: International Chronostratigraphic Chart v2023/09.  An arrival instant is a
#: secular age, so it lands in one of these; the page names it because "13.32
#: Ma" means nothing to most readers and "Middle Miocene" does.
#:
#: These are the secular timescale's own divisions, quoted to place the
#: reader, not something the model derives.  The oldest occurrence in the
#: dataset is 59.24 Ma, so the Paleocene is the oldest epoch reachable.
EPOCHS = (
    ("Paleocene", 66.0, 56.0),
    ("Eocene", 56.0, 33.9),
    ("Oligocene", 33.9, 23.03),
    ("Miocene", 23.03, 5.333),
    ("Pliocene", 5.333, 2.58),
    ("Pleistocene", 2.58, 0.0117),
    ("Holocene", 0.0117, 0.0),
)


class BuildError(RuntimeError):
    """Something the page cannot be built from."""


# -------------------------------------------------------------- projection

def shift(lng: float) -> float:
    """Longitude in the Pacific-centred frame."""
    return lng + 360.0 if lng < SHIFT_MERIDIAN else lng


def project(lat: float, lng: float) -> Tuple[float, float]:
    """(x, y) in page pixels, y down."""
    return ((shift(lng) - VIEW["west"]) * SCALE,
            (VIEW["north"] - lat) * SCALE)


def split_at_meridian(ring: Sequence[Sequence[float]]) -> List[List[List[float]]]:
    """
    Cut a ring where it crosses the shift meridian.

    A polygon spanning it would otherwise be drawn as a band straight across
    the map: in the shifted frame its vertices jump by 360 degrees. Splitting
    at build time keeps the page's drawing code to a single `M ... L ...`.

    The ring is closed, and its first vertex is wherever the source happened
    to start it, so the last piece and the first are one piece of coastline
    unless the closing edge itself crosses. Joining them is not a nicety: a
    ring that crosses an even number of times -- Greenland crosses four --
    otherwise ends with a one-vertex fragment at each end, and dropping those
    drops real coastline.
    """
    pieces: List[List[List[float]]] = [[]]
    previous: Optional[float] = None
    for lng, lat in ring:
        x = shift(float(lng))
        if previous is not None and abs(x - previous) > 180.0:
            pieces.append([])
        pieces[-1].append([x, float(lat)])
        previous = x

    if len(pieces) > 1 and previous is not None:
        first_x = pieces[0][0][0]
        if abs(first_x - previous) <= 180.0:
            pieces[0] = pieces.pop() + pieces[0]

    return [piece for piece in pieces if len(piece) >= 2]


def land_paths(land: Dict[str, Any]) -> List[str]:
    """The coastline as SVG path data in the shifted frame."""
    paths = []
    for ring in land["polygons"]:
        for piece in split_at_meridian(ring):
            points = [
                f"{(x - VIEW['west']) * SCALE:.1f},"
                f"{(VIEW['north'] - lat) * SCALE:.1f}"
                for x, lat in piece
            ]
            paths.append("M" + "L".join(points) + "Z")
    return paths


def epoch_for(secular_age: float) -> Optional[str]:
    """
    The Cenozoic epoch a secular age falls in, or None above the chart.

    An epoch owns its base -- its older bound -- and not its top, which is
    the stratigraphers' own convention: a boundary age is the base of the
    younger unit, so 2.58 Ma is Pleistocene and 5.333 Ma is Pliocene. Without
    a rule either way a boundary date would fall in both epochs or neither.

    Args:
        secular_age: Years before present, not Ma.

    Returns:
        The epoch's name, or None for an age older than the Paleocene.
    """
    ma = secular_age / 1e6
    for name, base, top in EPOCHS:
        if top < ma <= base or (ma == 0.0 and top == 0.0):
            return name
    return None


# ------------------------------------------------------------------- model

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
    """Solve one preset exactly, as `generate_precomputed.py` does."""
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


def panel(key: str, presets: Dict[str, Any], dataset, chronology_key: str,
          order: Optional[List[Tuple[float, float]]] = None) -> Dict[str, Any]:
    """
    Everything one map panel needs, as plain JSON-able values.

    Args:
        key: A `post_flood_boundaries` key.
        presets: The parsed `presets.json`.
        dataset: The occurrences.
        chronology_key: A `chronologies` key.
        order: The shared cell order, as (lat, lng) pairs, so this panel's
            `cells` lines up with every other panel's and with the page's one
            cell table. The first panel built passes None and defines it.
    """
    from card.grid import (arrival_bins, cell_frames, first_arrival_by_label,
                           map_arrivals)
    from card.ranges import (days_after_onset, window_for,
                             years_after_flood)

    chronology, chron_spec = chronology_for(chronology_key, presets)
    label, model = calibration(key, presets, chronology)
    arrivals = map_arrivals(model, chronology, dataset)
    frames = cell_frames(arrivals)
    window = window_for([a.arrival for a in arrivals], chronology)

    oldest = max((a.true_age for a in arrivals if a.true_age is not None),
                 default=chronology.flood_end_age)
    youngest = min((a.true_age for a in arrivals if a.true_age is not None),
                   default=0.0)
    span = max(oldest - youngest, 1.0)

    # Cells, each at its earliest arrival, with what a reader must be told
    # about it: how many occurrences it rests on and how wide its bracket is.
    cells: Dict[Tuple[float, float], Dict[str, Any]] = {}
    for arrival in arrivals:
        if arrival.true_age is None:
            continue
        key_ = (arrival.cell.lat, arrival.cell.lng)
        current = cells.get(key_)
        # Against the full-precision age, not the rounded one that goes into
        # the page: comparing a candidate with a rounded incumbent lets a
        # later pair displace an earlier one that rounded down to it.
        if current is None or arrival.true_age > current["exact"]:
            width = arrival.bracket_width
            cells[key_] = {
                "lat": arrival.cell.lat,
                "lng": arrival.cell.lng,
                "exact": arrival.true_age,
                "age": round(arrival.true_age, 2),
                "epoch": epoch_for(arrival.arrival.fad_secular_age),
                "taxon": arrival.taxon,
                "region": arrival.label,
                "occurrences": arrival.occurrences,
                "bracket": None if width is None else round(width, 1),
                "wide": width is not None and width > WIDE_BRACKET * span,
                "in_flood": arrival.true_age >= chronology.flood_end_age,
            }
    for key_, cell in cells.items():
        cell["taxa"] = sum(1 for a in arrivals
                           if (a.cell.lat, a.cell.lng) == key_
                           and a.true_age is not None)
        del cell["exact"]          # a comparison key, not page data

    # One order for every panel. The mapping is monotone, so each cell's
    # earliest arrival is the same (taxon, cell) pair under every chronology
    # and contact -- only its young-earth date moves. That is what lets the
    # page hold one cell table and four sets of dates rather than four
    # copies of everything.
    if order is None:
        order = sorted(cells, key=lambda k: (-cells[k]["age"], k))
    else:
        assert set(order) == set(cells), "panels disagree about the cells"
    ordered = [cells[k] for k in order]

    steps = [{
        "age": round(frame.true_age, 2),
        "secular": frame.secular_age,
        "cells": [[c.lat, c.lng] for c in frame.entered],
        "entered": len(frame.entered),
        "ties": frame.ties,
        "occupied": frame.occupied,
        "in_flood": frame.true_age >= chronology.flood_end_age,
        # Days after the Flood's onset inside it, years after its end beyond
        # it, and never one converted into the other -- the rule card.ranges
        # keeps.  Each is null on the other side, so the page cannot print a
        # day as a year by reaching for the wrong field.
        "epoch": epoch_for(frame.secular_age),
        "flood_day": round(days_after_onset(frame.true_age, chronology), 2)
        if frame.true_age >= chronology.flood_end_age else None,
        "after": round(years_after_flood(frame.true_age, chronology), 2)
        if frame.true_age < chronology.flood_end_age else None,
    } for frame in frames]

    bins = [{
        "phase": b.phase, "lo": b.lo, "hi": b.hi, "unit": b.unit,
        "arrivals": b.originations, "rate": b.origination_rate,
    } for b in arrival_bins(arrivals, chronology) if b.originations]

    regions = [{
        "region": r.label, "cells": r.cells,
        "earliest": None if r.earliest is None else round(r.earliest, 1),
        "median": None if r.middle is None else round(r.middle, 1),
        "latest": None if r.latest is None else round(r.latest, 1),
        "out_of_range": r.out_of_range,
    } for r in first_arrival_by_label(arrivals)]

    params = model.params
    return {
        "key": f"{chronology_key}-{key}",
        "boundary": key,
        "chronology": chronology_key,
        "chronology_label": chron_spec["label"],
        "provisional": bool(chron_spec.get("provisional")),
        "order": order,
        "label": label,
        "secular_age": presets["post_flood_boundaries"][key]["secular_age"],
        "layout": window.layout,
        "pairs": len(arrivals),
        "in_flood": window.in_flood,
        "post_flood": window.post_flood,
        "out_of_range": window.out_of_range,
        "oldest": round(oldest, 2),
        "youngest": round(youngest, 2),
        "flood_end_age": chronology.flood_end_age,
        "window_first": None if window.post_flood_years is None
        else round(window.post_flood_years[0], 2),
        "window_last": None if window.post_flood_years is None
        else round(window.post_flood_years[1], 2),
        "flood_days": None if window.flood_days is None
        else [round(v, 2) for v in window.flood_days],
        "pairBracketMedian": round(median(
            [a.bracket_width for a in arrivals
             if a.bracket_width is not None]), 1),
        "parameters": {"lambda_F": params.lambda_F, "k_F": params.k_F,
                       "k_PF": params.k_PF},
        "cells": ordered,
        "steps": steps,
        "bins": bins,
        "regions": regions,
    }


# -------------------------------------------------------------------- page

def presets_label(panels: Sequence[Dict[str, Any]], key: str) -> str:
    """A chronology's display label, off the panels that used it."""
    for panel_ in panels:
        if panel_["chronology"] == key:
            return str(panel_["chronology_label"])
    return key


def render(panels: Sequence[Dict[str, Any]], dataset, land: Dict[str, Any],
           version: str) -> str:
    """The whole document."""
    source = dataset.source or {}

    # One cell table and one step table for the whole page, with each panel
    # carrying only the numbers that move. Every panel's cells and steps are
    # in the same order and describe the same (taxon, cell) pairs -- the
    # mapping is monotone, so a chronology or a contact changes the dates and
    # nothing else -- so four panels of full records would be four copies of
    # the same strings. `shared` holds what they agree on.
    base = panels[0]
    opening = [p for p in panels if p["chronology"] == CHRONOLOGIES[0]]
    shared_cells = [{k: cell[k] for k in
                     ("lat", "lng", "taxon", "region", "occurrences", "taxa",
                      "epoch")}
                    for cell in base["cells"]]
    shared_steps = [{"secular": step["secular"], "epoch": step["epoch"],
                     "cells": step["cells"], "ties": step["ties"],
                     "occupied": step["occupied"]}
                    for step in base["steps"]]

    thin = []
    for panel_ in panels:
        rest = {k: v for k, v in panel_.items()
                if k not in ("cells", "steps")}
        rest["cellAges"] = [c["age"] for c in panel_["cells"]]
        rest["cellBrackets"] = [c["bracket"] for c in panel_["cells"]]
        rest["stepAges"] = [s["age"] for s in panel_["steps"]]
        rest["stepDays"] = [s["flood_day"] for s in panel_["steps"]]
        rest["stepAfters"] = [s["after"] for s in panel_["steps"]]
        thin.append(rest)

    payload = {
        "panels": thin,
        "cells": shared_cells,
        "steps": shared_steps,
        "boundaries": list(BOUNDARIES),
        "chronologies": [
            {"key": key,
             "label": presets_label(panels, key),
             "provisional": any(p["provisional"] for p in panels
                                if p["chronology"] == key)}
            for key in CHRONOLOGIES
        ],
        "wideBracket": WIDE_BRACKET,
        "view": VIEW,
        "scale": SCALE,
        "land": land_paths(land),
        "regions": {"AFR": "Africa",
                    "ASI": "Asia (PBDB, incl. Arabia)",
                    "EUR": "Europe (PBDB, incl. European Russia)",
                    "NOA": "North America (PBDB, incl. Central America)",
                    "SOA": "South America"},
    }
    data = json.dumps(payload, separators=(",", ":"), sort_keys=False)
    first = opening[0]

    # The comparison the artifact exists to make, measured rather than
    # asserted: how far apart the regions' leading edges are under each
    # calibration. At N/Q the spread collapses into the Flood year, so the
    # ordering survives in name only.
    def spread(panel: Dict[str, Any]) -> float:
        ages = [r["earliest"] for r in panel["regions"]
                if r["earliest"] is not None]
        return max(ages) - min(ages) if ages else 0.0

    spreads = [spread(panel) for panel in opening]
    in_flood_cells = [sum(1 for c in panel["cells"] if c["in_flood"])
                      for panel in opening]

    # Two figures the caveats quote, measured rather than typed: a cell's
    # colour is its *earliest* arrival, so the number that bears on the map is
    # how many of those rest on one occurrence -- not how many cells hold one
    # occurrence in all, which is smaller and answers a different question.
    single_arrival_cells = sum(1 for c in first["cells"]
                               if c["occurrences"] == 1)
    widths = sorted(c["bracket"] for c in first["cells"]
                    if c["bracket"] is not None)
    median_bracket = round(widths[len(widths) // 2]) if widths else 0
    window_years = round(first["oldest"] - first["youngest"])
    # Spelled from the data: this said "three", then "four", and was wrong
    # within a day each time.
    n_regions = len(first["regions"])
    count_word = {2: "two", 3: "three", 4: "four", 5: "five",
                  6: "six"}.get(n_regions, str(n_regions))

    def esc(value: Any) -> str:
        return html.escape(str(value), quote=True)

    return f"""<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(TITLE)}</title>
<meta name="claude:search" content="{esc(SEARCH_TEXT)}">
<style>
:root {{
  --ink: #16191d; --muted: #5c6672; --rule: #d8dde3; --bg: #fbfbfa;
  --panel: #ffffff; --land: #e8e6e0; --coast: #c9c5bc; --grid: #eceae5;
  --warn-bg: #fdf6e3; --warn-rule: #d9c89a;
  --old: #2b3a67; --mid: #3f8f9d; --new: #e0a33e; --flood: #9b3d2e;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; padding: 2rem 1.5rem 4rem; background: var(--bg); color: var(--ink);
  font: 16px/1.55 "Iowan Old Style", Palatino, Georgia, serif;
}}
main {{ max-width: 1180px; margin: 0 auto; }}
h1 {{ font-size: 1.9rem; line-height: 1.2; margin: 0 0 .4rem; }}
h2 {{ font-size: 1.25rem; margin: 2.5rem 0 .6rem; }}
h3 {{ font-size: 1rem; margin: 0 0 .3rem; }}
p {{ margin: .6rem 0; max-width: 46rem; }}
.sub {{ color: var(--muted); margin-top: 0; }}
.caveat {{
  background: var(--warn-bg); border: 1px solid var(--warn-rule);
  border-radius: 4px; padding: .6rem 1.25rem; margin: 2rem 0;
  max-width: 54rem;
}}
.caveat > summary {{
  cursor: pointer; font-weight: bold; padding: .3rem 0;
}}
.caveat > summary:hover {{ color: var(--flood); }}
.caveat[open] {{ padding-bottom: 1rem; }}
.caveat[open] > summary {{ margin-bottom: .4rem; }}
.caveat ul {{ margin: .4rem 0 0; padding-left: 1.1rem; }}
.caveat li {{ margin: .35rem 0; }}
.jump {{
  font-size: .92rem; border-left: 3px solid var(--warn-rule);
  padding-left: .8rem; color: var(--muted); margin: 1.2rem 0 1.6rem;
}}
.jump a {{ color: inherit; }}
.chronology {{ margin: 1.5rem 0 1rem; }}
.chronology .toggle {{ display: flex; gap: .4rem; flex-wrap: wrap; }}
.chronology .toggle button {{ font-size: .9rem; padding: .3rem 1rem; }}
.chronology .toggle button.on {{
  background: var(--ink); color: var(--bg); border-color: var(--ink);
}}
.chronology .note {{
  font-size: .88rem; color: var(--muted); margin: .5rem 0 0; max-width: 46rem;
}}
.chronology .note .provisional {{ color: var(--flood); }}
.panels {{ display: grid; gap: 1.75rem; grid-template-columns: 1fr; }}
@media (min-width: 1100px) {{ .panels {{ grid-template-columns: 1fr 1fr; }} }}
.panel {{
  background: var(--panel); border: 1px solid var(--rule); border-radius: 5px;
  padding: 1rem 1.1rem 1.25rem;
}}
.panel header {{ border-bottom: 1px solid var(--rule); padding-bottom: .6rem; }}
.panel .note {{ font-size: .86rem; color: var(--muted); margin: .35rem 0 0; }}
.panel.split header {{ border-bottom-color: var(--flood); }}
svg.map {{ width: 100%; height: auto; display: block; margin: .8rem 0 .4rem; }}
svg.map .graticule {{ stroke: var(--grid); stroke-width: .5; fill: none; }}
svg.map .land {{ fill: var(--land); stroke: var(--coast); stroke-width: .6; }}
svg.map .cell {{ stroke: rgba(255,255,255,.65); stroke-width: .4; }}
svg.map .cell.pending {{ display: none; }}
svg.map .cell.entering {{ stroke: #16191d; stroke-width: 1.4; }}
.controls {{ display: flex; gap: .6rem; align-items: center; flex-wrap: wrap;
  margin-top: .5rem; font-size: .9rem; }}
.controls input[type=range] {{ flex: 1 1 10rem; min-width: 8rem; }}
button {{
  font: inherit; font-size: .85rem; padding: .25rem .8rem; cursor: pointer;
  border: 1px solid var(--rule); background: #fff; border-radius: 3px;
}}
button:hover {{ border-color: var(--muted); }}
.readout {{ font-size: .88rem; margin-top: .5rem; min-height: 3.2em; }}
.readout b {{ font-variant-numeric: tabular-nums; }}
.readout .epoch {{
  display: inline-block; background: var(--ink); color: var(--bg);
  border-radius: 3px; padding: .05rem .45rem; margin-right: .5rem;
  font-size: .78rem; letter-spacing: .02em; vertical-align: 1px;
}}
.readout .flood {{ color: var(--flood); font-weight: bold; }}
table {{ border-collapse: collapse; font-size: .88rem; margin: .6rem 0; }}
th, td {{ text-align: right; padding: .25rem .6rem; border-bottom: 1px solid var(--rule); }}
th:first-child, td:first-child {{ text-align: left; }}
thead th {{ border-bottom: 1.5px solid var(--muted); font-weight: normal;
  color: var(--muted); }}
.strip {{ display: block; width: 100%; height: auto; margin: .4rem 0; }}
.strip rect {{ fill: var(--mid); }}
.strip rect.flood {{ fill: var(--flood); }}
.legend {{ display: flex; gap: 1rem; flex-wrap: wrap; font-size: .82rem;
  color: var(--muted); align-items: center; margin-top: .3rem; }}
.swatch {{ display: inline-block; width: 2.4rem; height: .7rem;
  vertical-align: -1px; border-radius: 2px; }}
footer {{ margin-top: 3rem; padding-top: 1rem; border-top: 1px solid var(--rule);
  font-size: .82rem; color: var(--muted); }}
footer code {{ font-size: .95em; }}
</style>
<main>
<h1>{esc(TITLE)}</h1>
<p class="sub">Every Proboscidea occurrence in the Paleobiology Database that
carries a continent, gridded into 2&deg; cells and mapped through the CARD
model at two post-Flood contacts.</p>

<p>Each cell is coloured by when a proboscidean first appears in it, under an
assumed calibration. The left panel sets the post-Flood contact at the
Cretaceous&ndash;Paleogene boundary, the right at the Neogene&ndash;Quaternary
boundary. They are drawn as two panels rather than one map with a switch
because they are not the same object: at K/Pg every arrival falls after the
Flood, and at N/Q {esc(opening[1]['in_flood'])} of
{esc(opening[1]['pairs'])} fall <em>inside the Flood year</em>, where an
arrival is a burial event and not a migration.</p>

<div class="chronology">
<div class="toggle" id="chronology-toggle" role="group"
     aria-label="Biblical chronology"></div>
<p class="note" id="chronology-note"></p>
</div>

<p class="jump">Before drawing anything from these maps, read <a
href="#caveats">what this does and does not show</a> &mdash; seven things
that bound what the pictures can mean.</p>

<div class="panels" id="panels"></div>

<h2>First arrival by region</h2>
<p>Each cell counted once, at its earliest arrival. <b>Read the leading edge,
not the median.</b> Vary the coordinate filter and the leading edge barely
moves &mdash; it is identical for Africa and Asia and shifts 36 years for
North America &mdash; while the medians move by as much as a factor of six.
The median column is not even monotone here: Europe's is the oldest of the
{esc(count_word)}, older than Asia's, because its occupied cells are dense
and uniformly well dated rather than spread across the whole window, so it
measures sampling as much as timing. The leading edges are monotone, in the
order biogeography expects &mdash; Europe between Asia and North America,
South America last, which is where the Great American Biotic Interchange
puts it.</p>

<p><b>The ordering survives only under K/Pg.</b> At the K/Pg contact the
{esc(count_word)} leading edges are <span data-fill="spreadKpg"></span> apart,
Africa first. At N/Q they are <span data-fill="spreadNq"></span> apart
&mdash; about <span data-fill="spreadNqDays"></span> &mdash; because
{esc(in_flood_cells[1])} of {esc(len(opening[1]['cells']))} cells are first
occupied <em>during the Flood year</em>, Africa's and Asia's leading edges
among them. Africa still comes first by the arithmetic, but a lead of days
inside a year of global deposition is not a migration signal, and the median
African and Asian cells are inside the Flood too.</p>

<div id="regions"></div>

<details class="caveat" id="caveats">
<summary>What this does and does not show &mdash; seven things to read first</summary>
<ul>
<li><b>The compression is imposed, not inferred.</b> The calibration is fitted
to radiometric date pairs; the occurrences are then mapped through it. Nothing
here is evidence for the decay model, and no migration rate is measured.</li>
<li><b>There are {esc(len(first['steps']))} steps, not
{esc(first['pairs'])}.</b> The cells are first occupied at only
{esc(len(first['steps']))} distinct instants, and the largest fills
{esc(max(len(s['cells']) for s in first['steps']))} of
{esc(len(first['cells']))} cells at once, because the occurrences behind them
share one stratigraphic bin. The control steps through those instants; it does
not interpolate between them.</li>
<li><b>A single arrival is dated to a fifth of the axis, at best.</b>
Across the {esc(len(first["cells"]))} cells drawn here the median bracket is
<span data-fill="cellBracket"></span>, which is
<span data-fill="bracketShare"></span> of the window the arrivals span.
(Over all {esc(first["pairs"])} <em>(taxon, cell)</em> pairs, which is what
the CSV reports, the median is <span data-fill="pairBracket"></span>.) Either
way it is comparable to the gaps between regions below. Cells whose bracket
exceeds a quarter of the window are hatched.</li>
<li><b>No route is drawn, though both crossings have taxa behind them.</b>
Twenty-five species occur on two or more continents and six on three. The two
long steps the ordering implies are each carried by named taxa:
<em>Mammuthus primigenius</em> occurs in Asia, Europe and North America, and
three gomphothere species (<em>Cuvieronius hyodon</em>, <em>C. tropicus</em>,
<em>Mastotherium hyodon</em>) occur in both Americas. Against that, 12 of the
25 are merely Asia&ndash;Europe pairs across a shared land border, and no
occupied cell lies in the 28&deg; of the Bering strip. This map draws no
arrows.</li>
<li><b>Most of these colours are set by one fossil.</b>
{esc(single_arrival_cells)} of {esc(len(first["cells"]))} cells have their
first arrival &mdash; the thing the colour shows &mdash; resting on a single
occurrence, and 95 of 203 species never leave one cell. Sampling is not
uniform either: the dense North American band is partly a map of where people
have collected, and 533 of Africa's 679 species-rank records carry no stated
coordinate basis, against 53 of Europe's 716.</li>
<li><b>A blank region is a real absence.</b> All five PBDB continents
holding proboscideans are drawn; the only records excluded for geography are
five that carry no continent code at all. So the empty Bering strip is
something the record does not contain, not something this page did not
fetch.</li>
<li><b>The geography is modern.</b> Coordinates are not rotated to any
paleogeographic reconstruction. That is weakest in the right panel, whose
in-Flood arrivals fall in the one interval a catastrophic-plate-tectonics
account puts large continental motion in.</li>
</ul>
</details>

<footer>
<p>Occurrences: {esc(source.get('name', 'unknown'))},
{esc(source.get('license', 'licence unstated'))}, taxon
<code>{esc(source.get('taxon_id', '?'))}</code>, retrieved
{esc(source.get('retrieved', 'unknown'))} &mdash;
{esc(len(dataset.occurrences))} occurrences kept, rank
{esc(dataset.rank or 'unstated')}. Coastline: Natural Earth 1:110m land,
public domain. Calibrations solved by <code>card {esc(version)}</code>
(<code>card.calibrate.solve_flood_rate</code>) against the anchors in
<code>web/presets/presets.json</code>; the same numbers come from
<code>card grid &lt;dataset&gt; --config &lt;run.yaml&gt;</code>.</p>
<p>Neither the occurrence dataset nor the boundary ages have been reviewed by
a person. This page carries no build timestamp on purpose: everything in it is
a function of its inputs, so it can be rebuilt byte for byte with
<code>build.py --check</code>.</p>
</footer>
</main>

<script id="card-data" type="application/json">{data}</script>
<script>
(function () {{
  "use strict";
  var D = JSON.parse(document.getElementById("card-data").textContent);
  var W = Math.round((D.view.east - D.view.west) * D.scale);
  var H = Math.round((D.view.north - D.view.south) * D.scale);
  var SVG = "http://www.w3.org/2000/svg";

  // The shared cell and step tables joined with one panel's dates. Every
  // panel describes the same cells in the same order, so this is a zip, not
  // a lookup.
  function view(panel) {{
    var span = Math.max(panel.oldest - panel.youngest, 1);
    var cells = D.cells.map(function (c, i) {{
      var bracket = panel.cellBrackets[i];
      var age = panel.cellAges[i];
      return {{
        lat: c.lat, lng: c.lng, taxon: c.taxon, region: c.region,
        occurrences: c.occurrences, taxa: c.taxa, epoch: c.epoch,
        age: age, bracket: bracket,
        wide: bracket !== null && bracket > D.wideBracket * span,
        in_flood: age >= panel.flood_end_age
      }};
    }});
    var steps = D.steps.map(function (s, i) {{
      var age = panel.stepAges[i];
      return {{
        secular: s.secular, epoch: s.epoch, cells: s.cells, ties: s.ties,
        occupied: s.occupied, age: age,
        in_flood: age >= panel.flood_end_age,
        flood_day: panel.stepDays[i], after: panel.stepAfters[i]
      }};
    }});
    return {{panel: panel, cells: cells, steps: steps, span: span}};
  }}

  function el(name, attrs, text) {{
    var node = document.createElementNS(SVG, name);
    for (var k in attrs) node.setAttribute(k, attrs[k]);
    if (text !== undefined) node.textContent = text;
    return node;
  }}
  function h(name, cls, text) {{
    var node = document.createElement(name);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }}
  function x(lng) {{
    var s = lng < -30 ? lng + 360 : lng;
    return (s - D.view.west) * D.scale;
  }}
  function y(lat) {{ return (D.view.north - lat) * D.scale; }}
  function key(lat, lng) {{ return lat + "|" + lng; }}

  // Oldest arrivals dark blue, youngest amber; in-Flood cells red, because
  // they are a different kind of event and must not read as "very early".
  function colour(cell, panel) {{
    if (cell.in_flood) return "#9b3d2e";
    var span = Math.max(panel.oldest - panel.youngest, 1);
    var t = (panel.oldest - cell.age) / span;
    var stops = [[43, 58, 103], [63, 143, 157], [224, 163, 62]];
    var i = t < 0.5 ? 0 : 1, f = t < 0.5 ? t * 2 : (t - 0.5) * 2;
    var a = stops[i], b = stops[i + 1];
    return "rgb(" + Math.round(a[0] + (b[0] - a[0]) * f) + ","
      + Math.round(a[1] + (b[1] - a[1]) * f) + ","
      + Math.round(a[2] + (b[2] - a[2]) * f) + ")";
  }}

  function hatch(id) {{
    var p = el("pattern", {{id: id, width: 5, height: 5,
      patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)"}});
    p.appendChild(el("rect", {{width: 5, height: 5, fill: "#ffffff",
      "fill-opacity": "0.55"}}));
    p.appendChild(el("rect", {{width: 2, height: 5, fill: "#16191d",
      "fill-opacity": "0.30"}}));
    return p;
  }}

  function buildMap(v) {{
    var panel = v.panel;
    var svg = el("svg", {{class: "map", viewBox: "0 0 " + W + " " + H,
      role: "img", "aria-label": "Cells coloured by first arrival, "
        + panel.label}});
    var defs = el("defs", {{}});
    defs.appendChild(hatch("hatch-" + panel.key));
    svg.appendChild(defs);

    var g = el("g", {{class: "graticule"}});
    for (var lat = -40; lat <= 80; lat += 20)
      g.appendChild(el("line", {{x1: 0, x2: W, y1: y(lat), y2: y(lat)}}));
    for (var s = 0; s <= 300; s += 30) {{
      var px = (s - D.view.west) * D.scale;
      g.appendChild(el("line", {{x1: px, x2: px, y1: 0, y2: H}}));
    }}
    svg.appendChild(g);

    var land = el("g", {{class: "land"}});
    D.land.forEach(function (d) {{ land.appendChild(el("path", {{d: d}})); }});
    svg.appendChild(land);

    var cells = el("g", {{class: "cells"}});
    var nodes = {{}};
    v.cells.forEach(function (c) {{
      var rect = el("rect", {{
        class: "cell pending", x: x(c.lng), y: y(c.lat + 2),
        width: 2 * D.scale, height: 2 * D.scale,
        fill: c.wide ? "url(#hatch-" + panel.key + ")" : colour(c, panel)
      }});
      if (c.wide) {{
        var under = el("rect", {{class: "cell pending", x: x(c.lng),
          y: y(c.lat + 2), width: 2 * D.scale, height: 2 * D.scale,
          fill: colour(c, panel)}});
        under.appendChild(el("title", {{}},
          cellTitle(c) + " \\u2014 bracket wider than a quarter of the window"));
        cells.appendChild(under);
        nodes[key(c.lat, c.lng)] = [under, rect];
      }} else {{
        nodes[key(c.lat, c.lng)] = [rect];
      }}
      rect.appendChild(el("title", {{}}, cellTitle(c)));
      cells.appendChild(rect);
    }});
    svg.appendChild(cells);
    return {{svg: svg, nodes: nodes}};
  }}

  function cellTitle(c) {{
    var bits = [c.taxon, c.age.toFixed(1) + " BP",
      c.occurrences + (c.occurrences === 1 ? " occurrence" : " occurrences"),
      c.taxa + (c.taxa === 1 ? " taxon" : " taxa") + " here"];
    if (c.epoch) bits.push(c.epoch);
    if (c.bracket !== null) bits.push("\\u00b1" + Math.round(c.bracket / 2)
      + " yr");
    if (c.in_flood) bits.push("inside the Flood year");
    return bits.join(" \\u2014 ");
  }}

  function buildStrip(panel) {{
    var rows = panel.bins;
    if (!rows.length) return h("div");
    var w = 560, hh = 56, peak = 0;
    rows.forEach(function (b) {{ peak = Math.max(peak, b.rate); }});
    var svg = el("svg", {{class: "strip", viewBox: "0 0 " + w + " " + hh,
      role: "img", "aria-label": "Arrivals per year, " + panel.label}});
    var n = rows.length, bw = w / n;
    rows.forEach(function (b, i) {{
      var bh = Math.max(1, (b.rate / peak) * (hh - 14));
      var rect = el("rect", {{x: i * bw + 0.5, y: hh - bh - 12,
        width: bw - 1, height: bh}});
      if (b.phase === "flood") rect.setAttribute("class", "flood");
      rect.appendChild(el("title", {{}},
        b.arrivals + " cells, " + b.lo + "\\u2013" + b.hi + " "
        + b.unit + "s " + (b.phase === "flood" ? "after the Flood's onset"
          : "after the Flood's end") + " \\u2014 "
        + b.rate.toFixed(3) + " per " + b.unit));
      svg.appendChild(rect);
    }});
    return svg;
  }}

  function table(rows, columns) {{
    var t = h("table"), head = h("thead"), tr = h("tr");
    columns.forEach(function (c) {{ tr.appendChild(h("th", null, c[0])); }});
    head.appendChild(tr); t.appendChild(head);
    var body = h("tbody");
    rows.forEach(function (row) {{
      var r = h("tr");
      columns.forEach(function (c) {{ r.appendChild(h("td", null, c[1](row))); }});
      body.appendChild(r);
    }});
    t.appendChild(body);
    return t;
  }}

  function buildPanel(v) {{
    var panel = v.panel;
    var box = h("section", "panel" + (panel.layout === "split" ? " split" : ""));
    var header = h("header");
    header.appendChild(h("h3", null, panel.label));
    var inFloodCells = v.cells.filter(function (c) {{
      return c.in_flood; }}).length;
    var note = panel.layout === "split"
      ? panel.in_flood + " of " + panel.pairs
        + " arrivals, and the first occupation of " + inFloodCells + " of "
        + v.cells.length + " cells, fall inside the Flood year (red). "
        + "Those are burial, not migration, and they flatten the ordering "
        + "below."
      : "All " + panel.pairs + " arrivals fall after the Flood, between years "
        + panel.window_first + " and " + panel.window_last + " after its end.";
    header.appendChild(h("p", "note", note));
    box.appendChild(header);

    var map = buildMap(v);
    box.appendChild(map.svg);

    var controls = h("div", "controls");
    var play = h("button", null, "Play");
    var slider = document.createElement("input");
    slider.type = "range"; slider.min = 0; slider.max = v.steps.length - 1;
    slider.value = v.steps.length - 1; slider.step = 1;
    slider.setAttribute("aria-label", "Step through arrival instants");
    controls.appendChild(play);
    controls.appendChild(slider);
    box.appendChild(controls);

    var readout = h("div", "readout");
    box.appendChild(readout);

    function draw(index) {{
      var step = v.steps[index];
      v.cells.forEach(function (c) {{
        var on = c.age >= step.age;
        (map.nodes[key(c.lat, c.lng)] || []).forEach(function (node) {{
          node.setAttribute("class",
            "cell" + (on ? "" : " pending"));
        }});
      }});
      step.cells.forEach(function (pair) {{
        (map.nodes[key(pair[0], pair[1])] || []).forEach(function (node) {{
          node.setAttribute("class", "cell entering");
        }});
      }});
      readout.innerHTML = "";
      var when = step.in_flood
        ? "day " + step.flood_day.toFixed(1) + " of the Flood year"
        : "year " + step.after.toFixed(1) + " after the Flood";
      var line = h("div");
      if (step.epoch) {{
        var tag = h("span", "epoch", step.epoch);
        tag.title = "Secular epoch the mapped date falls in ("
          + (step.secular / 1e6).toFixed(3) + " Ma)";
        line.appendChild(tag);
      }}
      line.appendChild(h("span", null, "Step " + (index + 1) + " of "
        + v.steps.length + ": "));
      var b = h("b", null, step.age.toFixed(1) + " BP");
      line.appendChild(b);
      line.appendChild(h("span", null, " \\u2014 " + when
        + ", from a secular age of "
        + (step.secular / 1e6).toFixed(4) + " Ma."));
      if (step.in_flood) line.appendChild(h("span", "flood", " In the Flood."));
      readout.appendChild(line);
      readout.appendChild(h("div", null,
        "Adds " + step.cells.length + (step.cells.length === 1
          ? " cell" : " cells") + "; " + step.occupied + " of "
        + v.cells.length + " occupied. "
        + step.ties + (step.ties === 1 ? " pair shares" : " pairs share")
        + " this instant."));
    }}

    slider.addEventListener("input", function () {{
      stop(); draw(Number(slider.value));
    }});

    var timer = null;
    function stop() {{
      if (timer) {{ clearInterval(timer); timer = null; play.textContent = "Play"; }}
    }}
    play.addEventListener("click", function () {{
      if (timer) {{ stop(); return; }}
      if (Number(slider.value) >= v.steps.length - 1) slider.value = 0;
      draw(Number(slider.value));
      play.textContent = "Pause";
      timer = setInterval(function () {{
        var next = Number(slider.value) + 1;
        if (next >= v.steps.length) {{ stop(); return; }}
        slider.value = next; draw(next);
      }}, 700);
    }});

    box.appendChild(h("h3", null, "Arrivals per year"));
    box.appendChild(buildStrip(panel));
    var legend = h("div", "legend");
    var grad = h("span");
    grad.innerHTML = '<span class="swatch" style="background:'
      + 'linear-gradient(90deg,#2b3a67,#3f8f9d,#e0a33e)"></span> earliest '
      + '\\u2192 latest';
    legend.appendChild(grad);
    var flood = h("span");
    flood.innerHTML = '<span class="swatch" style="background:#9b3d2e">'
      + '</span> inside the Flood year';
    legend.appendChild(flood);
    legend.appendChild(h("span", null,
      "hatched: bracket wider than a quarter of the window"));
    box.appendChild(legend);

    draw(v.steps.length - 1);
    return box;
  }}

  var host = document.getElementById("panels");
  var regionHost = document.getElementById("regions");
  var noteHost = document.getElementById("chronology-note");
  var current = D.chronologies[0].key;

  function fmt(n) {{
    return Number(n).toLocaleString(undefined, {{maximumFractionDigits: 1}});
  }}
  function median(values) {{
    var xs = values.filter(function (x) {{ return x !== null; }})
      .slice().sort(function (a, b) {{ return a - b; }});
    return xs.length ? xs[Math.floor(xs.length / 2)] : 0;
  }}
  function spreadOf(panel) {{
    var ages = panel.regions.map(function (r) {{ return r.earliest; }})
      .filter(function (a) {{ return a !== null; }});
    return Math.round((Math.max.apply(null, ages)
      - Math.min.apply(null, ages)) * 10) / 10;
  }}
  function fill(name, text) {{
    var nodes = document.querySelectorAll('[data-fill="' + name + '"]');
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = text;
  }}

  function panelsFor(key) {{
    return D.panels.filter(function (p) {{ return p.chronology === key; }});
  }}

  // One switch drives both maps and both region tables: they are the same
  // chronology seen at two contacts, so letting them disagree would put two
  // incompatible timelines side by side.
  function renderChronology(key) {{
    current = key;
    var chosen = D.chronologies.filter(function (c) {{
      return c.key === key; }})[0];

    host.innerHTML = "";
    regionHost.innerHTML = "";
    panelsFor(key).forEach(function (panel) {{
      var v = view(panel);
      host.appendChild(buildPanel(v));
      regionHost.appendChild(h("h3", null, panel.label));
      regionHost.appendChild(regionTable(panel));
    }});

    // The prose carries numbers that move with the chronology. They are
    // filled from the panels rather than written into the HTML, because a
    // toggle that left "313.1 years apart" standing over a Septuagint map
    // would be worse than no toggle.
    var kpg = panelsFor(key)[0], nq = panelsFor(key)[1];
    var window_ = Math.max(kpg.oldest - kpg.youngest, 1);
    var cellMed = median(kpg.cellBrackets);
    fill("cellBracket", fmt(cellMed) + " young-earth years");
    fill("bracketShare", Math.round(100 * cellMed / window_) + "% of the "
      + fmt(Math.round(window_)) + " years they span");
    fill("pairBracket", fmt(kpg.pairBracketMedian));
    fill("spreadKpg", fmt(spreadOf(kpg)) + " years");
    fill("spreadNq", fmt(spreadOf(nq)) + " years");
    fill("spreadNqDays", Math.round(spreadOf(nq) * 365.25) + " days");

    noteHost.innerHTML = "";
    var floodBP = Math.round(panelsFor(key)[0].flood_end_age);
    noteHost.appendChild(h("span", null,
      chosen.label + ": the Flood ends " + floodBP.toLocaleString()
      + " years before present, and every date on this page is measured "
      + "against that."));
    if (chosen.provisional) {{
      noteHost.appendChild(h("strong", "provisional",
        " Provisional \\u2014 these figures are not settled, and the "
        + "Masoretic set is the one to quote."));
    }}
    buttons.forEach(function (b) {{
      var on = b.dataset.key === key;
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.className = on ? "on" : "";
    }});
  }}

  function regionTable(panel) {{
    return table(panel.regions, [
      ["Region", function (r) {{ return D.regions[r.region] || r.region; }}],
      ["Cells", function (r) {{ return r.cells; }}],
      ["Earliest cell (BP)", function (r) {{
        return r.earliest === null ? "\\u2014" : r.earliest.toFixed(1); }}],
      ["Median cell (BP)", function (r) {{
        return r.median === null ? "\\u2014" : r.median.toFixed(1); }}],
      ["Latest cell (BP)", function (r) {{
        return r.latest === null ? "\\u2014" : r.latest.toFixed(1); }}]
    ]);
  }}

  var toggleHost = document.getElementById("chronology-toggle");
  var buttons = D.chronologies.map(function (c) {{
    var b = h("button", null, c.label + (c.provisional ? " \\u2020" : ""));
    b.dataset.key = c.key;
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", function () {{ renderChronology(c.key); }});
    toggleHost.appendChild(b);
    return b;
  }});

  renderChronology(current);
}})();
</script>
</html>
"""


# -------------------------------------------------------------------- build

def build() -> str:
    """The page, as a string. Pure: same inputs, same bytes."""
    from card import __version__
    from card.grid import load_occurrences

    for path in (OCCURRENCES, LAND, PRESETS):
        if not path.exists():
            raise BuildError(f"missing input: {path}")

    dataset = load_occurrences(OCCURRENCES)
    land = json.loads(LAND.read_text(encoding="utf-8"))
    presets = json.loads(PRESETS.read_text(encoding="utf-8"))

    panels: List[Dict[str, Any]] = []
    order: Optional[List[Tuple[float, float]]] = None
    for chronology_key in CHRONOLOGIES:
        for key in BOUNDARIES:
            built = panel(key, presets, dataset, chronology_key, order)
            order = built.pop("order")
            panels.append(built)
    return render(panels, dataset, land, __version__)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true",
                        help="rebuild and fail if the committed page differs")
    parser.add_argument("-o", "--output", type=Path, default=OUT,
                        help=f"where to write (default: {OUT})")
    args = parser.parse_args(argv)

    try:
        text = build()
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.check:
        if not args.output.exists():
            print(f"STALE  {args.output} is missing; run build.py",
                  file=sys.stderr)
            return 1
        if args.output.read_text(encoding="utf-8") != text:
            print(f"STALE  {args.output} differs from what build.py produces; "
                  f"run build.py", file=sys.stderr)
            return 1
        print(f"{args.output.name} is current ({len(text):,} bytes)")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")
    print(f"wrote {args.output} ({len(text):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
