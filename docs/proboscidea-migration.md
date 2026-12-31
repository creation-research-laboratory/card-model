# Proboscidean arrivals in young-earth time

A worked analysis, and the one place in this repository where the model is
pointed at data it was not calibrated against.

The question: if the CARD calibration is taken at face value, when does
*Proboscidea* — elephants and their extinct relatives — first appear in each
part of the world? The method is Kurt Wise's NLSSS convention of treating a
2° cell as "local", applied to every proboscidean occurrence the Paleobiology
Database holds — all five continents the clade reached.

**The answer depends on where you put the post-Flood contact**, and that turns
out to be the result worth reporting. The full artifact is
`analysis/proboscidea_migration/out/index.html` in the repository; this page
is the method and the numbers.

!!! warning "What this is not"

    The calibration is fitted to radiometric date pairs, and the occurrences
    are then mapped through it. **Nothing here is evidence for the decay
    model**, and no migration rate is measured. Everything below is
    conditional on the model being right.

## The data

`analysis/` is not installed with the package, so the dataset is a path in the
repository rather than an import:

```python
from pathlib import Path

import card
from card import load_occurrences

REPO = Path(card.__file__).resolve().parents[2]
dataset = load_occurrences(REPO / "analysis" / "data" / "proboscidea-occs.json")

print(f"{len(dataset.occurrences)} occurrences, {len(dataset.taxa)} species")
print(f"regions {dataset.labels}, cells of {dataset.cell_degrees:g} degrees")
```

```text
2538 occurrences, 203 species
regions ('AFR', 'ASI', 'EUR', 'NOA', 'SOA'), cells of 2 degrees
```

Those 2,538 are what survives `analysis/tools/fetch_pbdb_occurrences.py` from
the 4,370 PBDB holds for the five continents: 1,570 are dropped because the
accepted name is not at species rank, 261 because the coordinates are derived
from a political unit, and one because its coordinates fall outside the
continent PBDB files it under. Only five Proboscidea occurrences in the whole
database are excluded for geography, and those carry no continent code at
all.

The 2° resolution the method calls for is not a filter — every PBDB record is
at degree precision or better. **The filter that matters is the coordinate
basis**, and it nearly decides whether Africa is on the map at all: 533 of
Africa's 679 species-rank rows state no basis, so dropping unknown-basis rows
along with political-unit ones would cut Africa from 671 occurrences to 138.
The dataset keeps them and records the choice. Africa is alone in this —
Europe states a basis for all but 53 of its 716 species-rank rows, South
America for all but 16 — so the choice is really a choice about whether the
oldest part of the record is admissible.

## Gridding

A *(taxon, cell)* pair's first appearance is a bracketed interval in secular
age — exactly what [`card.ranges`](api/ranges.md) already maps. So
[`card.grid`](api/grid.md) only grids and aggregates; everything downstream is
reused, and there is no second root-finding path to keep in step.

```python
from card import intervals_for_cells

pairs = intervals_for_cells(dataset)
print(f"{len(pairs)} (taxon, cell) pairs in {len(dataset.cells())} cells")

busiest = max(pairs, key=lambda pair: pair.occurrences)
print(f"{busiest.id}  ({busiest.group})")
print(f"  first appearance bracketed {busiest.fad_early:,.0f} to "
      f"{busiest.fad_late:,.0f} years, from {busiest.occurrences} occurrences")
```

```text
1082 (taxon, cell) pairs in 513 cells
txn:133588@4_36  (Palaeoloxodon recki)
  first appearance bracketed 5,333,000 to 2,580,000 years, from 146 occurrences
```

Three things that example shows.

A pair's id is `<taxon id>@<cell key>`, and the cell key is its south-west
corner: `4_36` is the cell from 4°N to 6°N and 36°E to 38°E — the Ethiopian
rift, which is where *Palaeoloxodon recki* ought to be. A cell owns its
southern and western edges and not its northern or eastern ones, latitude 90
is clamped into the northernmost row, and longitude 180 folds onto −180 —
worth stating because real coordinates sit on round numbers.

**The ages are in years, whatever `dataset.unit` says.** `unit` records what
the *file* declared — `Ma` here — and `parse_occurrences` converts at the
loader, so everything downstream of it is in years. Printing a value next to
`dataset.unit` is wrong by a factor of a million.

And the bracket spans the whole Pliocene. This is the richest pair in the
dataset, 146 occurrences in one cell, and its first appearance is still only
placed to within 2.75 Myr of secular age — which is the fact behind every
caveat further down this page.

## Mapping, at two contacts

```python
from card import Chronology, solve_flood_rate, map_arrivals, cell_frames

chronology = Chronology()

def calibrate(post_flood_secular_age):
    return solve_flood_rate(
        pre_flood_secular_age=541e6,
        post_flood_secular_age=post_flood_secular_age,
        ice_age_secular_age=12_000.0,
        chronology=chronology,
    ).model

for label, secular_age in [("K/Pg", 66e6), ("N/Q", 2.58e6)]:
    model = calibrate(secular_age)
    arrivals = map_arrivals(model, chronology, dataset)
    in_flood = {a.cell for a in arrivals
                if a.true_age >= chronology.flood_end_age}
    frames = cell_frames(arrivals)
    print(f"{label}: {len(frames)} distinct arrival instants, "
          f"largest fills {max(len(f.entered) for f in frames)} cells, "
          f"{len(in_flood)} cells first occupied inside the Flood")
```

```text
K/Pg: 81 distinct arrival instants, largest fills 94 cells, 0 cells first occupied inside the Flood
N/Q: 81 distinct arrival instants, largest fills 94 cells, 222 cells first occupied inside the Flood
```

**81 steps, not 1,082.** The mapping is monotone, so the number of distinct
instants is a property of the record and not of the calibration — it is the
same under both. The occurrences behind those 513 cells share stratigraphic
bins, and 984 of the 1,082 pairs are tied with at least four others. Every
continent added made this worse rather than better: Europe bought 21 more
instants for 330 more pairs, South America 4 for 77. An animation that
interpolates between these instants would assert a resolution the data does
not have; the artifact steps through them instead.

## The result

```python
from card import first_arrival_by_label

for label, secular_age in [("K/Pg", 66e6), ("N/Q", 2.58e6)]:
    arrivals = map_arrivals(calibrate(secular_age), chronology, dataset)
    regions = first_arrival_by_label(arrivals)
    edges = [r.earliest for r in regions]
    print(f"{label}:")
    for region in regions:
        print(f"  {region.label}  {region.cells:3d} cells   "
              f"earliest {region.earliest:7.1f} BP   "
              f"median {region.middle:7.1f} BP")
    print(f"  leading edges span {max(edges) - min(edges):.1f} years")
```

```text
K/Pg:
  AFR   66 cells   earliest  4370.7 BP   median  3825.5 BP
  ASI  124 cells   earliest  4238.9 BP   median  3761.4 BP
  EUR  110 cells   earliest  4145.2 BP   median  3919.2 BP
  NOA  144 cells   earliest  4089.1 BP   median  3580.1 BP
  SOA   70 cells   earliest  4057.6 BP   median  3580.1 BP
  leading edges span 313.1 years
N/Q:
  AFR   66 cells   earliest  4399.8 BP   median  4399.6 BP
  ASI  124 cells   earliest  4399.8 BP   median  4399.5 BP
  EUR  110 cells   earliest  4399.7 BP   median  4399.6 BP
  NOA  144 cells   earliest  4399.7 BP   median  4172.2 BP
  SOA   70 cells   earliest  4399.7 BP   median  4172.2 BP
  leading edges span 0.1 years
```

Under **K/Pg** the *leading edge* is monotone across all five regions, in the
biogeographically expected order: Asia 131.8 years after Africa, Europe 93.7
after Asia, North America 56.1 after Europe, South America 31.5 after that —
313.1 years end to end. Each continent added fell where it should have, which
is the closest thing here to an out-of-sample check: Europe between Asia and
North America, and South America last, which is where the Great American
Biotic Interchange puts it.

Eleven of the twelve earliest-occupied cells are African; the twelfth is Oman,
and it is the whole of Asia's leading edge — so the Africa→Asia step is, in
its earliest instance, a crossing into Arabia.

The *median* column is not monotone, and that is why the leading edge is the
figure to report. Europe's median cell (3,919.2 BP) is the oldest of the four,
older than Asia's, because Europe's 110 occupied cells are dense and uniformly
well dated rather than strung out across the whole window. South America's
median ties North America's exactly, both falling in one stratigraphic bin. A
median is a statement about sampling density as much as about timing.

Under **N/Q** the same five numbers are 0.1 years apart, about 37 days,
because 222 of the 513 cells are first occupied *inside the Flood year*, and
every region's leading edge is among them. Africa still comes first by the
arithmetic. But a 37-day lead inside a year of global deposition is not a
migration signal, and the median African and Asian cells are inside the Flood
as well.

So **whether this dataset shows a clade spreading out of Africa or a clade
being buried is not a fact about the fossils.** It is a consequence of where
the post-Flood contact is placed — which is a parameter of the model, not an
observation. That is the most useful thing the exercise produces.

## Two chronologies

Everything above is the Masoretic chronology — Creation 6,056 years ago, the
Flood ending 4,399 BP — which is `card.chronology.DEFAULT_CHRONOLOGY`. The
artifact also offers the Septuagint, where the genealogies run about a
thousand years longer, and one toggle moves both maps so the two contacts are
never shown on different timelines.

```python
from card import Chronology

def cline(chronology, post_flood_secular_age=66e6):
    model = solve_flood_rate(
        pre_flood_secular_age=541e6,
        post_flood_secular_age=post_flood_secular_age,
        ice_age_secular_age=12_000.0,
        chronology=chronology,
    ).model
    regions = first_arrival_by_label(
        map_arrivals(model, chronology, dataset))
    return [(r.label, round(r.earliest, 1)) for r in regions]

masoretic = Chronology()
septuagint = Chronology(age_of_earth=7500, flood_start_date=2176,
                        flood_end_date=2177, ice_age_end_date=3300)

for name, chronology in [("Masoretic ", masoretic),
                         ("Septuagint", septuagint)]:
    edges = cline(chronology)
    span = max(a for _, a in edges) - min(a for _, a in edges)
    print(f"{name}  flood ends {chronology.flood_end_age:6.0f} BP   "
          f"{' '.join(f'{r} {a:.0f}' for r, a in edges)}   span {span:.1f}")
```

```text
Masoretic   flood ends   4399 BP   AFR 4371 ASI 4239 EUR 4145 NOA 4089 SOA 4058   span 313.1
Septuagint  flood ends   5323 BP   AFR 5306 ASI 5228 EUR 5172 NOA 5138 SOA 5119   span 186.7
```

**The order is identical and the spacing is not.** Under the Septuagint the
five leading edges close from 313 years to 187 — the same sequence pressed
into a shorter post-Flood interval, because the Ice Age anchor moves with the
chronology and the calibration follows it. That is the same pattern the
filter pools and the range policies show: the direction is the result, the
magnitude is not.

The Septuagint figures in `web/presets/presets.json` are marked
**provisional** — the Flood date is the author's and the age of the earth is
a placeholder — and the page repeats that wherever the chronology is
selected, rather than presenting the two as equals.

## Reading the numbers honestly

A few figures bound what any of this can mean:

- **The bracket on a single arrival is a seventh of the axis, at best.** The
  median *(taxon, cell)* bracket is 251 young-earth years on a 2,021-year
  window, the 90th percentile is 1,174, and the widest is 3,724. Measured per
  *cell* — which is what the map draws — the median is 377. All of those are
  comparable to the differences between regions above, and the tail dwarfs
  them. Read the ordering, not the spacing.
- **Most of the map is one fossil deep.** 342 of the 513 cells have their
  first arrival resting on a single occurrence, and 95 of the 203 species
  never leave one cell.
- **No route is drawn, but both crossings have taxa behind them.** This is
  what widening the scope changed. Over Africa, Asia and North America alone,
  eight species occurred on two continents and *none on three*, so the
  aggregate ordering had no taxon-level corroboration at all. Now 25 species
  span two or more continents and six span three, and the two long steps the
  ordering implies are each carried by named taxa: *Mammuthus primigenius*
  occurs in Asia, Europe and North America, and three gomphothere species
  (*Cuvieronius hyodon*, *C. tropicus*, *Mastotherium hyodon*) occur in both
  Americas. Against that: 12 of the 25 are merely Asia–Europe pairs across a
  shared land border, and no occupied cell lies in the 28° of longitude
  between the easternmost Asian cell and the westernmost North American one.
- **Sampling is not uniform.** The dense North American band is partly a map
  of where people have collected.
- **Nothing is out of scope now**, so a blank region is a real absence. All
  five PBDB continents holding proboscideans are in; the only records left
  out for geography are five that carry no continent code.
- **Cells are equal-angle, not equal-area** — about 222 km wide at the equator
  and 58 km at 75° — so cell counts are not comparable across latitude.
- **Coordinates are modern**, not rotated to any paleogeographic
  reconstruction. That is weakest exactly where the N/Q arrivals fall.

## From the command line

Everything above is one command, and the CSV it writes carries the model, the
grid rule, the census and those caveats in its header:

```bash
card grid analysis/data/proboscidea-occs.json --config myrun.yaml --table regions
card grid analysis/data/proboscidea-occs.json --config myrun.yaml --table arrivals -o arrivals.csv
python analysis/proboscidea_migration/build.py          # rebuild the page
python analysis/proboscidea_migration/build.py --check  # fail if it is stale
```

`card grid` and the page call the same writer, so they cannot diverge. See
[Run configs and CLI](cli.md#gridded-occurrences) for the options, and
[`card.grid`](api/grid.md) for the API.
