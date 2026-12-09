# Proboscidean arrivals in young-earth time

A worked analysis, and the one place in this repository where the model is
pointed at data it was not calibrated against.

The question: if the CARD calibration is taken at face value, when does
*Proboscidea* — elephants and their extinct relatives — first appear in each
part of the world? The method is Kurt Wise's NLSSS convention of treating a
2° cell as "local", applied to every proboscidean occurrence the Paleobiology
Database holds for Africa, Asia and North America.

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
1657 occurrences, 178 species
regions ('AFR', 'ASI', 'NOA'), cells of 2 degrees
```

Those 1,657 are what survives `analysis/tools/fetch_pbdb_occurrences.py` from
the 3,108 PBDB holds for the three continents: 1,199 are dropped because the
accepted name is not at species rank, 251 because the coordinates are derived
from a political unit, and one because its coordinates fall outside the
continent PBDB files it under.

The 2° resolution the method calls for is not a filter — every PBDB record is
at degree precision or better. **The filter that matters is the coordinate
basis**, and it nearly decides whether Africa is on the map at all: 533 of
Africa's 679 species-rank rows state no basis, so dropping unknown-basis rows
along with political-unit ones would cut Africa from 671 occurrences to 138.
The dataset keeps them and records the choice.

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
675 (taxon, cell) pairs in 334 cells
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
K/Pg: 61 distinct arrival instants, largest fills 60 cells, 0 cells first occupied inside the Flood
N/Q: 61 distinct arrival instants, largest fills 60 cells, 142 cells first occupied inside the Flood
```

**61 steps, not 675.** The mapping is monotone, so the number of distinct
instants is a property of the record and not of the calibration — it is the
same under both. The occurrences behind those 334 cells share stratigraphic
bins, and 612 of the 675 pairs are tied with at least four others. An
animation that interpolates between these instants would assert a resolution
the data does not have; the artifact steps through them instead.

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
  NOA  144 cells   earliest  4089.1 BP   median  3580.1 BP
  leading edges span 281.6 years
N/Q:
  AFR   66 cells   earliest  4399.8 BP   median  4399.6 BP
  ASI  124 cells   earliest  4399.8 BP   median  4399.5 BP
  NOA  144 cells   earliest  4399.7 BP   median  4172.2 BP
  leading edges span 0.1 years
```

Under **K/Pg** the table is monotone in both columns, in the
biogeographically expected order, with the leading edge reaching Asia 131.8
years after Africa and North America 149.8 years after Asia. Eleven of the
twelve earliest-occupied cells are African; the twelfth is Oman, and it is the
whole of Asia's leading edge — so the Africa→Asia step is, in its earliest
instance, a crossing into Arabia.

Under **N/Q** the same three numbers are 0.1 years apart, about 37 days,
because 142 of the 334 cells are first occupied *inside the Flood year*,
Africa's and Asia's leading edges among them. Africa still comes first by the
arithmetic. But a 37-day lead inside a year of global deposition is not a
migration signal, and the median African and Asian cells are inside the Flood
as well.

So **whether this dataset shows a clade spreading out of Africa or a clade
being buried is not a fact about the fossils.** It is a consequence of where
the post-Flood contact is placed — which is a parameter of the model, not an
observation. That is the most useful thing the exercise produces.

## Reading the numbers honestly

A few figures bound what any of this can mean:

- **The bracket on a single arrival is about a fifth of the axis.** The median
  *(taxon, cell)* bracket is 377 young-earth years on a 2,021-year window, and
  the 90th percentile is 1,174. That is wider than the differences between
  regions above. Read the ordering, not the spacing.
- **Half the data cannot move.** 138 of the 334 cells rest on a single
  occurrence, and 85 of the 178 species never leave one cell.
- **No route is visible, and none is drawn.** Eight species occur on two of
  the three continents and none on all three; one of the two Asia–North
  America species appears in America first; no occupied cell lies in the 28°
  of longitude between the easternmost Asian cell and the westernmost North
  American one. The aggregate ordering is not corroborated taxon by taxon.
- **Sampling is not uniform.** The dense North American band is partly a map
  of where people have collected.
- **Europe is out of scope, not empty.** PBDB holds 861 European proboscidean
  occurrences; they are not in this dataset.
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
