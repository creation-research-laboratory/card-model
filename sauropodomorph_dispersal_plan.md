# Sauropodomorph dispersal artifact — implementation plan

A third static artifact, sibling to `proboscidea_migration_plan.md` and
`ammonoidea_burial_plan.md`: every terrestrial Sauropodomorpha occurrence in
PBDB, gridded into 2° cells on reconstructed paleocoordinates, mapped through
CARD at two post-Flood contacts and two chronologies.

It asks one question the first two could not: **does a continent-to-continent
pattern emerge inside the Flood year itself?**

Status: **built, 2026-12-09**, as Option A of §7. Every figure in §2 survived
the real fetch unchanged. Two things the plan did not anticipate are recorded
in §8.

---

## 1. Why this clade

You asked for a terrestrial clade both contacts place inside the Flood, well
enough sampled to rule out sampling bias. Of seven candidates measured (§2.1),
sauropodomorphs are the only one whose geography is not dominated by one
continent.

They also clear the binding constraint with margin. Both contacts agree on
in-Flood only between **66 Ma and 541 Ma**, and the K/Pg contact is the
binding edge. The youngest sauropodomorph midpoint is **69.1 Ma**, so nothing
in the record lands near it — no age filter is doing load-bearing work, unlike
the dinosaur set, where 648 modern birds arrive dated to 0 Ma because PBDB's
`^Aves` does not exclude Galliformes.

---

## 2. Evidence

PBDB `occs/list.json?base_name=Sauropodomorpha&envtype=terrestrial`, CC0,
accessed 2026-12-09.

### 2.1 Why not the others *(measured, genus resolution, terrestrial, ≥66 Ma)*

| clade | occurrences | continents ≥50 | top-continent share |
| --- | --- | --- | --- |
| non-avian dinosaurs | 8,706 | 7 | 50% |
| assemblage of 8 clades | 14,565 | 7 | 54% |
| non-avian theropods | 3,759 | 6 | 54% |
| ornithischians | 2,981 | 5 | 58% |
| turtles | 1,155 | 4 | 54% |
| crocodyliforms | 907 | 5 | 42% |
| **sauropodomorphs** | **1,660** | **5** | **30%** |

The assemblage is the trap: it is the largest and the *most* biased, because
mammaliaforms, turtles and choristoderes are overwhelmingly North American.
Volume and evenness pull opposite ways, and this artifact needs evenness.

### 2.2 The funnel *(measured)*

3,546 terrestrial occurrences in. At genus rank:

| step | kept |
| --- | --- |
| terrestrial occurrences | 3,546 |
| accepted name at genus rank or finer, identified | 1,659 |
| …coordinate basis not "political unit" | 1,635 |
| …midpoint ≥ 66 Ma | 1,635 *(nothing lost)* |
| …**placed by the GPlates Web Service** | **1,616 (98.8%)** |

Only **19** cannot be reconstructed, all Romanian — the Hațeg Basin, a
Tethyan terrane. The same problem cost the ammonoid artifact 9% of its record
and most of southern Europe; here it costs 1.2%.

**Rank: genus, not species.** Species rank keeps 998 (28%) against 1,635
(46%), and loses a third of the cells. Most sauropodomorph species are
monotypic genera, so the biological cost is small and the sampling cost is
large. `card.grid` already carries `rank` on the dataset, and the page will
say "genus" wherever it says what a point is.

### 2.3 What the dataset becomes *(measured)*

| | |
| --- | --- |
| occurrences | 1,616 |
| genera | 509 |
| occupied 2° **paleo** cells | **340** |
| (genus, paleo cell) pairs | **877** |
| distinct midpoint ages | 106 |
| secular span | 242.0 – 69.1 Ma |
| by continent | NOA 486, ASI 437, EUR 270, SOA 204, AFR 193, AUS 18, IOC 7, ATA 1 |

**This is the smallest of the three artifacts** — 340 cells against the
proboscidean 513 and the ammonoid 1,929. The map will be sparse, and §7 says
so rather than letting a reader mistake sparseness for absence.

### 2.4 Everything is inside the Flood year *(measured)*

All 877 pairs, under all four chronology × contact combinations:

| | first | last | span |
| --- | --- | --- | --- |
| **Masoretic K/Pg** | day 37.88 | day 191.62 | 153.7 days |
| **Masoretic N/Q** | day 21.51 | day 55.51 | 34.0 days |
| **Septuagint K/Pg** | day 40.32 | day 203.63 | 163.3 days |
| **Septuagint N/Q** | day 22.44 | day 57.91 | 35.5 days |

So the contact still decides how much of the year is used — five months
against five weeks — and the chronology still moves it by a few per cent.
That much reproduces the ammonoid result on land.

### 2.5 The dispersal question, previewed — and this is the finding *(measured)*

First burial day per continent, Masoretic K/Pg, with cell counts:

```
AFR  37.9 (n=107)   EUR  37.9 (n=137)   SOA  37.9 (n=159)
NOA  40.1 (n=210)   ASI  43.9 (n=247)
AUS  43.9 (n=10)    ATA  50.7 (n=1)     IOC  59.2 (n=6)
```

Among the five continents with 20 or more cells the leading edges span
**5.97 days**. The median pair's dating bracket is **5.49 days**.

**The signal and the noise are the same size.** Under N/Q it is 2.99 days
against 2.14 — the same ratio, as it must be, since both scale with the
contact.

Three things follow, and they are the artifact's real content:

1. **Africa, Europe and South America are tied, exactly.** All three enter at
   day 37.9 because their earliest pairs share one PBDB stratigraphic bin.
   That is what a record looks like when every continent's section *starts at
   the same stratigraphic level* — which is what a burial-order reading
   predicts and a migration reading does not.
2. **Asia is 6 days late and has the most cells.** Later arrival with more
   sampling is the opposite of what a sampling artifact produces, so this one
   difference is worth something. It is also one continent out of five, and
   it is a six-day difference with a five-and-a-half-day error bar.
3. **Nothing here will support a migration claim**, and the page should not
   be built to look as though it might.

### 2.6 The continents are joined for most of the window *(measured)*

Separation of continental centroids under PALEOMAP, in km:

| age | AFR–SOA | AFR–IOC | AFR–NOA |
| --- | --- | --- | --- |
| 230 Ma | 3,435 | 3,482 | 6,240 |
| 200 Ma | 3,435 | 3,519 | 6,266 |
| 150 Ma | 3,435 | 3,995 | 7,644 |
| 100 Ma | 4,631 | 4,622 | 9,552 |
| 70 Ma | 6,236 | 5,340 | 10,614 |
| today | 8,993 | 6,642 | 12,357 |

Africa and South America are a fixed 3,435 km apart from 230 Ma to 150 Ma —
that is not a distance across ocean, it is a distance across Pangaea. For
roughly the first two-thirds of the sauropodomorph record there is **one
landmass**, and "continent-to-continent" names regions of it.

This is not a defect in the test, it is the test. A dispersal reading predicts
the pattern should track when land connections existed. A burial-order reading
predicts it should not. The page can put the two side by side and let the
reader see which the data looks like.

---

## 3. What is new, and what is not

Almost nothing is new. `card.grid`, `card.ranges`, the PBDB occurrence fetch
tool with `paleomodel`/`include_unplaced`/`compress`, the GWS reconstruction
pass, the coastline tool and the artifact pattern are all in place from the
ammonoid work.

**New in the fetch tool** — two spec keys, both small and both general:

- `envtype` — passed to PBDB. Without it a "terrestrial" clade still collects
  marine-hosted occurrences (sauropods wash out to sea; 3,546 of 4,193 are
  terrestrial). Recorded in the dataset's `filtering` block.
- `min_age_ma` — a floor on the occurrence midpoint, so a dataset can state
  the window it claims rather than relying on the clade to end where its
  taxonomy says it does. For sauropodomorphs it removes nothing; it is there
  because the dinosaur set showed what happens without it.

**New coastline slices.** The committed set runs 419.2–66 Ma for ammonoids
and already covers 242–69 Ma, so **no new fetch is needed**. The eight slices
in range (226.65 through 66) are what this artifact will use.

**Nothing new in `card`.** If the build wants something the package does not
offer, that is a signal the artifact is reaching, and I would rather raise it
than add to `card.grid`.

---

## 4. The artifact

`analysis/sauropodomorph_dispersal/`, `build.py`, committed
`out/index.html` + `out/data.json`, `--check` in the suite. Two panels (K/Pg,
N/Q), chronology toggle, coastline moving with the step, period labels — the
ammonoid page's structure.

### 4.1 One new element: the signal-to-noise panel

The ammonoid page reports a median bracket in a caveat. Here the bracket *is*
the result, so it goes on the face of the page: for each contact, the
leading-edge spread across well-sampled continents drawn against the median
pair bracket, as two bars on one scale.

A reader should be able to see in one glance that the bars are the same
length, and the page should say what that means in a sentence: **the order the
continents enter is not resolved by the data that produced it.**

### 4.2 What the page must not do

- Not animate in a way that implies a front sweeping across the map. The
  honest animation shows cells appearing roughly together, because they do.
- Not report the 22-day figure that includes Antarctica (n=1) and the Indian
  Ocean region (n=6). Leading edges from single-digit samples are noise with a
  number attached; the page shows them greyed and excluded from the spread.
- Not call it "migration". The clade's occurrences are burials, and what is
  being compared is the order in which places begin to receive them.

---

## 5. Phases

- **A — fetch.** `envtype` and `min_age_ma` in the tool, the spec entry, the
  fetch, re-measure §2.2–§2.3, re-pin this document.
- **B — map and verify.** All four calibrations, §2.4 and §2.5 pinned in
  `test_characterization.py` before any drawing code exists.
- **C — the page.** Panels, toggle, moving coastline, the signal-to-noise
  panel, the caveats.
- **D — write-up.** `docs/sauropodomorph-dispersal.md` with executed blocks,
  gallery, nav, `mkdocs build --strict`.
- **E — publish**, once reviewed.

No phase here needs a stop for re-measurement the way the ammonoid plan did:
§2 is measured on the real data at the real rank, not extrapolated.

---

## 6. What this does and does not show

Everything in the ammonoid artifact's §7 applies, plus:

- The calibration is imposed. Nothing here is evidence for the decay model.
- **The continents are one landmass for most of the window** (§2.6).
- **The leading-edge spread is the size of the dating uncertainty** (§2.5).
- 340 cells over eight continents is a sparse map; empty ground usually means
  no sampled terrestrial section, not no animals.
- Sauropodomorph occurrences are where carcasses were buried, which for a
  Flood model is where they came to rest, not where they lived.
- The grid is equal-angle, so cells are not equal-area.

---

## 7. The question worth settling before I build

**This artifact will most likely show that no continent-to-continent pattern
is resolvable.** §2.5 is not a risk of that outcome, it is a measurement of
it: a 5.97-day spread against a 5.49-day bracket, with three of the five
well-sampled continents tied exactly.

That is a legitimate and useful result — it is the kind of thing a model
should be able to fail at, and it says something real about what the fossil
record can and cannot support. But it is a different artifact from the one
"test whether a migration pattern emerges" might have had in mind, and it
should be built deliberately:

**Option A — build it as a null result.** The page's headline is the
signal-to-noise panel, the maps illustrate why, and the honest conclusion is
that the record's base is everywhere the same stratigraphic level. I
recommend this.

**Option B — widen to non-avian dinosaurs** and accept 50% North America, for
four times the data. The spread-to-bracket ratio there is *worse* (4 days
against 14), so this buys resolution on the map and loses it on the question.

**Option C — drop the dispersal framing** and build the same terrestrial
burial map the ammonoid page is for the sea, with dispersal as one caveat
among many.

My recommendation is **A**. It answers the question you actually asked, and a
null result that is measured and shown is worth more than a pattern that is
drawn and hedged.


---

## 8. What the build added, and one thing it backed out

**Only the coastline slices the record reaches are shipped.** The committed
set runs 419.2–66 Ma for the ammonoid artifact; this clade starts at 247 Ma,
so six of the thirteen slices were never drawn and were close to half the
payload. Shipping seven, with step indices remapped, took `data.json` from
893 KB to 577 KB.

**The signal-to-noise comparison first measured its halves on different
populations.** A region's leading edge is the earliest of its (taxon, cell)
*pairs*, but the bracket was taken over the 340 *cells* the map draws, so the
page quoted 5.91 days where §2.5 and `test_characterization.py` say 5.49.
Both are now the pairs', and a test asserts it.

**Added after review: tracks and nests marked as exposure evidence.** The
distinction came back, for a reason I had not had. A trackway records an
animal walking on a surface and a nest records eggs laid on one, so both
require that surface to have been exposed above water; a bone does not. That
makes 214 trackway and 198 eggshell occurrences, touching 129 of the 340
cells, evidence about *water level* rather than about taxonomy — which is
what the artifact is for.

**And the mark is an event, not a state.** A trackway dates one moment and
says nothing about the next, so a cell is marked at the step its evidence
sits on and nowhere else, and can be marked at one step and ordinary at the
following one. The marks are shared across panels (`stepMarks`) rather than
stored as a day per cell, so persisting them is not expressible.

**What was backed out first, and why the second attempt is different.** PBDB flags
ichnotaxa and form taxa, and the clade's 1,635 occurrences are 1,204 body
fossils, 214 trackways and 198 form taxa, mostly eggshell. Measured
separately they give different orderings — tracks spread the leading edges
over 9.4 days against the bones' 6.0 — which looked like a finding worth
building on.

That was the wrong reason. For a *presence* question — which is what the
dispersal test rests on — any evidence that a taxon was in a cell is evidence
that it was in that cell; a footprint, an egg and a bone say the same thing.
Splitting them on those grounds is qualitative categorisation, and it was
rightly rejected. The field came back only once there was a physical
inference attached to it, and `record_kind` is opt-in so the marine and
proboscidean datasets, where no such inference exists, keep their committed
bytes.
