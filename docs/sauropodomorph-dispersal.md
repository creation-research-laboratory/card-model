# Sauropodomorph burial order in the Flood year

The third artifact built on `card.grid`, and the first that can ask a question
the other two could not. The [proboscidean page](proboscidea-migration.md)
asks when a clade reaches a place and answers in post-Flood years. The
[ammonoid page](ammonoid-burial.md) maps a marine clade that falls entirely
inside the Flood. This one is terrestrial **and** entirely inside the Flood
under both contacts — so it can ask whether a continent-to-continent pattern
emerges *within the Flood year itself*.

**It reports that no such pattern is resolvable, and that is the result.**
The continents do begin receiving burials in an order. That order spans about
as long as the median occurrence's own dating bracket.

The page is `analysis/sauropodomorph_dispersal/out/`, built by
`analysis/sauropodomorph_dispersal/build.py` and checked in.

## Why sauropodomorphs

Seven terrestrial Mesozoic candidates were measured at genus resolution,
terrestrial-only, 66 Ma and older:

| clade | occurrences | top-continent share |
| --- | --- | --- |
| non-avian dinosaurs | 8,706 | 50% |
| an eight-clade assemblage | 14,565 | 54% |
| non-avian theropods | 3,759 | 54% |
| ornithischians | 2,981 | 58% |
| **sauropodomorphs** | **1,660** | **30%** |

Volume and evenness pull opposite ways, and a dispersal question needs
evenness: the assemblage is the largest *and* the most biased, because
mammaliaforms, turtles and choristoderes are overwhelmingly North American.
Sauropodomorphs are the only candidate no continent dominates.

## The data

```python
from pathlib import Path

import card
from card import load_occurrences

REPO = Path(card.__file__).resolve().parents[2]
dataset = load_occurrences(REPO / "analysis" / "data" / "sauropodomorpha-occs.json")

print(f"{len(dataset.occurrences)} occurrences, {len(dataset.taxa)} genera")
print(f"regions {dataset.labels}")
print(f"rank {dataset.rank}, cells of {dataset.cell_degrees:g} degrees")
```

```text
1616 occurrences, 503 genera
regions ('AFR', 'ASI', 'ATA', 'AUS', 'EUR', 'IOC', 'NOA', 'SOA')
rank genus, cells of 2 degrees
```

Those 1,616 are what survives from the 3,547 terrestrial occurrences PBDB
holds: 1,887 dropped because the accepted name is not at genus rank or finer,
24 for political-unit coordinates, and 20 because the reconstruction cannot
place them. That last figure is the one to notice — the unplaceable Tethyan
terranes cost the ammonoid artifact 9% of its record and most of southern
Europe; here they cost 1.2%.

`rank` is a **floor**: `genus` means identified at least to genus, so
species-rank names are included. Read as an exact match it would have cut the
dataset to the few hundred occurrences whose accepted name stops at genus.

## Both contacts place it inside the Flood

This is the constraint the clade was chosen to satisfy.

```python
import json
from card.calibrate import solve_flood_rate
from card.chronology import Chronology
from card.grid import cell_frames, first_arrival_by_label, map_arrivals
from card.ranges import days_after_onset

presets = json.loads((REPO / "web" / "presets" / "presets.json").read_text())

def panel(chronology_key, boundary):
    spec = presets["chronologies"][chronology_key]
    chronology = Chronology(
        age_of_earth=float(spec["age_of_earth"]),
        flood_start_date=float(spec["flood_start_date"]),
        flood_end_date=float(spec["flood_end_date"]),
        ice_age_end_date=float(spec["ice_age_end_date"]))
    anchors = presets["calibration"]
    model = solve_flood_rate(
        pre_flood_secular_age=float(anchors["flood_start"]["secular_age"]),
        post_flood_secular_age=float(
            presets["post_flood_boundaries"][boundary]["secular_age"]),
        ice_age_secular_age=float(anchors["ice_age_end"]["secular_age"]),
        chronology=chronology).model
    return chronology, map_arrivals(model, chronology, dataset)

for boundary in ("kpg", "nq"):
    chronology, arrivals = panel("masoretic", boundary)
    days = [days_after_onset(a.true_age, chronology) for a in arrivals]
    outside = [a for a in arrivals if a.true_age < chronology.flood_end_age]
    print(f"{boundary}: {len(arrivals)} pairs, day {min(days):.2f} to "
          f"{max(days):.2f}; {len(outside)} outside the Flood")
```

```text
kpg: 877 pairs, day 37.88 to 191.62; 0 outside the Flood
nq: 877 pairs, day 21.51 to 55.51; 0 outside the Flood
```

## The order the continents enter

```python
chronology, arrivals = panel("masoretic", "kpg")
regions = first_arrival_by_label(arrivals)
for r in sorted(regions, key=lambda r: r.earliest, reverse=True):
    edge = days_after_onset(r.earliest, chronology)
    mark = "" if r.cells >= 20 else "   (too few cells to count)"
    print(f"  {r.label}  {r.cells:>3} cells   first buried day {edge:6.2f}{mark}")
```

```text
  AFR   50 cells   first buried day  37.88
  EUR   36 cells   first buried day  37.88
  SOA   71 cells   first buried day  37.88
  NOA   66 cells   first buried day  40.08
  ASI  107 cells   first buried day  43.86
  AUS    6 cells   first buried day  43.86   (too few cells to count)
  ATA    1 cells   first buried day  50.68   (too few cells to count)
  IOC    4 cells   first buried day  59.17   (too few cells to count)
```

Africa, Europe and South America are tied **exactly**, because their earliest
pairs share one PaleobioDB stratigraphic bin. That is what a record looks like
when every continent's section starts at the same stratigraphic level.

Regions with fewer than 20 cells are excluded from the spread. Letting
Antarctica (one cell) and the Indian Ocean region (four) in would take the
headline figure from 6 days to 21 for free.

## The result

```python
import statistics

edges = [days_after_onset(r.earliest, chronology)
         for r in regions if r.cells >= 20]
widths = [a.bracket_width * 365.25 for a in arrivals
          if a.bracket_width is not None]
spread, bracket = max(edges) - min(edges), statistics.median(widths)
print(f"leading edges span      {spread:.2f} days")
print(f"median dating bracket   {bracket:.2f} days")
print(f"ratio                   {spread / bracket:.2f}")
```

```text
leading edges span      5.97 days
median dating bracket   5.49 days
ratio                   1.09
```

**A pattern you cannot distinguish from its own error bars is not a pattern.**
Both halves are measured on the same population — a region's leading edge is
the earliest of its (taxon, cell) pairs, so the uncertainty it is read against
is the pairs' bracket, not the brackets of the 340 cells the map draws. An
early version of the page mixed the two and quoted 5.91 days where the pinned
figure is 5.49.

One detail cuts the other way and is worth keeping: **Asia enters last while
having the most cells**. Later arrival with more sampling is the opposite of
what a sampling artifact produces. It is one region out of five, with an error
bar as wide as the effect.

## Tracks and nests: evidence about water level

Not every occurrence says the same thing. A **trackway** records an animal
walking on a surface and a **nest** records eggs laid on one, so both require
that surface to have been exposed above water, however briefly. A **bone**
requires nothing of the sort: a carcass can be deposited under water, and can
have travelled. So the map draws track and nest cells on their own colour
ramp.

The dataset records which is which, from PaleobioDB's own flags, and the split
is parataxonomic — an ichnogenus names footprints and an oogenus names
eggshell, so no taxon carries two kinds:

```python
from pathlib import Path
import card, json
REPO = Path(card.__file__).resolve().parents[2]
doc = json.loads((REPO / "analysis" / "data" / "sauropodomorpha-occs.json").read_text())

print("occurrences by kind:", doc["review"]["by_kind"])

tracks = sorted({r["taxon"] for r in doc["occurrences"] if r["kind"] == "track"})
nests = sorted({r["taxon"] for r in doc["occurrences"] if r["kind"] == "nest"})
print(f"{len(tracks)} ichnogenera, e.g. {', '.join(tracks[:3])}")
print(f"{len(nests)} oogenera, e.g. {', '.join(nests[:3])}")
print("every oogenus ends in -oolithus:",
      all(t.split()[0].endswith("oolithus") for t in nests))
```

```text
occurrences by kind: {'body': 1204, 'nest': 198, 'track': 214}
48 ichnogenera, e.g. Barrancapus, Barrancapus cresapi, Breviparopus
26 oogenera, e.g. Duovallumoolithus shangdanensis, Faveoloolithus, Faveoloolithus ningxiaensis
every oogenus ends in -oolithus: True
```

412 such occurrences touch 129 of the 340 cells.

**A mark is an event, not a state.** A trackway dates one moment — the animal
crossed that surface then — and says nothing about the next instant. So a
cell is marked at the step where its evidence sits and nowhere else, and can
be green at one step and ordinary again at the following one. The 146 marks
fall on 56 of the 85 steps.

One wrinkle the page states rather than hides: a step is an instant at which
some cell is *first* occupied, so later evidence in an already-occupied cell
has no step of its own. 208 of the 218 exposure arrivals land exactly on a
step; the rest are drawn at the nearest, moved by at most 1.71 days against a
5.49-day median dating bracket.

## Two chronologies

```python
for chronology_key in ("masoretic", "septuagint"):
    chronology, arrivals = panel(chronology_key, "kpg")
    regions = first_arrival_by_label(arrivals)
    edges = [days_after_onset(r.earliest, chronology)
             for r in regions if r.cells >= 20]
    widths = [a.bracket_width * 365.25 for a in arrivals
              if a.bracket_width is not None]
    print(f"{chronology_key:11s} spread {max(edges) - min(edges):.2f} d, "
          f"bracket {statistics.median(widths):.2f} d, "
          f"ratio {(max(edges) - min(edges)) / statistics.median(widths):.2f}")
```

```text
masoretic   spread 5.97 d, bracket 5.49 d, ratio 1.09
septuagint  spread 6.36 d, bracket 5.84 d, ratio 1.09
```

The chronology moves both halves together, so the ratio does not move at all.
That is worth knowing: the null is not an artifact of one chronology.

## What the window actually contains

For most of it the continents are not separate. Africa and South America sit a
fixed 3,435 km apart from 230 Ma to 150 Ma — a distance across Pangaea, not
across ocean — reaching 6,236 km only by 70 Ma. So for the Triassic and most
of the Jurassic, "continent to continent" names regions of a single landmass,
and the page draws them that way: at day 42.6 the map is Pangaea with 18 cells
scattered over it.

That is not a defect in the test. A dispersal reading predicts the pattern
should track when land connections existed; a burial-order reading predicts it
should not. The page shows both the dates and the geography and lets a reader
judge.

## Reading the numbers honestly

Beyond the caveats the other two artifacts carry:

- **340 cells over eight regions is a sparse map.** Empty ground usually means
  no sampled terrestrial section, not no animals.
- **This is burial, not range.** A cell marks where a carcass came to rest,
  possibly after transport — not where the animal lived.
- **The calibration is imposed, not tested.** Nothing here is evidence for the
  decay model.

## From the command line

```bash
card grid analysis/data/sauropodomorpha-occs.json --config myrun.yaml \
    --table regions --policy midpoint
```

```bash
python analysis/sauropodomorph_dispersal/build.py --check
```
