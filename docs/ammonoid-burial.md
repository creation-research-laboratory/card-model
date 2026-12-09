# Ammonoid burial in the Flood year

A second static artifact built on `card.grid`, and a different kind of object
from [the proboscidean one](proboscidea-migration.md). That page asks when a
clade reaches a place and answers in post-Flood years. This one cannot ask
that, because **every ammonoid occurrence falls inside the Flood year** under
every contact and every chronology. It is a burial map, and its axis is days.

Two things follow. The time axis never leaves the Flood, so nothing here is
ever converted into years. And the clade spans about 354 Myr of secular time,
over which the continents are unrecognisable, so every occurrence is drawn at
its own reconstructed position and the coastline moves with the animation.

The page itself is `analysis/ammonoid_burial/out/index.html`, built by
`analysis/ammonoid_burial/build.py` and checked in; `build.py --check` proves
the committed page is exactly what the script produces from the committed
data.

## The data

`analysis/` is not installed with the package, so the dataset is a path in the
repository rather than an import. It is gzipped, which `load_occurrences`
reads by suffix: a worldwide clade is tens of thousands of rows.

```python
from pathlib import Path

import card
from card import load_occurrences

REPO = Path(card.__file__).resolve().parents[2]
dataset = load_occurrences(REPO / "analysis" / "data" / "ammonoidea-occs.json.gz")

print(f"{len(dataset.occurrences)} occurrences, {len(dataset.taxa)} species")
print(f"regions {len(dataset.labels)}, cells of {dataset.cell_degrees:g} degrees")
print(f"reconstructed by {dataset.paleomodel['model']!r} "
      f"from {dataset.paleomodel['service']['name']}")
```

```text
58590 occurrences, 10890 species
regions 9, cells of 2 degrees
reconstructed by 'paleomap' from GPlates Web Service
```

Those 58,590 are what survives `analysis/tools/fetch_pbdb_occurrences.py` from
the 94,705 PaleobioDB holds for the clade worldwide: 29,828 are dropped
because the accepted name is not at species rank, 945 because the coordinates
come from a political unit, and 5,342 because the reconstruction cannot place
them. That last group is not a random 5,342 — see
[the honest reading](#reading-the-numbers-honestly).

## Coordinates are reconstructed, and that changes what a cell is

`lat`/`lng` on a reconstructed dataset are the **paleo** position, and the
present-day one travels beside it. `card.grid` cells on `lat`/`lng` and never
reads `modern_lat`, so a paleo dataset cannot be gridded on modern
coordinates by accident:

```python
first = dataset.occurrences[0]
print(f"{first.taxon}: buried at ({first.lat:.2f}, {first.lng:.2f})")
print(f"  its outcrop is at ({first.modern_lat:.2f}, {first.modern_lng:.2f}) today")

from card.grid import cell_for
print(f"  paleo cell {cell_for(first.lat, first.lng, 2)}")
print(f"  modern cell {cell_for(first.modern_lat, first.modern_lng, 2)}")
```

```text
Cyclolobus ruzhencevi: buried at (-1.53, 38.86)
  its outcrop is at (39.95, 44.90) today
  paleo cell Cell(lat=-2.0, lng=38.0, degrees=2.0)
  modern cell Cell(lat=38.0, lng=44.0, degrees=2.0)
```

Forty degrees of latitude between the two, for one Permian ammonoid. So a cell
is a patch of sea floor on the globe as it then was, not a place on a modern
map, and the page never calls it one.

A dataset with reconstructed coordinates **must** declare the model that
produced them — `card.grid` refuses one that does not. Published rotation
models disagree by more than a grid cell, and so do two services publishing
the same model: across 58,551 comparable occurrences, PaleobioDB's own
`scotese` answer and the GPlates Web Service's `paleomap` differ by a third of
a degree at the median and by 49 degrees of arc at the worst, about 5,500 km.
That is why the coordinates and the coastlines both come from one service.

## Gridding

A (species, cell) pair's first appearance is a `card.ranges.Interval`, so
`card.grid` only grids and aggregates; everything downstream is the range
machinery:

```python
from card.grid import intervals_for_cells

pairs = intervals_for_cells(dataset)
print(f"{len(dataset.occurrences)} occurrences -> {len(pairs)} (species, cell) pairs")
```

```text
58590 occurrences -> 24535 (species, cell) pairs
```

## Mapping, at two contacts

```python
import json
from card.calibrate import solve_flood_rate
from card.chronology import Chronology
from card.grid import map_arrivals
from card.ranges import days_after_onset

presets = json.loads((REPO / "web" / "presets" / "presets.json").read_text())

def model_for(chronology_key, boundary):
    spec = presets["chronologies"][chronology_key]
    chronology = Chronology(
        age_of_earth=float(spec["age_of_earth"]),
        flood_start_date=float(spec["flood_start_date"]),
        flood_end_date=float(spec["flood_end_date"]),
        ice_age_end_date=float(spec["ice_age_end_date"]))
    anchors = presets["calibration"]
    result = solve_flood_rate(
        pre_flood_secular_age=float(anchors["flood_start"]["secular_age"]),
        post_flood_secular_age=float(
            presets["post_flood_boundaries"][boundary]["secular_age"]),
        ice_age_secular_age=float(anchors["ice_age_end"]["secular_age"]),
        chronology=chronology)
    return chronology, result.model

for boundary in ("kpg", "nq"):
    chronology, model = model_for("masoretic", boundary)
    arrivals = map_arrivals(model, chronology, dataset)
    days = [days_after_onset(a.true_age, chronology) for a in arrivals]
    outside = [a for a in arrivals
               if a.true_age is None or a.true_age < chronology.flood_end_age]
    print(f"{boundary}: day {min(days):.2f} to day {max(days):.2f} "
          f"of {chronology.flood_duration * 365.25:.2f}; "
          f"{len(outside)} outside the Flood")
```

```text
kpg: day 12.11 to day 236.64 of 365.25; 0 outside the Flood
nq: day 7.28 to day 56.39 of 365.25; 0 outside the Flood
```

**That is the artifact's result.** The same fossils, in the same order, laid
down over seven and a half months of the Flood year at one contact and over
seven weeks at the other. Where the post-Flood contact is put decides how much
of the year the record occupies, by a factor of four and a half.

Note what the figures are not. The K/Pg contact is at 66 Ma and the clade's
youngest occurrence is dated 61.66 Ma, so it is tempting to say the record
runs to the Flood's last day. It does not: each pair is mapped at the
**midpoint** of its own stratigraphic bracket, and no pair's midpoint reaches
66 Ma. Day 236.64, not day 365.25.

## Two chronologies

```python
for chronology_key in ("masoretic", "septuagint"):
    chronology, model = model_for(chronology_key, "kpg")
    arrivals = map_arrivals(model, chronology, dataset)
    days = [days_after_onset(a.true_age, chronology) for a in arrivals]
    print(f"{chronology_key:11s} flood ends {chronology.flood_end_age:6.0f} BP; "
          f"day {min(days):6.2f} to {max(days):6.2f}")
```

```text
masoretic   flood ends   4399 BP; day  12.11 to 236.64
septuagint  flood ends   5323 BP; day  12.89 to 250.80
```

Under 6% on every cell, against the contact's factor of four and a half. This
is the reverse of the proboscidean artifact, where the chronology compressed
the migration cline by 40% and the contact flattened it entirely. The page
offers the toggle and says plainly that it is the knob that does not matter
here; `presets.json` marks the Septuagint provisional, and the page repeats
that wherever it is selected.

## Reading the numbers honestly

The page carries nine caveats. Three are specific to this artifact and worth
repeating here.

**Part of the record cannot be placed, and it is not a random part.** The
5,342 occurrences with no reconstructed position are concentrated: Hungary
alone accounts for 3,159, then Indonesia, Romania, Serbia, Japan and Turkey —
the Alpine–Carpathian–Tethyan belt and the western Pacific arcs. These are
accreted terranes that PALEOMAP does not assign to a plate, so the model
cannot say where they were. That removes part of the richest Jurassic and
Cretaceous ammonoid record there is, and southern Europe is thinner on these
maps than the fossil record warrants.

**A position is a model's output at one age.** Each occurrence is placed where
the reconstruction has it at the midpoint of its bracket, which is largest
for exactly the worst-dated records. The coastline is the nearest of thirteen
reconstructions, so it can be up to ~15 Myr from the step's own age; the page
shows both ages side by side rather than implying the gap away.

**Absence is preservation before it is biology.** Empty sea on these maps
usually means no preserved, sampled, ammonoid-bearing marine section. 1,412 of
the 1,929 occupied cells take their earliest burial from a single occurrence,
so one revised date moves them.

## From the command line

The same gridded table the page draws, as CSV:

```bash
card grid analysis/data/ammonoidea-occs.json.gz --config myrun.yaml \
    --table regions --policy midpoint
```

And to rebuild the artifact, or check that the committed one is current:

```bash
python analysis/ammonoid_burial/build.py
python analysis/ammonoid_burial/build.py --check
```
