# Proboscidean migration in young-earth time — implementation plan

A static artifact: every Proboscidea occurrence in PBDB that carries a continent
gridded into 2° cells, each cell's first appearance of each species mapped
through a CARD calibration, and the result drawn as a map that advances through
young-earth time. Built for the K/Pg and N/Q post-Flood contacts.

Status: **all six phases built**, then **Europe and South America added** (§2.9, §2.10) and **both chronologies offered** (§2.11) on `feat/proboscidea-migration` (§6). Open questions
1 and 3–5 resolved by the author 2026-12-08; see §8. Written 2026-12-08 against
`feat/fossil-ranges` at 5869e02, `card` 0.1.0. Every number marked *(measured)*
was computed in this repo today against a live PaleobioDB pull of
`base_id=txn:43230` (4,375 occurrences, CC0, access time 2026-12-08T23:52Z);
nothing is taken from memory. Read `fossil_series_plan.md` first — this plan
reuses `card.ranges` wholesale and inherits its §7 caveats.

**This touches nothing in `web/`.** The CARDulator app, its presets, its
precomputed grid and its tests are all unchanged. The only shared file is
`web/presets/presets.json`, read for the calibration anchors.

---

## 1. Decision

Build **an occurrence-to-grid layer in the package plus a static page
generator**, and reuse `card.ranges` for everything downstream of the grid.

The insight that makes this cheap: a *(species, cell)* pair's first appearance
is a labelled secular-age interval with a bracket on each end — exactly what
`card.ranges.Interval` already is. So the new code is only the part above it:

> point occurrences with coordinates → 2° cells → one `Interval` per
> *(taxon, cell)* → `map_intervals` → arrival time per cell → frames of a map.

`map_intervals`, the boundary-snapping rules, `in_range`, `window_for` and
`rate_bins` are then free, and the arrival-rate curve is `rate_bins`'
`originations` with cells instead of taxa. Nothing in `ranges.py` changes.

**Scope:** Proboscidea at species rank, PBDB continents **`AFR`, `ASI` and
`NOA`**, 2° cells, the Masoretic chronology at its default Ice Age offset, and
**two calibrations side by side — K/Pg and N/Q**. Africa is in because it holds
the clade's oldest occurrences and its entire 59 → 34 Ma stem (§2.1); Europe is
deferred, and §8.2 argues it probably should not be.

Four deliberate exclusions:

- **No live page, no Pyodide, no interpolation.** The user asked for a static
  artifact. The two calibrations are solved exactly at build time by
  `solve_flood_rate`, so `PrecomputedSource`, the interpolation error budget in
  `fossil_series_plan.md` §9 and the 5.8 MB wheel are all out of scope.
- **`card` still learns nothing about PaleobioDB.** The occurrence fetch tool
  is a sibling of `web/tools/fetch_pbdb.py`, not an extension of it: that tool
  writes taxon-level `card.ranges/1` documents from `taxa/list.json`, and this
  one writes a new `card.occurrences/1` document from `occs/list.json`. Two
  endpoints, two record shapes, two snapshots. Sharing the module would mean
  one function with two disjoint halves.
- **No new plotting dependency.** No cartopy, no geopandas, no tile server
  (§5.3).
- **No fitting, no null model.** Same boundary as `fossil_series_plan.md` §1:
  the calibration is imposed on the occurrences, never inferred from them.

### 1.1 What "NLSSS methodology" is borrowed, and what is not

Wise & Richardson, *What Biostratigraphic Continuity Suggests About Earth
History*, ICC 2023, pp. 611–625. NLSSS is the **number of local,
stage-boundary-straddling species**, where "local" is a 2°×2° latitude /
longitude area and the occurrences come from PBDB.

What this plan takes is **the 2° cell as the definition of "local"**, and the
reason behind it: a cell is small enough that a species found in it on both
sides of a boundary is plausibly the same population, and PBDB coordinates are
good enough to place an occurrence in one. That is the part that transfers.

What this plan does **not** compute is NLSSS. NLSSS is a continuity statistic
about stage boundaries; the statistic here is *first arrival per cell*, which
is a different quantity answering a different question. The artifact should say
so in one line rather than imply it reproduces or extends Wise's result.

**Verification needed before the cell definition is fixed (§8.1).** The method
summary above is from the proceedings' table of contents and secondary
accounts; the paper's methods section was not read. Three choices in it change
our numbers and must be checked against it: where the 2° grid is anchored
(cells from the equator and prime meridian, or from the data), how occurrences
with coarse coordinates are treated, and whether a cell is a fixed grid square
at all rather than a 2° neighbourhood around each occurrence.

---

## 2. Evidence

All counts: `occs/list.json?base_id=txn:43230&show=coords,loc,paleoloc,class,classext,ident,time,strat,geo,ref,ecospace&limit=all`,
4,375 occurrences, CC0, accessed 2026-12-08T23:52Z.

> ### Revised 2026-12-08: Europe added
>
> §2.1–§2.8 below were measured over **three** continents (`AFR`, `ASI`,
> `NOA`). Europe (`EUR`) was added after the artifact was built, on the
> user's instruction to "complete the picture", and South America (`SOA`)
> immediately after. **Every figure in §2.1–§2.8 is the three-continent
> measurement and is superseded**; §2.9 carries the four-continent
> re-measurement and §2.10 the five-continent one, which is what the tests,
> the page and `docs/proboscidea-migration.md` are pinned to. The old
> measurements are kept rather than overwritten because the comparison is
> itself a finding: §2.8's conclusion reverses, and each continent added
> landed where biogeography says it should.
>
> Scope is now every PBDB continent holding proboscideans — **4,370**
> occurrences, of which **2,538** survive the filter. The only records
> excluded for geography are five that carry no continent code.

### 2.1 Africa is a third of the record and all of its deep end *(measured)*

Occurrences by PBDB continent: **`NOA` 1,610, `AFR` 895, `EUR` 861, `ASI` 603,
`SOA` 401**, and 5 in none. The three in scope total **3,108**.

The oldest proboscidean occurrence anywhere is *Eritherium azzouzorum*,
59.24–56 Ma, Morocco, and the next four — *Phosphatherium escuilliei*,
*Daouitherium rebouli*, *Numidotherium koholense* and a Malian numidothere —
are Moroccan, Algerian and Malian at 56–48.07 Ma. The oldest species-rank
occurrence in Asia or North America is *Omanitherium dhofarensis* at
33.9–27.3 Ma in Oman. **Without Africa the dataset begins 25 Myr of secular
time after the clade does, and contains no source area at all**, which is why
Africa is in scope rather than deferred.

Two naming cautions for the legend: PBDB's `NOA` includes Central America
(CR, GT, HN, NI, PA, SV) and its `ASI` includes Oman and Turkey, so the axis
labels should read "PBDB continent", not "Asia". Europe is the obvious fourth
region — Greece alone has 185 occurrences — and the Eurasian split is PBDB's
own, by location rather than by country (Russia appears in both `ASI` and
`EUR`).

### 2.2 The filter funnel, and why the stated filter is not the real one *(measured)*

| step | occurrences |
| --- | --- |
| all Proboscidea occurrences | 4,375 |
| in `AFR`, `ASI` or `NOA` | 3,108 |
| …with coordinates | 3,108 (all of them) |
| …accepted name at species or subspecies rank, identified to a species rather than `sp.` / `indet.` | 1,909 |
| …coordinate **basis** not "political unit" — **the recommended pool** | **1,657** |
| …and basis not unknown either | 1,058 |
| …and coordinate precision also finer than 1° | 1,035 |

Three surprises in that table.

**"At least 2° resolution" removes nothing.** PBDB reports precision as a
one-character code — `D` degrees, `M` minutes, `S` seconds, `1`–`8` decimal
places — and every one of the 4,375 records carries one. The coarsest, `D`, is
whole degrees: already inside a 2° cell. Taken literally the requested filter
is a no-op. The stricter "finer than 1°" costs 23 records.

**The real resolution risk is the `basis` character, not the precision.** The
same `prc` field's first character says where the coordinates came from: `T`
stated in text, `L` nearby landmark, `M` estimated from map, `U` unpublished
field data, `P` **based on political unit**. A `P1` record states one decimal
place of a coordinate derived from a province. In the species-rank pool: `_`
unknown 600, `M` 548, `L` 284, `P` **251**, `T` 215, `U` 11.

**And Africa is where the unknown basis lives**, which decides the
recommendation. **533 of the 600 unknown-basis rows are African** — 79% of
Africa's 679 species-rank rows, against 8 that the `P` filter catches. Dropping
unknown-basis rows would cut Africa to **138 occurrences in 37 cells**, which
would delete most of the continent this scope exists to include. A missing
metadata field is not evidence of a coarse coordinate, whereas `P` positively
states the coordinate was derived from a political unit. So:
**drop basis `P`, keep unknown.** §2.3 measures the stricter pools too, so the
cost of disagreeing is visible.

**One record's coordinates contradict its own country.** `occ:1601057`
(`col:226211`), a *Mammuthus primigenius* that PBDB places in continent `NOA`,
country `US`, carries lat 47.0167, lng 7.1333 — Switzerland. It survives every
filter above and puts a spurious "North American" cell 180° from the rest of
the continent. It is dropped by hand in every measurement below, and §3.1
makes the check that catches it a generated field rather than a thing I
remembered to do.

### 2.3 The grid, and how much the filter choice moves it *(measured)*

2° cells anchored at the equator and prime meridian (`floor(x/2)*2`), the bad
record of §2.2 removed from all three:

| | A: all species rows | **B: drop basis `P` (recommended)** | C: drop `P` and unknown |
| --- | --- | --- | --- |
| occurrences | 1,908 | **1,657** | 1,057 |
| species | 204 | **178** | 167 |
| occupied 2° cells | 375 | **334** | 287 |
| *(species, cell)* pairs | 813 | **675** | 532 |
| median / max occurrences per cell | 2 / 173 | **2 / 173** | 2 / 89 |
| cells with a single occurrence | 149 | **138** | 118 |
| AFR / ASI / NOA occurrences | 679 / 375 / 854 | **671 / 349 / 637** | 138 / 320 / 599 |
| species in 1 cell / 2–4 / 5+ | 101 / 63 / 40 | **85 / 62 / 31** | 87 / 59 / 21 |

The columns differ by up to a third in every row, which is the answer to "do
the filter choices drive the result": they move the counts materially and they
do not move any conclusion in §2.4–§2.7. Pool **B** is the headline everywhere
below; A and C are the sensitivity check.

Geographic extent of pool B: **lat −36 … 74, lng −172 … 160.** It crosses the
antimeridian, which is the whole point (§5.3).

**85 of 178 species sit in a single cell** and cannot show movement at all. The
spread is dominated by late-Pleistocene North American species — in pool B
*Mammut americanum* reaches 70 cells and *Mammuthus columbi* 66, against 22 for
the widest-ranging African species, *Palaeoloxodon recki* — which is largely a
map of where American Quaternary collecting happened.

### 2.4 The calibration relocates the whole record, and at N/Q it relocates it into the Flood *(measured)*

Pool B's 675 *(species, cell)* intervals, Masoretic chronology, default Ice Age
offset, `solve_flood_rate` on the `presets.json` anchors, `midpoint` policy:

| | K/Pg | N/Q |
| --- | --- | --- |
| `lambda_F` | 4.547e9 | 7.408e9 |
| `k_F` | 9.571 | 13.76 |
| `k_PF` | 0.004803 | 0.003043 |
| `window_for` layout | `post_flood` | **`split`** |
| arrivals inside the Flood year | **0 of 675** | **319 of 675** |
| arrivals after it | 675 | 356 |
| data extent | yr 28.3 → 2,049.6 after the Flood | day 91.8 → 365.25, then yr 0 → 2,158.8 |
| oldest arrival | *Eritherium azzouzorum*, Morocco — 4,370.7 BP | 4,399.8 BP |

**At K/Pg the artifact is a migration map: one linear axis, 2,021.4
young-earth years long, every arrival after the Flood, and its oldest arrival
28 years after the Flood's end.** At N/Q **47%** of the arrival events fall
*inside the Flood year*, where "a species arrived in this cell" is not a
migration event at all — it is a burial event during a global flood. The N/Q
panel therefore has to be drawn and captioned as a different thing, not as the
same map on a different clock. The in-Flood share is 49% in pool A and 44% in
pool C; the layout is `split` at N/Q and `post_flood` at K/Pg in all three.
This is the single most important design consequence in this document.

Adding Africa made the K/Pg window 132 years longer at its old end (yr 160.1 →
28.3 on the Asia+NA pool) and, at N/Q, pushed the in-Flood share up from 37%
to 47%: the African deep record is exactly the part that N/Q buries.

The default `POST_FLOOD_BINS` are too coarse here — four of them hold every
arrival. The artifact needs its own bin set, anchored to the Flood so the two
calibrations stay comparable (`fossil_series_plan.md` §2.5): **50-year bins
over years 0–2,100 after the Flood's end** (`ARRIVAL_BINS`), plus the
`FLOOD_BINS` day bins unchanged for the N/Q in-Flood panel. At K/Pg those fill
24 non-empty bins and peak at **2.64 cells a year** in years 800–850, a bin
holding 132 pairs that share one stratigraphic bin.

### 2.5 There are only 61 steps, and two of them fill a third of the map *(measured)*

This is the finding that constrains the deliverable most.

Pool B's 675 *(taxon, cell)* pairs collapse to **66 distinct arrival
instants** (pool A: 72; pool C: 61). The two largest ties carry **106 and 102
pairs**, and **612 of 675 pairs share an arrival time with at least five
others**. The tie values are PBDB stratigraphic-bin midpoints — 0.0703 Ma for
"Late Pleistocene", 1.2958 Ma for a Gelasian-grade bin, and so on.

Of those 66 instants, **61 are the first occupation of some cell**; the other
five are a cell already occupied receiving a second taxon, 11 pairs in all.
And **the two largest of the 61 light up 60 and 59 of the 334 cells at
once** — two steps out of 61 fill a third of the map.

*(The first draft of this section quoted the 106/102 pair ties as though they
were cells. Phase C's `Frame` separates them: `ties` counts pairs and
`entered` counts cells, and the page shows the cell count, because the map
draws cells.)*

**So the animation has 61 frames and no more, whichever calibration is
chosen.** The mapping is monotone, so distinct secular values stay distinct
and tied ones stay tied: K/Pg and N/Q give the same 61. That is not a
spreading population; it is PBDB's binning seen through 5,000× compression.

The consequence for the design: **the map must show the tie structure instead
of hiding it inside smooth motion.** A continuous animation implies temporal
resolution the data does not have. §5.2 takes the frames from the distinct
instants and puts on each the number of cells it adds.

### 2.6 The dating uncertainty is a fifth of the timeline *(measured)*

Occurrence age brackets (`eag`–`lag`) over all 4,375 records: median width
**2.16 Ma**, p90 6.30 Ma, max 23.04 Ma, and **not one record has a zero-width
bracket**.

Mapped through the K/Pg calibration, pool B's *(species, cell)* FAD brackets
become, in young-earth years: median **377.2 yr**, p90 1,174.3 yr, max 3,723.7
yr — against a data span of 2,021.4 years. **The median arrival is dated to
±189 years on a 2,021-year axis, 19% of its width.** Every arrival marker needs
that bracket drawn or encoded, or the map asserts a precision it does not have.

### 2.7 Africa, then Asia, then North America — and that cline is the result *(measured)*

K/Pg, `midpoint`, first occupation of each cell, pool B:

| | cells | earliest cell occupied | median cell occupied |
| --- | --- | --- | --- |
| **AFR** | 66 | **4,370.7 BP** | 3,825.5 BP |
| **ASI** | 124 | **4,238.9 BP** | 3,761.4 BP |
| **NOA** | 144 | **4,089.1 BP** | 3,580.1 BP |

Monotone in both columns, in the biogeographically expected order. The leading
edge reaches Asia **131.8 years** after Africa and North America **149.8 years**
after Asia — **281.6 years** end to end. **Eleven of the twelve
earliest-occupied cells are African**: Morocco (*Eritherium azzouzorum* at
4,370.7 BP, the oldest arrival on the map, and *Phosphatherium escuilliei*),
Algeria, Senegal, Togo, Libya, the Egyptian Fayum and Eritrea.

**The twelfth is Oman**, *Omanitherium dhofarensis* at 4,238.9 BP — and it is
the whole of Asia's leading edge. So the Africa → Asia step the table reports
is, in its earliest instance, a crossing into Arabia, not a long-distance
dispersal into Asia proper; PBDB's `ASI` reaches the Arabian peninsula (§2.1).
The page should name that cell rather than let "Asia" carry it.

Across the three pools the leading-edge figures are **identical for Africa
(4,370.7) and Asia (4,238.9)** and move 36 years for North America (4,089.1 in
B and C, 4,125.8 in A). The median column is not that stable: the Africa→Asia
median gap is 64 years in B, 51 in A and 308 in C, because it is the figure the
basis filter moves most. So **report the leading edge as the result and the
medians as a weaker companion**, not the reverse.

**Addendum (phase E): the cline does not survive N/Q.** Measured on the built
page, at the N/Q contact the three leading edges are **0.1 years apart** —
about **37 days** — against 281.6 years at K/Pg, because **142 of the 334
cells** are first occupied *inside the Flood year*, Africa's and Asia's leading
edges among them (43 African cells, 71 Asian, 28 North American; 45 of the 61
instants are in-Flood). Africa still comes first by the arithmetic, and the
medians still order AFR 4,399.6 / ASI 4,399.5 / NOA 4,172.2 — but the first two
are inside the Flood, days apart. So whether this dataset shows a clade
spreading out of Africa or a clade being buried **is not a fact about the
fossils; it is a consequence of where the post-Flood contact is placed.** That
is a stronger and more useful result than the cline on its own, it is why the
artifact draws two panels rather than one map with a switch (§2.4), and the
page states it in prose above the region tables rather than leaving it for a
reader to notice in a column.

That ordering — and its magnitude, a few hundred young-earth years for a
three-continent spread — is the artifact's actual quantitative output. Both
gaps are of the same order as §2.6's ±189-year bracket on a single arrival, so
the aggregate is what survives the uncertainty, not any individual cell.

### 2.8 No species links all three continents, and Beringia is a hole in the map *(measured, and reversed by §2.9)*

**Superseded.** With Europe in the dataset this is no longer true: 22 species
span two or more continents and six span three, *Mammuthus primigenius*
among them. See §2.9. The three-continent measurement follows.

Eight species occur on two of the three continents, and **none on all three**.
Each one's earliest cell per continent, pool B, K/Pg, `midpoint`:

```
  Gomphotherium angustidens    AFR 4145.2   ASI 4089.1    AFR first
  Tetrabelodon angustidens     AFR 4145.2   ASI 3838.1    AFR first
  Tetralophodon longirostris   AFR 4016.9   ASI 4001.1    AFR first
  Palaeoloxodon recki          AFR 3838.1   ASI 3580.1    AFR first
  Choerolophodon pentelici     ASI 4047.7   AFR 3761.4    ASI first
  Zygolophodon turicensis      ASI 4073.2   AFR 3971.7    ASI first
  Mammut matthewi              ASI 4056.2   NOA 3933.2    ASI first
  Mammuthus primigenius        NOA 3761.4   ASI 3359.6    NOA first
```

So the Africa→Asia link is carried by six species and the Asia→North America
link by two — and **only five of the eight run in the direction §2.7's
aggregate does.** Two Africa–Asia species are Asia-first, and *Mammuthus
primigenius*, the woolly mammoth, whose Beringian crossing is the textbook
case, appears in North America **402 young-earth years before** Asia, because
its North American occurrences sit in an older PBDB bin than its Asian ones.

Five of eight is barely better than a coin toss, which is the point: §2.7's
ordering is a property of 334 cells in aggregate, not something any single
species demonstrates.

**And the Bering land bridge itself is unsampled.** In the Pacific-centred
frame of §5.3 the easternmost Asian cell sits at shifted longitude 160 and the
westernmost North American one at 188: a 28° gap containing no occupied cell,
and the only gap wider than 20° anywhere in the shifted range (−18 … 298). Only
3 cells lie within 20° of the antimeridian, all of them Chukotka and Alaska
*Mammuthus primigenius*.

The crossing is therefore a hole in the map rather than a path across it. The
artifact draws occupancy over time; **it draws no arrows, no paths and no
Beringian crossing**, and it says so where a reader will look before concluding
otherwise.

---

### 2.9 Europe, and what it changes *(measured 2026-12-08)*

Europe was added after phases A–F were built. PBDB's `EUR` holds **861**
Proboscidea occurrences, of which **716** are at species rank and **709**
survive the basis filter — so Europe is the second-largest contributor after
North America, and the best documented: only **53** of its 716 species-rank
rows state no coordinate basis, against **533** of Africa's 679.

**The funnel, four continents.** 3,969 records in `AFR`/`ASI`/`EUR`/`NOA`;
1,344 dropped for rank, 258 for a political-unit basis, 1 for coordinates
outside its continent; **2,366 kept, 202 species**, AFR 671 / ASI 349 /
EUR 709 / NOA 637.

**The grid.** 443 occupied 2° cells (AFR 66 / ASI 124 / EUR 110 / NOA 144),
**1,005** *(taxon, cell)* pairs, 163 cells on a single occurrence, 96 of 202
species in one cell. Re-gridding: 1,173 / 1,005 / 742 / 558 pairs at
1°/2°/5°/10°.

**The continents no longer partition the cells.** 66 + 124 + 110 + 144 = 444
over 443 distinct cells: the 2° cell at **40°N, 26°E — the Dardanelles** —
holds occurrences filed under both `ASI` and `EUR`. It is the only one, and
`test_one_cell_straddles_the_asia_europe_line` pins it, because if a refresh
makes it two the per-continent tables stop adding up.

**The steps got worse, not better.** 87 distinct pair instants (was 66), of
which **76** are some cell's first occupation (was 61); the two largest fill
**65 cells each**. Europe bought 330 more pairs for 21 more instants, so the
record is more tied, not better resolved. 915 of the 1,005 pairs share an
instant with at least four others.

**The cline survives, and Europe lands where biogeography expects.** K/Pg,
`midpoint`, first occupation of each cell:

| | cells | earliest cell occupied | median cell occupied |
| --- | --- | --- | --- |
| **AFR** | 66 | **4,370.7 BP** | 3,825.5 BP |
| **ASI** | 124 | **4,238.9 BP** | 3,761.4 BP |
| **EUR** | 110 | **4,145.2 BP** | 3,919.2 BP |
| **NOA** | 144 | **4,089.1 BP** | 3,580.1 BP |

Leading edge: Asia 131.8 years after Africa, Europe **93.7** after Asia,
North America **56.1** after Europe — 281.6 end to end, unchanged, because
Africa and North America are still the endpoints. The order is the expected
one and the direction survives the `maximum` policy.

**But the median column is no longer monotone**, and that is worth more than
the cline. Europe's median cell (3,919.2) is the *oldest of the four*, older
than Asia's (3,761.4), because Europe's occupied cells are dense and
uniformly well dated rather than strung out across the window. A median here
measures sampling density as much as timing. §2.7's advice — report the
leading edge, treat the medians as a weak companion — is now not advice but a
requirement.

**§2.8 reverses.** Over three continents, eight species spanned two and
**none spanned three**: the aggregate ordering had no taxon-level support at
all, which was the artifact's weakest point. With Europe, **22 species span
two or more continents and six span three**:

| span | species |
| --- | --- |
| ASI + EUR | 12 |
| AFR + ASI + EUR | 5 |
| AFR + EUR | 2 |
| ASI + EUR + NOA | 1 — *Mammuthus primigenius* |
| AFR + ASI | 1 |
| ASI + NOA | 1 |

Europe is the connective tissue the three-continent dataset was missing: 19
of the 22 involve it. *Mammuthus primigenius* is the one species carrying the
Beringian link across Asia, Europe and North America. The caveat does not
disappear — only **8 of the 22** follow the aggregate AFR→ASI→EUR→NOA order,
and no occupied cell is in the 28° Bering gap — but it changes from "no taxon
supports this" to "some taxa support this, most are silent". The page says
so.

**N/Q still collapses it.** 533 of 1,005 arrivals (53%, was 47%) and 215 of
443 cells are inside the Flood year; the four leading edges are 0.1 years
apart. The §2.7 addendum stands unchanged and is, if anything, stronger.

**Arrival rate.** Peak 3.18 cells/year in post-Flood years 800–850 (159
pairs, was 2.64 and 132), 25 non-empty bins.

**Brackets narrow slightly.** Median *(taxon, cell)* bracket 251.3
young-earth years (was 377.2) on the same 2,021-year window; p90 1,174.3 and
max 3,723.8 unchanged. Europe's record is better dated than Africa's, so it
pulls the median down without touching the tail. Measured per *cell* — what
the map draws — the median is 305.

**What is still missing.** South America (`SOA`, 401 occurrences), which
gomphotheres reached. Adding it would test the one direction this dataset
cannot speak to, and it is the obvious next question.

---

### 2.10 South America, and the interchange *(measured 2026-12-08)*

PBDB's `SOA` holds **401** Proboscidea occurrences, of which **172** survive
the filter — the smallest contributor, and the one species-poorest: it adds
**one** species to the dataset (202 → 203), because the South American record
is a handful of gomphothere taxa, and *Notiomastodon platensis* alone occupies
66 cells.

**The funnel, five continents.** 4,370 records; 1,570 dropped for rank, 261
for a political-unit basis, 1 for coordinates outside its continent;
**2,538 kept, 203 species**, AFR 671 / ASI 349 / EUR 709 / NOA 637 / SOA 172.
Scope is now every PBDB continent holding proboscideans, so a blank region on
the map is a real absence rather than an artefact of the fetch — which is what
makes the empty Bering strip worth remarking on at all.

**The grid.** 513 occupied 2° cells (SOA 70), **1,082** pairs, 194 cells on a
single occurrence, 95 of 203 species in one cell. Re-gridding: 1,275 / 1,082 /
787 / 587 pairs at 1°/2°/5°/10°. The Dardanelles cell is still the only one
holding two continents, so the per-continent counts sum to 514 over 513.

**The cline extends, and South America is last.**

| | cells | earliest cell occupied | median cell occupied |
| --- | --- | --- | --- |
| **AFR** | 66 | **4,370.7 BP** | 3,825.5 BP |
| **ASI** | 124 | **4,238.9 BP** | 3,761.4 BP |
| **EUR** | 110 | **4,145.2 BP** | 3,919.2 BP |
| **NOA** | 144 | **4,089.1 BP** | 3,580.1 BP |
| **SOA** | 70 | **4,057.6 BP** | 3,580.1 BP |

Gaps of 131.8, 93.7, 56.1 and **31.5** years — **313.1 end to end**, up from
281.6, because South America is now the young end. The direction survives the
`maximum` policy.

**This is the closest thing the exercise has to an out-of-sample check.** The
three-continent cline was measured first and the artifact built on it; Europe
and South America were added afterwards, and **each landed where biogeography
independently says it should** — Europe between Asia and North America, South
America last, which is the Great American Biotic Interchange. Neither was
positioned by anything in the model. That is weak evidence (the ordering is
largely a restatement of PBDB's stratigraphic ages, which already encode it)
but it is not nothing, and it is more than the three-continent version had.

**Both long crossings now have taxa.** 25 species span two or more
continents, six span three:

| span | species |
| --- | --- |
| ASI + EUR | 12 |
| AFR + ASI + EUR | 5 |
| **NOA + SOA** | **3** — *Cuvieronius hyodon*, *C. tropicus*, *Mastotherium hyodon* |
| AFR + EUR | 2 |
| **ASI + EUR + NOA** | **1** — *Mammuthus primigenius* |
| AFR + ASI | 1 |
| ASI + NOA | 1 |

So the Beringian step and the Panamanian step are each carried by named taxa,
where the three-continent dataset had neither. The caveat that remains is that
12 of the 25 are Asia–Europe pairs across a shared land border, which is the
cheapest kind of two-continent species there is.

**Everything else moved the way adding data moves things.** 91 distinct pair
instants and **81** frames (the two largest filling 94 and 85 cells); peak
arrival rate 3.84 cells/year, still in post-Flood years 800–850, which is
itself evidence the bin is PBDB's and not the record's; brackets unchanged
(251.3 median per pair, 377.2 per cell); N/Q still collapses the ordering to
0.1 years, now with 540 of 1,082 arrivals and 222 of 513 cells inside the
Flood year.

**The map frame had to grow.** South America reaches shifted longitude 322 and
latitude −42, past the old east edge of 305 and sitting exactly on the old
south edge; `VIEW` is now −25…332 by −48…80.

### 2.11 The Septuagint, and what a chronology moves *(measured 2026-12-08)*

The page now offers both chronologies in `web/presets/presets.json` behind one
toggle, since showing the two post-Flood contacts on different timelines would
be meaningless. Septuagint: age of the earth 7,500, Flood 5,324–5,323 BP, Ice
Age ending 4,200 BP — **marked provisional in the presets** ("the Flood date
is the author's figure; age_of_earth is still a placeholder"), which the page
repeats wherever it is selected rather than presenting the two as equals.

| K/Pg, leading edge | Masoretic | Septuagint |
| --- | --- | --- |
| AFR | 4,370.7 | 5,306.1 |
| ASI | 4,238.9 | 5,227.5 |
| EUR | 4,145.2 | 5,171.6 |
| NOA | 4,089.1 | 5,138.1 |
| SOA | 4,057.6 | 5,119.4 |
| **span** | **313.1** | **186.7** |

**Same order, 40% less spacing.** The Septuagint presses the same sequence
into a shorter post-Flood interval, because the Ice Age anchor moves with the
chronology and the calibration follows it. One more axis on which the
direction is the result and the magnitude is not — alongside the filter pools
(§2.3) and the range policies (§2.7).

**What a chronology does not move**, which is what let the page carry four
panels for the size of two: the 513 cells, the 1,082 pairs, each cell's
earliest taxon, the 81 step instants and their order, every epoch, and the
540-of-1,082 in-Flood count at N/Q. All of those are read off the secular
record, which no chronology touches. The page holds one cell table and one
step table and gives each panel only the dates — it is 203 KB with four
calibrations against 301 KB with two.

**The prose had to become dynamic.** Several figures on the page move with
the chronology (the window, the median bracket, the leading-edge spread), and
a toggle that left "313.1 years apart" standing over a Septuagint map would
be worse than no toggle. Those are `data-fill` spans the script sets, and a
test asserts the Masoretic values are not also hard-coded in the HTML.

---

## 3. Data format

### 3.1 `card.occurrences/1`

A new interchange document, sibling to `card.ranges/1` and following all of its
conventions (declared `unit`, generated `filtering`/`summary`/`review` blocks,
unknown keys rejected, mandatory resolved `taxon_id`, license copied from
PBDB's own `datainfo`, `reviewed: false` until a person checks it).

```json
{
  "$comment": ["Generated by analysis/tools/fetch_pbdb_occurrences.py from the",
               "snapshot named in `source`. Do not edit by hand. ...",
               "No cell-derived count appears here. ..."],
  "schema": "card.occurrences/1",
  "label": "Proboscidea",
  "rank": "species",
  "unit": "Ma",
  "cell_degrees": 2,
  "source": {
    "name": "The Paleobiology Database",
    "url": "https://paleobiodb.org/",
    "license": "Creative Commons CC0",
    "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "taxon_id": "txn:43230",
    "taxon_name": "Proboscidea",
    "class": "Mammalia",
    "requests": {
      "AFR": ".../occs/list.json?base_id=txn:43230&continent=AFR&show=coords,loc,class,ident,time&limit=all&datainfo",
      "ASI": "... continent=ASI ...",
      "NOA": "... continent=NOA ..."
    },
    "retrieved": "2026-12-09T00:21:47Z",
    "snapshot": "pbdb/proboscidea-occs.snapshot.json.gz",
    "reviewed": false
  },
  "filtering": {
    "records": 3108,
    "continents": ["AFR", "ASI", "NOA"],
    "basis_excluded": ["P"],
    "dropped": {
      "accepted name not at species rank": 1199,
      "coordinate basis based on political unit": 251,
      "coordinates outside their continent": 1
    },
    "kept": 1657
  },
  "summary": {
    "taxa": 178,
    "by_continent": {"AFR": 671, "ASI": 349, "NOA": 637},
    "countries": 60,
    "basis": {"L": 283, "M": 548, "T": 215, "U": 11, "_": 600},
    "precision": {"1": 53, "2": 37, "3": 34, "4": 576, "5": 26, "6": 65,
                  "7": 3, "8": 3, "D": 30, "M": 225, "S": 605},
    "oldest_early": 59.24,
    "youngest_late": 0.0,
    "lat_range": [-34.583302, 75.196945],
    "lng_range": [-170.344727, 161.0]
  },
  "review": {
    "coordinates_outside_continent": ["occ:1601057 (US 47.0167,7.13333)"],
    "unknown_basis": 600,
    "taxa_in_one_country": 111,
    "taxa_on_two_or_more_continents": ["Choerolophodon pentelici",
      "Gomphotherium angustidens", "Mammut matthewi", "Mammuthus primigenius",
      "Palaeoloxodon recki", "Tetrabelodon angustidens",
      "Tetralophodon longirostris", "Zygolophodon turicensis"]
  },
  "occurrences": [
    {"id": "occ:1012850", "taxon_id": "txn:46016", "taxon": "Mammut americanum",
     "lat": 37.90472, "lng": -82.445557, "basis": "M", "precision": "S",
     "continent": "NOA", "cc2": "US", "early": 2.58, "late": 0.0117,
     "interval": "Pleistocene"}
  ]
}
```

**As built (phase A).** The tool reproduces §2.2's funnel exactly: 3,108
records in, 1,657 kept, AFR 671 / ASI 349 / NOA 637, 178 species, the eight
two-continent species of §2.8, and the one bad coordinate dropped and named.
Three things the sketch did not foresee:

- **The identification filter currently drops nothing.** Every record whose
  accepted name is at species or subspecies rank also carries a species
  epithet, so the rank filter accounts for all 1,199 dropped rows on its own.
  The `ids` check stays, because the two conditions are not the same one and a
  PBDB edit can separate them; a fixture covers it instead of real data.
- **Identification is read from a field chosen by rank** (`ids` for species,
  `idg` for genus). A genus-rank variant would otherwise drop every row, since
  genus-rank records carry no `ids`.
- **Nothing in PBDB is coarser than a degree**, now visible in the file:
  `precision` has 30 rows at `D` and none below it, which is §2.2's first
  surprise as a generated count rather than a claim.

Decisions beyond the inherited ones:

- **One row per occurrence, not per cell.** The cell is derived, so changing
  `cell_degrees` is a rebuild of the artifact and not a re-fetch. It also keeps
  the file reviewable: a wrong coordinate is visible as a coordinate.
- **No cell-derived count appears in the document**, for the same reason:
  `cells`, `pairs` and the distinct-instant counts of §2.3–§2.5 are functions of
  `cell_degrees`, and a dataset file that carried them would go stale whenever
  the grid changed — a re-fetch to answer a question about resolution.
  `cell_degrees` stays, as the dataset's *declared intent* (2°, after §1.1), and
  `card.grid` is the only code that turns a coordinate into a cell. The
  characterization tests compute those counts in phase B.
- **`basis` and `precision` are split into separate fields.** PBDB's `prc`
  packs them into two characters (§2.2). Carrying them apart means the filter
  that matters is expressible in the document rather than only in code.
- **`continent` is PBDB's own**, taken from a per-continent query rather than
  mapped from `cc2` here. PBDB splits Russia between `ASI` and `EUR` by
  location, which a country-code table cannot do. Note `NOA` includes Central
  America (CR, GT, HN, NI, PA, SV) and `ASI` includes Oman and Turkey — the
  artifact's legend should say "PBDB continent" and not "Asia".
- **5 of 4,375 occurrences are in no continent.** They are reported in
  `filtering.dropped`, never silently lost.
- **`dropped["coordinates outside their continent"]` is a generated check, not
  a habit.** §2.2's Swiss *Mammuthus* survives every other filter. The tool
  compares each occurrence against a coarse bounding box for the continent it
  was *fetched under* and drops the contradictions, naming them in `review`,
  the way `fetch_pbdb.py` drops and names inconsistent brackets. The boxes are
  three stated geographic facts (`CONTINENT_BOXES`), deliberately generous, not
  derived from the data they filter; measured against all 3,108 records they
  reject exactly one. A box is crude on purpose: it catches wrong hemispheres
  and transposed coordinates, which is the failure mode seen, and claims
  nothing finer.
- **PBDB's `gpl` is not used as an error signal, though it looked promising.**
  The bad record carries `gpl: "not computable using this model"`, but so do
  560 of the 1,909 species rows — mostly Quaternary occurrences the plate model
  has nothing to rotate. It is a symptom here, not a test.
- **`review.unknown_basis` is reported because the recommendation depends on
  it.** 600 of 1,909 rows have no basis, almost all African (§2.2). A reader
  who disagrees with keeping them needs the count in the file, not in a plan.
- **The accepted name is the grouping key, the identified name is kept.**
  `tna`/`tid` after PBDB's taxonomic reconciliation is what groups cells;
  `idn`/`iid` is kept for review, because `tdf: "recombined as"` on 732 rows
  means the printed name and the accepted name differ often.

### 3.2 Arrival brackets from occurrence brackets

Per *(taxon, cell)*, following PBDB's own definition of a first and last
appearance so the numbers can be checked against `taxa/list.json`:

```
fad_early = max(early)    fad_late = max(late)
lad_early = min(early)    lad_late = min(late)
```

`fad_early >= fad_late` and `fad_early >= lad_early` hold by construction, so
`Interval.__post_init__` accepts the result and all three `ranges.py` policies
apply unchanged. `midpoint` is the default here too.

---

## 4. Package changes

One new module, **`src/card/grid.py`**, **stdlib only** — same rule as
`ranges.py`, `models.py`, `calibrate.py` and `series.py`, and for the same
reason even though this artifact never runs in Pyodide: it is where the
numerical core lives and the no-numpy guard in
`tests/test_package_structure.py` covers the whole set.

```python
@dataclass(frozen=True)
class Occurrence:                  # input, secular years, AGEs
    id: str
    taxon: str
    taxon_id: str | None
    lat: float                     # degrees, -90..90
    lng: float                     # degrees, -180..180
    early: float                   # oldest the occurrence could be
    late: float                    # youngest it could be
    label: str | None = None       # region tag carried through, e.g. "AFR"

@dataclass(frozen=True)
class Cell:
    lat: float                     # southern edge, a multiple of `degrees`
    lng: float                     # western edge
    degrees: float

@dataclass(frozen=True)
class OccurrenceDataset:
    label: str; rank: str; cell_degrees: float
    occurrences: tuple[Occurrence, ...]
    source: Mapping[str, Any]

@dataclass(frozen=True)
class CellArrival:                 # output of the mapping
    cell: Cell
    taxon: str
    label: str | None              # the region tag
    arrival: MappedInterval        # from card.ranges, unmodified
    occurrences: int
```

Functions:

- `cell_for(lat, lng, degrees)` → `Cell`. `floor(x / degrees) * degrees`, with
  one rule that is not decoration: **a point exactly on a cell's northern or
  eastern edge belongs to the next cell**, and lat 90 is clamped into the
  northernmost cell. Same spirit as `ranges.py`'s boundary rules — the grid is
  an exact partition and a point on an edge must land deterministically, not
  wherever the floating-point divide puts it.
- `parse_occurrences(doc)` / `load_occurrences(path)` → `OccurrenceDataset`.
  Reads `card.occurrences/1` only. Unknown keys rejected, unit converted at the
  loader, ids unique, `cell_degrees` required. No PBDB field names.
- `intervals_for_cells(dataset, degrees=None, min_occurrences=1)` →
  `list[Interval]`. The §3.2 aggregation. Returns `card.ranges.Interval`s with
  `id = f"{taxon_id}@{lat}_{lng}"`, `group = taxon`, `occurrences` = the count
  behind the pair. **This is the whole bridge to `ranges.py`** and the reason
  this module is ~250 lines rather than a second range engine.
- `map_arrivals(model, chronology, dataset, policy="midpoint", degrees=None)` →
  `list[CellArrival]`. Calls `ranges.map_intervals` once and zips the result
  back onto cells. No second root-finding path.
- `cell_frames(arrivals)` → `list[Frame]`, one per **distinct** arrival instant
  (§2.5), each carrying the instant, the cells entered at it, and the running
  occupied set. `Frame.ties` is how many cells share the instant, so the page
  can show it.
- `arrival_bins(arrivals, chronology, post_flood_bins=ARRIVAL_BINS)` →
  `list[RateBin]`, delegating to `ranges.rate_bins`. `ARRIVAL_BINS` is the
  50-year set from §2.4.
- `first_arrival_by_label(arrivals)` → per region tag: cells, earliest, median.
  This is §2.7's table, and it is the artifact's headline result, so it is
  computed in the package and pinned by a test rather than in a build script.

Error contract exactly as `models.py` and `ranges.py`: invalid input raises
`ValueError`, never a NaN and never a plausible number. Latitudes outside
−90…90 and longitudes outside −180…180 raise. An interval past
`max_secular_age()` keeps `in_range=False` and is reported, never dropped.

New entry in `_EXPORTS` per name, no eager import; `card.grid` added to the
no-numpy/no-scipy guard.

**As built (phase B).** `cell_for`, `Cell`, `Occurrence`,
`OccurrenceDataset`, `parse_occurrences`, `load_occurrences` and
`intervals_for_cells` landed; `map_arrivals`, `cell_frames`, `arrival_bins`
and `first_arrival_by_label` are phase C. Four additions and one correction:

- **Longitude 180 folds onto −180.** They are the same meridian, so they must
  be the same cell; without the fold a point at exactly 180 fell in a cell of
  its own. PBDB holds proboscidean points at exactly 161.0 and 0.0 degrees, so
  round coordinates are the common case and not an edge one.
- **Latitude 90 is clamped into the northernmost row**, there being no cell
  above the pole. Latitude −90 needs no such rule and does not get one: under
  a grid anchored at 0 it already starts a legitimate cell.
- **`Cell.width_km`** is in the package rather than the page, so §5.3's
  equal-angle caveat is a computed number: 222 km on the equator, 58 km at
  74–76°. The plan said 61 km, which is the width *at* latitude 74 rather than
  across the cell that starts there; the cell is the thing being counted.
- **An arrival is never extant.** `card.ranges` clamps an extant taxon's LAD
  to the present, which is right for a taxon's range and wrong for a cell: it
  would run every living species' bar to 0 in every cell it was ever found in.
  `intervals_for_cells` therefore sets `extant=False` on every pair.
- **`continent` is accepted as a spelling of `label`.** The generic format
  names the region tag `label`; the fetch tool writes `continent`, which is
  the same thing for its datasets. One documented alias, rather than
  duplicating the value in the file or giving the data file a vaguer name.

### 4.1 `card grid` CLI command

`card grid <occurrences.json> --config run.yaml [--policy ...] [--degrees 2]
[--min-occurrences 1] [--table arrivals|bins|regions] [-o out.csv]`, modelled
on `card ranges` and sharing `series.header_lines` for provenance, so the
artifact's numbers are reproducible from the command line without the page.
One writer behind both the CLI and the page, the way `ranges.to_csv` is.

**As built (phase D).** `grid.to_csv` with three tables, the CLI command, and
`docs/cli.md`. Three notes:

- **The caveats are in the file, not only in the write-up.** Six `# caveat:`
  lines, including the two §5.3 requires the page to carry — equal-angle cells
  and modern coordinates — so §7 travels with the numbers. `ranges.to_csv`
  established the pattern; this follows it.
- **The header carries the `steps` line**: how many distinct instants the
  cells are first occupied at, and how many cells the largest fills. That is
  §2.5 stated where a reader meets the data, before they plot it.
- **`_timestamp` was factored out of `_run_ranges`** so `--generated` means
  the same thing in both commands and either file is reproducible byte for
  byte. `test_grid.py` pins `card grid` to `to_csv` the way `test_ranges.py`
  pins `card ranges`.

### 4.2 Tests

- `tests/test_grid.py` — cell arithmetic including the edge rules and the
  antimeridian, the §3.2 aggregation, `parse_occurrences` validation, frames
  and ties, the error contract, and a hand-written fixture of ~14 occurrences:
  two cells one species, one species on a cell edge, one at lng 180, one in the
  southern hemisphere (Africa reaches lat −36, so `floor` on negatives is now
  exercised by real data), one past `max_secular_age`, one zero-width bracket
  (which PBDB never has — §2.6 — so only a fixture can cover it), and one whose
  coordinates contradict its country.
- `tests/test_characterization.py` — **pin §2.3, §2.4, §2.5 and §2.7.** Pool
  B's 675 pairs / 334 cells / 178 species, the 0-vs-319 in-Flood swing between
  K/Pg and N/Q, the 66 distinct FAD values and 61 distinct cell instants, and
  the three-continent cline — 4,370.7 / 4,238.9 / 4,089.1 BP. These are the
  numbers the artifact asserts; if a model change moves them, re-pin in the
  same commit.
- `tests/test_fetch_pbdb_occurrences.py` — the fetch tool offline against its
  committed snapshot, mirroring `test_fetch_pbdb.py`: the funnel counts of
  §2.2, the `prc` split, the continent assignment, the
  coordinates-outside-country check, and `--check`.
- `tests/test_docs.py` already executes every ```python block in `docs/`, so
  the artifact's own write-up is covered by writing it there (§5.4).

---

## 5. The artifact

### 5.1 Layout

```
analysis/
  README.md                         how to rebuild, and the review gate
  tools/
    fetch_pbdb_occurrences.py       --check / --rebuild / --drift, like fetch_pbdb.py
    pbdb-occurrence-datasets.json   the spec: taxon id, rank, continents, basis filter
  data/
    proboscidea-occs.json           card.occurrences/1, committed
    pbdb/proboscidea-occs.snapshot.json.gz   raw PBDB responses, committed
    land-110m.json                  Natural Earth 110m land, public domain, committed
  proboscidea_migration/
    build.py                        the generator
    page.html.in                    template
    out/index.html                  the artifact, self-contained, committed
```

`analysis/` is new and top-level, next to `examples/` and `web/`. Not inside
`web/`, because nothing here is part of the CARDulator app and its test, build
and lint configuration should not have to grow a second entry point.

**`.gitignore` needs two negations.** `*.png` is ignored repo-wide and the
`!web/public/*.svg` / `*.jpg` negations are scoped to `web/public/`, so
`analysis/**` assets need their own `!` lines or the artifact's images will
silently not be committed.

### 5.2 The page

One self-contained HTML file: inline CSS, inline JSON, one inline script, no
network, no CDN, no build step beyond `build.py`. It opens offline from the
filesystem.

Sections, top to bottom:

1. **What this is.** Three sentences and the §7 caveat box, above the map, not
   below it. `fossil_series_plan.md` §7's last bullet is the reason: the number
   travels further than the method.
2. **Two map panels, K/Pg and N/Q, side by side**, each with its own time
   control. Not one map with a calibration switch — §2.4 makes them different
   objects (one panel is a post-Flood migration map, the other is 47%
   deposition during the Flood year), and setting them side by side is the
   comparison asked for.
3. **The time control is a step through the 61 frames** (§2.5), not a
   continuous slider. Each step shows its true age, the secular age it was
   mapped from, and how many cells it adds — up to 60 of the 334. A play
   button steps; it does not interpolate. Cells entered at the current step flash, cells already occupied
   stay filled, and a cell's fill encodes how many species it holds.
4. **Arrival brackets are drawn.** Each newly occupied cell carries its
   ±bracket as a bar on the time axis, per §2.6. A cell whose bracket spans
   more than a quarter of the window is drawn hatched, because its position in
   the sequence is not meaningful.
5. **Arrival-rate panel** — `arrival_bins`, cells entered per young-earth year,
   on 50-year bins (§2.4), with the N/Q in-Flood day bins as a separate strip,
   split by continent so the Africa → Asia → North America ordering is visible
   as three offset curves rather than inferred from the map.
6. **Region summary** — §2.7's table of three continents, with the 131.8-year
   and 149.8-year leading-edge gaps as the stated result and the medians marked
   as the weaker companion, and §2.8's eight two-continent species beside it as
   the stated non-result: six Africa–Asia, two Asia–North America, none across
   all three, five of eight in the aggregate's direction, and the Bering gap
   empty.
7. **Provenance footer** — PBDB access time, CC0, taxon id, the resolved
   calibration parameters for both panels, `card` version, and the build
   timestamp. Same content as `series.header_lines`.

### 5.3 The map, with no new dependency

Equirectangular, **Pacific-centred**: longitudes shifted to `lng + 360 if
lng < -30 else lng`. Measured on pool B this turns a raw extent of −172…160
into **−18 … 298**, reading west Africa → Africa → Asia → Beringia → North
America left to right, with the only gap wider than 20° being the empty 28°
Bering strip at 160…188 (§2.8). In an unshifted projection Asia and North
America sit at opposite edges and the crossing the artifact is about is torn in
half; with Africa in scope, −30 is still the right shift meridian, because the
westernmost African cell is at −18.

Coastlines are **Natural Earth 1:110m land, public domain**, converted once by
`build.py` into a list of simplified polylines in the shifted frame and inlined
as a few tens of KB of JSON. Polygons crossing the shift meridian are split at
it at build time. No cartopy, no geopandas, no tiles, no runtime projection
code — the whole transform is `x = (lng' + 18) * k`, `y = (74 - lat) * k`, over
a 316° × 110° field (lat −36 … 74).

Two honesty notes the page must carry. A 2° cell is **222 km wide on the
equator and 58 km in the row at 74–76°** (`Cell.width_km`), so cell counts are
not comparable across latitude — and Africa makes that worse, because the equatorial African cells
are the widest on the map and the Siberian ones the narrowest. And nothing here
is a paleogeographic reconstruction: PBDB does supply rotated paleocoordinates
(`pla`/`pln`, 3,219 of 4,375 records) and they are deliberately **not** used
(§8.3).

### 5.4 Write-up

`docs/proboscidea-migration.md`, in the mkdocs site, carrying the §2 tables as
executed ```python blocks against ```text expected output, so every number in
the prose is pinned by `tests/test_docs.py` exactly as the tutorials are. The
page itself is linked from `docs/gallery.md`. `mkdocs build --strict` must
pass.

---

## 6. Phases

Each phase is a commit that leaves the suite green.

- **A — occurrence format and fetch tool.** `analysis/tools/fetch_pbdb_occurrences.py`,
  the spec file, the committed snapshot and `proboscidea-occs.json`,
  `tests/test_fetch_pbdb_occurrences.py`. Pins the §2.2 funnel and the
  coordinates-outside-country check. No package change yet.
- **B — `card.grid`.** *Built.* The module, `_EXPORTS`, the no-numpy guard
  (which now parses, grids, aggregates and maps with both wheels blocked),
  `tests/test_grid.py` (93 tests), and the §2.3 / §2.5 characterization pins:
  1,657 occurrences, 178 species, 334 cells, 675 pairs, 138 single-occurrence
  cells, 85 species in one cell, AFR 66 / ASI 124 / NOA 144 cells, and the 66
  distinct midpoint FADs with their 106- and 102-pair ties. The distinct
  *instants* of §2.5 need a calibration and are pinned in phase C.
- **C — mapping and the numbers.** *Built.* `CellArrival`, `map_arrivals`,
  `Frame`, `cell_frames`, `ARRIVAL_BINS`, `arrival_bins`, `RegionArrivals` and
  `first_arrival_by_label`, with the §2.4–§2.7 pins at both calibrations: the
  0-vs-319 in-Flood swing, the 28.3 → 2,049.6 year window, the N/Q split axis,
  61 frames, the 377-year median bracket, and the cline (AFR 4,370.7 / ASI
  4,238.9 / NOA 4,089.1, gaps 131.8 and 149.8). **The cline is confirmed**, and
  it holds under the `maximum` policy as well as `midpoint`. Deliberately
  before any drawing code, which is what made §2.5's pairs-versus-cells
  conflation visible.
- **D — `card grid` CLI.** *Built.* `grid.to_csv` with the `arrivals`, `bins`
  and `regions` tables, the shared provenance header and the §7 caveats, the
  command, `docs/cli.md`, and CLI tests pinned byte-for-byte to the writer as
  `card ranges` is.
- **E — the static page.** *Built.* `analysis/proboscidea_migration/build.py`
  (generator and template in one file, 11 KB of it the page's own CSS and JS),
  `analysis/data/land-110m.json`, the committed `out/index.html` (207 KB), and
  `tests/test_migration_artifact.py`. Five notes:

  - **`build.py --check` is the test**, as planned: it rebuilds from the
    committed dataset, the committed coastline and `web/presets/presets.json`
    and compares bytes, so a stale artifact fails CI the way
    `generate_precomputed.py --check` does.
  - **No `.gitignore` negation was needed.** The plan expected one because
    `*.png` is ignored repo-wide; the page turned out to need no raster at
    all — it is inline SVG — so there is nothing to negate.
  - **No build timestamp**, against the plan's §5.2 item 7. A build time
    tells a reader nothing the PBDB retrieval time and the `card` version do
    not, and it would make the artifact differ from itself on every run,
    which is the whole of `--check`. The page says so where the timestamp
    would have been.
  - **A real bug in the coastline split.** The Pacific-centred shift tears
    rings that cross 30°W, and the first version dropped the one-vertex
    fragments at each end of a ring that crosses an even number of times —
    Greenland crosses four, so part of its coast was silently missing. A ring
    is closed, so the last piece and the first are one piece of coastline
    unless the closing edge itself crosses; joining them fixes it, and
    `test_splitting_keeps_every_vertex` asserts no vertex is lost from any of
    the 127 rings. Antarctica legitimately spans every longitude, so the
    invariant is per edge, not per path.
  - **The N/Q panel is the artifact's real finding** — see §2.7's addendum.
- **F — write-up.** *Built.* `docs/proboscidea-migration.md`, the mkdocs nav
  entry and a gallery link. Four executed `python` blocks, so every number on
  the page is pinned by `tests/test_docs.py` and the prose cannot drift from
  the code. `mkdocs build --strict` passes with only the six pre-existing
  `gallery.md` image warnings (those PNGs are gitignored and generated by
  `docs/generate_figures.py` in CI).

  Writing it caught a foot-gun worth recording: **`OccurrenceDataset.unit` is
  the unit the *file* declared, and the ages are already years**, because
  `parse_occurrences` converts at the loader. Printing a value next to
  `dataset.unit` is wrong by a factor of a million, which is exactly what the
  page's first draft did until `test_docs.py` ran it. The page now says so.

Phases A–D are package and tooling and can be reviewed without looking at any
HTML; E–F are the artifact.

---

## 7. What this does and does not show

Everything in `fossil_series_plan.md` §7 applies unchanged. Five additions
specific to this artifact:

- **The spatial pattern is a sampling map first.** 138 of 334 cells hold one
  occurrence, and the two widest-ranging species are late-Pleistocene North
  American ones in 70 and 66 cells. The dense American mid-latitude band is
  where people have collected, not necessarily where the animals were — and the
  same caution cuts the other way in Africa, where 533 of 679 species-rank rows
  have no recorded coordinate basis (§2.2).
- **There are 61 steps, not 675.** §2.5. Two of them light up 60 and 59 of
  the 334 cells at once, because the occurrences behind those cells share a
  PBDB stratigraphic bin. Any impression of a wave front is produced by the
  binning and the compression together, not by the data resolving a front.
- **A single arrival is dated to ±189 young-earth years on a 2,021-year
  axis** (§2.6), which is of the same order as §2.7's cline. The 131.8-year
  Africa→Asia and 149.8-year Asia→North America gaps survive only because they
  are leading edges over hundreds of intervals; no individual cell's place in
  the sequence is meaningful.
- **The cline is an ordering, not a rate.** §2.7's direction is stable across
  all three filter pools and its leading-edge figures for Africa and Asia are
  identical in all three, but the medians move by up to a factor of six. Nothing
  here supports a speed — a distance divided by one of those gaps would be
  arithmetic on two numbers of different reliability.
- **No migration route is shown, and none can be.** Eight species occur on two
  of the three continents, none on all three, only five of the eight run in the
  aggregate's direction, and the Bering strip is empty (§2.8). The artifact
  draws occupancy over time; it draws no arrows, no paths and no Beringian
  crossing, and it says so where a reader will look before concluding
  otherwise.

The honest claim the artifact supports is: *under the K/Pg calibration the
African, Asian and North American proboscidean record occupies years 28–2,050
after the Flood; its first African cell is occupied 131.8 years before its first
Asian one and 281.6 years before its first North American one, in that order;
and at the N/Q setting 47% of the record falls inside the Flood year instead,
where the same map means something else entirely.* The stronger claim — that
this measures a migration rate — needs the null model `fossil_series_plan.md`
§7 already flags as out of scope, and now also needs a sampling model for cell
occupancy.

---

## 8. Open questions

1. ~~The NLSSS method details~~ **Resolved: the §1.1 reading stands.** Cells are
   fixed 2° squares anchored at the equator and prime meridian, `floor(x/2)*2`.
   The paper's methods section is still unread, so §1.1's caveat stays as
   written: what this borrows is the cell definition, and the statistic is not
   NLSSS.
2. ~~Should Africa ship in the same build?~~ **Resolved: yes**, and §2 is
   measured with it in. It is a third region tag, not a separate artifact. It
   adds the clade's whole 59 → 34 Ma stem, its source area and six of the eight
   two-continent species, and it moves the K/Pg window's old end from year 160
   to year 28 after the Flood. **Europe is still open**, and is the same shape
   of question: 861 occurrences, Greece alone 185, and the Eurasian split is
   PBDB's own. I lean yes for the same reason, as a fourth tag — the format and
   the page do not care, and leaving it out makes the Africa→Asia link look
   more direct than the record is.
3. ~~Modern coordinates or PBDB paleocoordinates?~~ **Resolved: modern
   coordinates, with a disclaimer on the N/Q panel.** The reasoning, which the
   disclaimer has to carry, is below. At K/Pg the whole record is post-Flood (§2.4) and
   post-Flood continents are in essentially modern positions, so a GPlates
   rotation computed from secular ages would move the continents by an amount
   the CARD model says no time passed for. That argument fails at N/Q, where
   47% of the record is inside the Flood year — the one interval in which a
   catastrophic-plate-tectonics account *does* put large motion. Africa sharpens
   this: an Africa → Asia spread presumes a Tethyan or Arabian connection, and
   whether that connection is open is exactly what a reconstruction would
   decide. So the N/Q panel's geography is the least defensible part of the
   artifact, and the choice must be stated on the page rather than buried here.
   `pla`/`pln` are present on 3,219 of 4,375 records if we change our mind. The
   N/Q disclaimer is therefore not boilerplate: it says that the panel's
   geography is modern while 47% of its events are inside the Flood year, and
   that nothing here reconstructs where the continents were.
4. ~~`midpoint` or `maximum` default?~~ **Resolved: `midpoint`**, as
   `card.ranges` already defaults. `maximum` stays available as `--policy`; at
   N/Q it produces a many-arrivals-in-one-year spike that is purely the anchor
   tie (§2.4), which is a reason to keep it reachable and not to default to
   it.
5. ~~Does the basis filter go in the document or the build?~~ **Resolved:
   the document, as `basis_excluded: ["P"]`** — pool B, which keeps Africa's
   671 occurrences. The committed file therefore says what it contains, and
   widening or narrowing the filter is a `--rebuild` from the same snapshot
   rather than a silent change of the data's vintage. All three pools stay
   measured in §2.3 so the cost of disagreeing is visible, and
   `fetch_pbdb_occurrences.py --out` produces a variant without touching the
   checked-in file.
6. **Review gate.** `web/OPEN_ITEMS.md` §3 blocks publication of the geologic
   column on unverified ICS boundary ages; this artifact reads the same anchors
   through `presets.json` and inherits that gate. It adds two of its own: the
   138 single-occurrence cells are rows a person should sample before the page
   is shared, and the African rows need a closer look than the rest, since
   79% of them carry no coordinate basis at all.

---

## 9. Risks

| risk | mitigation |
| --- | --- |
| The artifact reads as "fossils confirm the model" when §2.4 shows the calibration *imposes* the timeline | caveat box above the map, not below; §7's honest claim quoted verbatim on the page |
| two of the 61 frames lighting up 60 and 59 cells at once look like a wave front | step through distinct instants, put the cell count on each step, hatch wide-bracket cells (§5.2) |
| The cline's gaps (131.8 yr, 149.8 yr) are of the same order as a single arrival's bracket (±189 yr) | both stated together on the page; phase C pins them before any drawing code exists |
| My filter choices drive the result, and for Africa they nearly decide whether it is in the map at all (671 occurrences or 138) | §2.3 measures all three pools; the basis filter is a recorded field, `--degrees` and `--policy` are CLI arguments, and phase C runs before the page |
| Antimeridian splitting North America from Asia | Pacific-centred frame, measured −18…298 with one 28° gap at Beringia (§5.3); fixture tests at lng 180 and in the southern hemisphere |
| A new top-level `analysis/` tree and `*.png` being gitignored repo-wide | `.gitignore` negations in phase E; `build.py --check` in CI so a stale artifact fails |
| Branching off unmerged work | §10 |
| Scope creep into fitting the model to occurrences, or into a null model | explicitly out (§1, §7) |

---

## 10. Branch

**`card.ranges` is not on `main`.** It lives on `feat/fossil-ranges`, six
commits ahead, and this plan depends on it entirely. So: branch
`feat/proboscidea-migration` **off `feat/fossil-ranges`**, and either land that
branch first or accept that this one cannot merge until it does.
`web/OPEN_ITEMS.md` §7's post-merge checklist applies on any merge of `main`
into either.
