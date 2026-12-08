# Fossil FAD/LAD series — implementation plan

Testing speciation rates against the CARD model, and the generic upload path
that makes it possible for data other than fossils.

Status: **phases A–F built** on `feat/fossil-ranges` (§6). Written 2026-12-07 against `main` at
937c036, `card` 0.1.0. Revised twice the same day: to add a clade crossing the
K/Pg (§2.7), then one that originates and dies out entirely inside the Flood
(§2.8). Their measurements changed the window, the rate bins, the range policy
and the data format. Every number below marked *(measured)* was computed in
this repo with the installed package against a live PaleobioDB pull; nothing is
taken from memory. Read `frontend_plan.md` §3 and `web/OPEN_ITEMS.md` first —
this plan assumes the Phase 5 architecture they describe.

---

## 1. Decision

Build **one generic feature with three callers**, not a Proboscidea chart.

A fossil taxon range is a labelled interval in secular age. So is a
chronostratigraphic unit. So is whatever a reader uploads. The thing worth
building is:

> a set of labelled secular-age intervals, mapped through a calibrated model
> into young-earth time, windowed to where the data actually is, and reduced to
> an origination/extinction rate per young-earth year.

Three clades ship through the upload path, not as special cases beside it.
Each stands in a different relation to the Flood at the default K/Pg preset:

| clade | rank | at K/Pg | added in |
| --- | --- | --- | --- |
| **Proboscidea** | species | entirely after the Flood | the original request |
| **Testudines** | species | on both sides of its end | §2.7 |
| **Ammonoidea** | genus | entirely inside it, but for 3 genera | §2.8 |

Proboscidea alone never exercises the in-Flood path, and would never have
shown that one axis cannot hold both halves of a record. Ammonoidea is the
case where a clade's whole history, origin to extinction, falls inside one
year. Every bundled file is loaded, when selected, by exactly the code an
upload uses, so the upload path is exercised whenever a dataset is shown
rather than only when someone drags a file in.

Three deliberate exclusions:

- **`card` learns nothing about PaleobioDB.** The fetch tool lives in
  `web/tools/` and emits the generic format, the same way `card` has no
  business knowing about the ICS chart (`bridge.py:geologic_column`).
- **`GeologicColumnChart.tsx` is not refactored.** It is ~600 lines, carries
  real tests, and its axis/marker machinery is already shared through
  `axes.ts` / `breakpoints.ts` / `format.ts`. A sibling component reuses those
  modules. Generalising the chart itself is a separate, later change.
- **No MCMC.** Fitting decay parameters *to* fossil ranges is a different
  project. This plan converts and displays; `inference.py` is untouched.

---

## 2. Evidence

### 2.1 The taxon name is a trap *(measured)*

`base_name=Proboscidea` returns **insects**. PBDB holds three homonyms:

| id | rank | group | occurrences |
| --- | --- | --- | --- |
| `txn:43230` | order | Mammalia → Proboscidea | 4,375 |
| `txn:328308` | — | Insecta → Hemiptera | 5,692 |
| `txn:103157` | — | Mammalia → Chiroptera | 0 |

The Hemiptera homonym has *more* occurrences, so a name query silently returns
it. **Every PBDB query must use `base_id=txn:43230`**, and the resolved id must
be recorded in the dataset file. A name in a config is a latent wrong answer.

This is not peculiar to Proboscidea. Of the five clades screened for §2.7, two
more have homonyms: Ammonoidea (`txn:14505`, 94,705 occurrences, against a
`txn:72298` inside Ammonitida) and Squamata (`txn:36379`, against a
`txn:77290` inside Pholidota). The fetch tool takes an id, never a name.

### 2.2 What the data actually is *(measured)*

`taxa/list.json?base_id=txn:43230&rank=species&show=app,attr,class`:

| | count |
| --- | --- |
| species-rank records | 403 |
| accepted names (no `tdf` field) | 279 |
| junior synonyms / nomina dubia — **must be dropped** | 124 |
| accepted **and** carrying FAD+LAD | **217** |

Synonyms carry *identical* dates to their senior name (`Synconolophus
serridentinoides` duplicates `Choerolophodon pentelici` exactly), so keeping
them would inflate every count by ~44% with pure duplicates.

PBDB gives **four** numbers per taxon, not two:

| field | meaning |
| --- | --- |
| `fea` | first appearance, *early* bound (oldest it could be) |
| `fla` | first appearance, *late* bound |
| `lea` | last appearance, *early* bound |
| `lla` | last appearance, *late* bound (youngest it could be) |

So `[fea, lla]` is the **maximum** extent and `[fla, lea]` the **minimum**.
Median FAD bracket width is **3.30 Myr**, max **20.46 Myr** — the dating
uncertainty is not a rounding detail, it is comparable to the ranges
themselves. No taxon has a zero-width bracket.

### 2.3 Two artifacts that will produce wrong charts if ignored *(measured)*

**`lla = 0` does not mean extant.** 13 species have a last-appearance bracket
open to the present; only **3** are flagged extant. The other 10 are extinct
taxa whose youngest occurrence sits in a bin PBDB labels *Holocene*, late bound
0:

```
Mammut americanum        lea=0.0117  lla=0
Mammuthus primigenius    lea=0.0117  lla=0
Palaeoloxodon antiquus   lea=0.129   lla=0
Elephas jolensis         lea=2.58    lla=0     <- 2.58 Myr bracket
...
```

Taken naively this makes the American mastodon a living species with a 23 Myr
range, and it pins the display window open to 0 BP. **Use `lea` as the LAD
point estimate and `ext` for extancy; never `lla` alone.**

**Ages are bin bounds, so ranges tie exactly.** Four species share a range of
"23.03 Myr" to the digit because they share stratigraphic bins. Any rate
statistic has to tolerate heavy ties, and 82 of 217 species are
single-occurrence (`noc == 1`), where FAD and LAD are the same observation.

### 2.4 The window is the real problem, and it is not the one expected *(measured)*

Masoretic / K-Pg / default Ice Age, `lambda_F=4.547e9 k_F=9.571 k_PF=0.004803`,
maximum-extent policy (FAD from `fea`, LAD from `lla`; §3.2):

| secular age | → true age |
| --- | --- |
| 59.24 Ma (oldest proboscidean FAD) | **4,376.50 BP** |
| 23.03 Ma (Oligocene–Miocene) | 4,179.77 BP |
| 5.333 Ma (Miocene–Pliocene) | 3,875.08 BP |
| 11.7 ka (Holocene base) | 2,549.43 BP |

The data occupies **4,376.5 → 0 BP: 72% of the 6,056-year timeline.** The naive
expectation — a thin sliver needing a window — is wrong.

The actual problem is the *opposite* shape. The first 36 Myr of the record
(59.24 → 23.03 Ma, most of the taxa's deep history) occupies **197 years**,
4.5% of the window, jammed against the Flood's end. The last 11.7 kyr occupies
2,549 years. **A linear true-age axis over the data extent is as unreadable as
one over the full timeline** — it just fails at the other end.

So windowing needs two independent controls, not one:

1. **extent** — full timeline / data extent / the Flood year
2. **scale** — linear, or logarithmic in *years after the Flood's end*

§2.7 adds a third: data on both sides of the Flood's end needs a split axis.

### 2.5 The obvious test statistic does not work *(measured)*

217 species, Masoretic, default Ice Age, maximum-extent policy, across all
seven post-Flood boundaries:

| boundary | oldest FAD → BP | window (yr) | FAD inside Flood | FAD on its end | species/window-yr |
| --- | --- | --- | --- | --- | --- |
| Permian–Triassic | 4,137.24 | 4,137.24 | 0/217 | 0 | 0.052 |
| Cretaceous–Paleogene | 4,376.50 | 4,376.50 | 0/217 | 0 | 0.050 |
| Paleocene–Eocene | 4,399.49 | 4,399.49 | 1/217 | 3 | 0.049 |
| Eocene–Oligocene | 4,399.71 | 4,399.71 | 16/217 | 2 | 0.049 |
| Oligocene–Miocene | 4,399.76 | 4,399.76 | 57/217 | 0 | 0.049 |
| Miocene–Pliocene | 4,399.82 | 4,399.82 | 132/217 | 15 | 0.049 |
| Neogene–Quaternary | 4,399.84 | 4,399.84 | **169/217** | 35 | 0.049 |

**Species ÷ window length is flat to two significant figures across every
calibration.** It is pinned at both ends by things the calibration cannot
move: the youngest LAD is 0 BP and the oldest FAD always lands just inside the
Flood's end, so the window is always "the post-Flood period". The same holds
across the five Ice-Age offsets (0.049–0.050), even though `k_PF` moves 5× from
0.0048 to 0.0258.

What *is* sensitive is the **distribution inside the window**:

| | K/Pg | N/Q |
| --- | --- | --- |
| FADs inside the Flood year | 0 of 217 | **169 of 217**, and 35 on its end |
| peak binned origination rate after the Flood | **0.300 /yr** (100–500 yr) | 35 /yr in year 0–1, all of them the tie on its end; 0.018 /yr (100–500 yr) without it |

*Correction (phase B).* The first draft counted 4, 147 and 204 FADs inside
the Flood at P–E, M–P and N/Q. The difference is species whose oldest
possible first appearance is the base of the very stage the preset calibrates
as the post-Flood contact, so their FAD lies exactly on the Flood's end. The
draft classed them by which side of that instant the root finder landed on:
inside at those three boundaries, outside at E–O, where 2 more sit on it.
`card.ranges` maps a secular age on a calibration anchor to it exactly and
puts a FAD there after the Flood, always (§4). These are §7's ties at the
anchor itself, and under the maximum policy they are the whole first-year
spike at N/Q.

Binned by years after the Flood's end, K/Pg:

```
    0-1   yr:   0 species    0.000 /yr
    1-10  yr:   0 species    0.000 /yr
   10-100 yr:  12 species    0.133 /yr
  100-500 yr: 120 species    0.300 /yr   <- peak
  500-1000 yr: 79 species    0.158 /yr
 1000-2000 yr:  6 species    0.006 /yr
 2000-4399 yr:  0 species    0.000 /yr
```

**Therefore the deliverable is a binned origination/extinction rate curve plus
an in-Flood fraction, not an aggregate rate.** Bins must be fixed relative to
the Flood, not as fractions of the window, or the curves are not comparable
between calibrations. §2.7 adds that they must cover the inside of the Flood
year as well, which the bins below do not. This is the single most important design
consequence in this document and it falls out of §2.4: the calibration choice
relocates the record relative to the Flood, it does not stretch it.

### 2.6 Uploads do not need the 5.8 MB download *(measured)*

I expected the opposite. A species range is a *difference* of two inverse ages,
and `generate_precomputed.py` warns that interpolating such differences puts
"double-digit percentage error on the older units" — which is why the geologic
column ships exact numbers per preset.

Measured against the shipped `masoretic-kpg-default.json` grid (2,070 points,
with the relaxation refinement windows from `OPEN_ITEMS` §4), with the
interpolator the app runs (`interpolate.ts`, log-log), on the bundled datasets
under the midpoint policy and the extant clamp. Zero-length ranges are left
out, since a relative error on them is undefined.

| | ranges | median | worst | over 1% |
| --- | --- | --- | --- | --- |
| Proboscidea, after the Flood | 112 | 0.003% | 0.22% | 0 |
| Testudines, after the Flood | 286 | <0.001% | 0.36% | 0 |
| Testudines, crossing the Flood's end | 20 | 0.001% | <0.01% | 0 |
| Testudines, inside the Flood | 64 | 0.10% | 1.38% | 3 |
| Ammonoidea, crossing the Flood's end | 3 | <0.001% | <0.01% | 0 |
| Ammonoidea, inside the Flood | 1,750 | 0.053% | 2.23% | 8 |

After the Flood the grid is far finer than the data needs. Inside it, 11 of
1,814 ranges exceed the "≈1%" the UI advertises, and all of them are short:
the ammonoid genera last a median 54 hours, and the grid's largest gap in days
10–60 is 50 hours even with 189 of its 252 in-Flood points in days 0–40.
In-Flood positions stay within 1.8 hours. For in-Flood durations, an absolute
bound in hours is the honest statement, and phase C has to measure it across
all 70 presets rather than this one.

*Phase C measured it.* Across all 70 presets the bundled datasets' in-Flood
ages are within 9.0 hours of the live model, and the middle of every in-Flood
grid segment — where an upload could land worst — within 17.4 hours, nine
days before the end of an N/Q Flood. After the Flood, positions are within
0.047%. The claim is set at 24 hours and 0.1% (§6). One preset understated
the in-Flood error tenfold, so the decision to measure them all was right;
the conclusion above stands.

*Correction.* Earlier versions of this section measured with linear
interpolation, which the app does not use. That overstated the error: 92
ammonoid durations over 1% rather than 8, and a 3.21% post-Flood outlier
(*Chelonoidis gersoni*) blamed on a thin Ice Age tail that is not thin.

So **the precomputed source can serve an uploaded dataset at first paint**,
marked `≈` like every other interpolated figure, and Pyodide is needed only for
exact figures and CSV export. This is what makes the upload feature usable; it
would be a poor feature if dropping in a CSV triggered a 5.8 MB fetch.

Consequence: **do not precompute taxon ranges into the per-preset payload.**
It would grow 70 files for numbers interpolation already gets right, and it
would make the bundled dataset take a different code path from an upload —
destroying the point of §1.

### 2.7 The second clade: Testudines *(measured)*

Five candidates with records near the K/Pg: species rank, accepted names with
all four bracket bounds, bracket midpoints, before the extant clamp of §3.2,
classified against 66 Ma:

| clade | dated species | wholly before | wholly after | crossing | families | singletons | `lla=0` but extinct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Crocodylia | 261 | 32 | 224 | 5 | 5 | 118 | 5 |
| **Testudines** | **1,055** | **327** | **709** | **19** | **47** | 558 | 9 |
| Ammonoidea | 11,502 | 11,502 | 0 | 0 | 345 | 4,114 | 0 |
| Dinosauria | 4,864 | 2,200 | 2,664 | 0 | 383 | 2,713 | 217 |
| Squamata | 1,143 | 445 | 694 | 4 | 83 | 601 | 11 |

Species are short-lived, so at species rank almost nothing *crosses* 66 Ma.
What a second clade needs is FADs on **both sides** of it. Testudines has the
best balance: a third of its record before, two thirds after, 113 living
species to exercise the extant clamp, and few `lla=0` artifacts. The others
fall short for different reasons:

- Crocodylia is too thin before the K/Pg.
- Ammonoidea never reaches past it.
- Dinosauria's post-K/Pg half is birds, which is a different story, and it
  carries 217 `lla=0` artifacts.
- Squamata covers the same ground as Testudines with 83 families instead of 47.

Across the seven boundaries (midpoint policy, extant clamp):

| boundary | FADs inside the Flood | peak post-Flood rate /yr | in-Flood FADs, days after onset (median) |
| --- | --- | --- | --- |
| Permian–Triassic | 0/1,055 | 1.758 | — |
| Cretaceous–Paleogene | 346/1,055 | 3.667 | 37–237 (120) |
| Paleocene–Eocene | 414/1,055 | 1.956 | 35–240 (115) |
| Eocene–Oligocene | 609/1,055 | 0.778 | 30–262 (93) |
| Oligocene–Miocene | 673/1,055 | 0.700 | 28–209 (81) |
| Miocene–Pliocene | 885/1,055 | 0.500 | 23–255 (69) |
| Neogene–Quaternary | 950/1,055 | 0.133 | 21–230 (63) |

§2.5 generalises, and more sharply. With the clamp, the aggregate rate is
**0.240 species per window-year at every one of the seven boundaries**, to
three figures, while the in-Flood fraction runs from 0 to 90%. Testudines adds
three things Proboscidea could not show.

**One axis cannot hold both halves.** At K/Pg the in-Flood FADs span 200 days
and the post-Flood ones 4,400 years. A linear axis puts the whole Flood year
in under a pixel, and a log-after-the-Flood axis cannot place a point before
the Flood's end at all. Two-sided data needs a split axis (§5.2).

**The Flood year has its own crush, mirrored.** Mapping days after onset to
apparent age at K/Pg:

| day | 37 | 120 | 237 | 300 | 365 |
| --- | --- | --- | --- | --- | --- |
| apparent age | 246.1 Ma | 86.4 Ma | 66.9 Ma | 66.15 Ma | 66.0 Ma |

Days 0–37 hold 541 → 246 Ma, and days 237–365 hold under 1 Myr. Testudines'
346 in-Flood FADs fall in days 30–240, so the post-Flood bins of §2.5 miss a
third of the record entirely. The bins have to cover the Flood too (§4):

```
day   0-30     0
day  30-60    10  ##
day  60-90    86  #####################
day  90-120   82  ####################
day 120-150   85  #####################
day 150-180   18  ####
day 180-210   64  ################
day 210-365    1
```

**The extant clamp is not optional, and not sufficient.** Without it the
window halves; see §3.2. With it, 20 species cross the Flood's end rather than
19. The extra row is *Lytoloma jeanesii*, a Maastrichtian sea turtle that PBDB
flags as extant, which the clamp draws through to the present. §2.8 finds the
same error among the ammonoids, and §3.2 handles both.

### 2.8 The in-Flood clade: Ammonoidea *(measured)*

`txn:14505`, not its Ammonitida homonym (§2.1). PBDB holds it at two useful
ranks:

| | species | genus |
| --- | --- | --- |
| accepted and dated | 11,502 | 2,836 |
| zero-length ranges (one PBDB bin) | **8,408 (73%)** | 1,083 (38%) |
| median secular range | 0 | 3.01 Myr |
| orders / families, excluding unplaced | 8 / 344 | 9 / 352 |
| singletons | 4,114 | 385 |
| interchange file, gzipped | 137 KB | 33 KB |
| LAD midpoint after 66 Ma | 0 | 3 |

**It ships at genus rank.** Size does not decide that, since both files are
small once gzipped. Resolution does. Ammonite zones are finer than a million
years, but PBDB dates at the bins its stage tables offer (median bracket 4.37
Myr), so nearly three quarters of ammonoid species have no measurable range at
all, and their origination and extinction would be the same instant. Genera
are the finest grain where most taxa have a range. The cost is that the curve
counts genera, not species (§7), and the file says so (§3.1).

Across the seven boundaries (midpoints; the clade is extinct, §3.2):

| boundary | FADs inside the Flood | LADs inside | layout (§4) | first FAD | last LAD |
| --- | --- | --- | --- | --- | --- |
| Permian–Triassic | 715/2,836 | 697 | split | day 28.5 | 256.5 yr after the end |
| Cretaceous–Paleogene | 2,836/2,836 | 2,833 | split | day 11.7 | 16.4 yr after the end |
| Paleocene–Eocene | 2,836/2,836 | 2,836 | **flood** | day 11.2 | day 170.3 |
| Eocene–Oligocene | 2,836/2,836 | 2,836 | **flood** | day 10.0 | day 102.2 |
| Oligocene–Miocene | 2,836/2,836 | 2,836 | **flood** | day 9.3 | day 87.0 |
| Miocene–Pliocene | 2,836/2,836 | 2,836 | **flood** | day 7.6 | day 64.4 |
| Neogene–Quaternary | 2,836/2,836 | 2,836 | **flood** | day 7.1 | day 59.0 |

Where the named extinctions land at K/Pg:

| | end-Devonian | end-Permian | end-Triassic | base Maastrichtian | K/Pg |
| --- | --- | --- | --- | --- | --- |
| secular | 358.9 Ma | 251.9 Ma | 201.4 Ma | 72.1 Ma | 66.0 Ma |
| Flood day | 18.45 | 35.80 | 47.89 | 165.99 | 365.25 (its end) |

Genera inside the Flood at K/Pg last a median **54 hours**, a tenth of them
under 10 hours, and 1,083 have no duration at all. Originations and
extinctions per day, in the bins §4 now uses:

| days after onset | 0–7 | 7–14 | 14–30 | 30–60 | 60–120 | 120–240 | 240–365 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| originations | 0 | 38 | 500 | 1,313 | 933 | 52 | 0 |
| extinctions | 0 | 21 | 454 | 1,314 | 911 | 133 | 0 |
| originations per day | 0 | 5.4 | 31.2 | **43.8** | 15.6 | 0.4 | 0 |

Five things it adds:

**The `flood` layout is real, and common.** At P-E and every younger boundary
all 2,836 genera originate and die out inside the Flood. Under N/Q, ammonoid
history from the Devonian to the Maastrichtian occupies days 7–59.

**Three rows can decide a layout.** At K/Pg, *Scaphites* (Danian LAD),
*Baculites* and *Libycoceras* (Thanetian LADs) run up to 16 years past the
Flood's end, and they alone make the layout `split`. §5.2 sizes the panels to
the data for this reason, and §7 says what those three records are worth.

**Equal-width day bins fail at the onset.** Every Paleozoic ammonoid falls in
days 12–36, so a 30-day grid would put the Devonian, Carboniferous and
Permian in a single bin. §4 switches the Flood bins to roughly doubling
widths.

**Turnover is unresolved when ranges are shorter than bins.** Origination
and extinction counts coincide bin for bin (1,313 against 1,314 in days
30–60), because a 54-hour genus starts and ends in the same bin. Their
difference means nothing here, and §5.3 says so on the panel.

**An extinct clade needs an assertion, not a flag.** PBDB marks three
ammonoids extant: the genus *Ludwigia*, whose LAD bracket is Jurassic
(170.9–168.2 Ma), the genus *Baculites*, and the species *Baculites
claviformis*. Under the extant clamp a Jurassic ammonite would be drawn
alive to the present. §3.2 adds `clade_extinct`.

---

## 3. Data format

### 3.1 The interchange file

One format, written by the fetch tool, accepted by the upload control. JSON for
the bundled dataset (comments, provenance, nesting); CSV also accepted on
upload because that is what a reader has. Phase A built it: below is the head
of the real `web/data/proboscidea-pbdb.json`, with its comment, review lists
and intervals cut short.

```json
{
  "$comment": [
    "Generated by web/tools/fetch_pbdb.py from the snapshot named in",
    "`source`. Do not edit by hand: `fetch_pbdb.py --check` fails when",
    "this file differs from what the tool builds from that snapshot."
  ],
  "schema": "card.ranges/1",
  "label": "Proboscidea",
  "rank": "species",
  "group_rank": "family",
  "clade_extinct": false,
  "unit": "Ma",
  "source": {
    "name": "The Paleobiology Database",
    "url": "https://paleobiodb.org/",
    "license": "Creative Commons CC0",
    "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "taxon_id": "txn:43230",
    "taxon_name": "Proboscidea",
    "class": "Mammalia",
    "request": "https://paleobiodb.org/data1.2/taxa/list.json?base_id=txn:43230&rank=species&show=app,class&limit=all&datainfo",
    "retrieved": "2026-12-07T20:14:50Z",
    "snapshot": "pbdb/proboscidea.snapshot.json.gz",
    "reviewed": false
  },
  "filtering": {
    "records": 403,
    "dropped": {
      "no appearance data": 62,
      "nomen dubium, species not entered": 4,
      "nomen nudum, species not entered": 1,
      "nomen vanum, species not entered": 1,
      "objective synonym of": 3,
      "subjective synonym of": 115
    },
    "kept": 217
  },
  "summary": {
    "extant": 3,
    "extinct": 211,
    "extant_unknown": 3,
    "single_occurrence": 82,
    "one_bin": 106,
    "groups": 12,
    "ungrouped": 8,
    "oldest_fad_early": 59.24,
    "youngest_lad_late": 0
  },
  "review": {
    "clade_extant_overridden": false,
    "extant_overridden": [],
    "extant_with_pre_quaternary_lad": [],
    "extinct_with_lad_open_to_present": [
      "Elephas jolensis",
      "Loxodonta atlantica"
    ],
    "duplicate_labels": [],
    "inconsistent_brackets": []
  },
  "intervals": [
    {"id": "txn:90205", "label": "Choerolophodon pentelici", "group": "Choerolophodontidae", "fad_early": 13.82, "fad_late": 11.63, "lad_early": 3.6, "lad_late": 2.58, "occurrences": 45, "extant": false}
  ]
}
```

Decisions, each with a reason:

- **`unit` is declared, not assumed.** Paleo data is natively Ma; the package
  works in years. One conversion, at the loader, recorded in the file. Accepted
  values `Ma`, `ka`, `yr`.
- **All four bracket bounds are required** where available, following §2.2.
  A point observation sets early == late. The loader derives the display range
  from an explicit policy (§3.2) rather than guessing.
- **`reviewed: false`** mirrors `ics-units.json` and `presets.json`. The UI
  shows a provisional notice while it is false — the same pattern as
  `OPEN_ITEMS` items 1 and 3, and for the same reason: no test in this repo can
  catch a wrong boundary age.
- **Unknown keys are rejected, not ignored**, per the `config.py` convention.
- **`taxon_id` is mandatory for PBDB sources**, per §2.1, and checked: the
  fetch tool confirms the id resolves to the spec's `taxon_name` in its
  `class`, so a mistyped id fails instead of fetching a homonym.
- **Every row has an `id`.** Labels are not unique: two accepted ammonoid
  genera are both *Olcostephanus*. PBDB's taxon id tells them apart, and it is
  what `--drift` compares by.
- **`filtering`, `summary` and `review` are generated, never edited.** `--check`
  recomputes them from the snapshot, so a count in the file cannot disagree
  with its rows. `review` lists what needs a person: overridden and doubtful
  extant flags (§3.2), the `lla = 0` artifact (§2.3), duplicate labels.
- **The license comes from PBDB.** Requests carry `datainfo`, so PBDB records
  its own license, CC0, in the response and the file copies it from there.
- **`rank` is recorded and shown.** The ammonoids ship as genera (§2.8), so
  their curve counts originating genera, not species. The rate panel takes its
  wording from this field, and says so when datasets of different rank are
  compared.
- **`group_rank` is the fetch tool's choice per dataset**: family for
  Proboscidea and Testudines, order for Ammonoidea, whose 352 families would
  defeat grouping. A taxon with no assignment at that rank has `group: null`,
  including the 15 ammonoid genera PBDB places directly in Ammonoidea.
- **`clade_extinct`** overrides every row's extant flag (§3.2).

### 3.2 Range policy

The loader does not pick a range; the caller does, and the UI exposes it:

| policy | FAD | LAD | meaning |
| --- | --- | --- | --- |
| `maximum` | `fad_early` | `lad_late` | longest defensible range |
| `minimum` | `fad_late` | `lad_early` | shortest defensible range |
| `midpoint` | mean of bracket | mean of bracket | the usual compromise |

The `minimum` row needs a guard the table hides. When the two brackets
overlap, `fad_late` is younger than `lad_early` and the range runs backwards.
That is the common case, not an edge one: 137 of 217 proboscideans, 814 of
1,055 turtles and 1,449 of 2,836 ammonoid genera. The shortest defensible
range there is zero, so `minimum` returns a point in the middle of the
overlap, `(fad_late + lad_early) / 2`, and under `minimum` most taxa are
points. `midpoint` and `maximum` cannot invert, because PBDB's brackets
satisfy `fad_early >= lad_early` and `fad_late >= lad_late` by construction.

Default **`midpoint`**. Whatever the policy, **an extant taxon's LAD is the
present**: 0, not any bound of its bracket. Without that clamp the midpoint
policy kills every living species. The 113 extant turtles in §2.7 have
Holocene LAD brackets whose midpoint (5.85 ka) maps to **2,349 BP**, and the
window shrinks from 4,399.9 to 2,050.5 years. The clamp keys on `extant`,
never on `lad_late == 0`, because of the converse in §2.3.

PBDB's `extant` flag is itself wrong often enough to matter, so the clamp
needs two guards:

- **`clade_extinct: true`** at dataset level marks every row extinct,
  overriding the row flags. The fetch tool sets it for Ammonoidea, whose PBDB
  rows include a "living" Jurassic genus (§2.8), and records which flags it
  overrode.
- **Rows flagged extant whose LAD bracket ends before the Quaternary**
  (`lad_late` older than 2.58 Ma) are listed for review, not corrected. That
  test cannot tell an error from a living species with an older fossil
  record. Of the 10 Testudines rows it catches, *Lytoloma jeanesii* is a
  Maastrichtian sea turtle, but *Elseya lavarackorum* was described from
  fossils before it was found alive, and *Lepidochelys kempii* is Kemp's
  ridley. Silently un-flagging them would trade one error for another. The brackets themselves are carried to the chart and
drawn as whiskers — the median bracket is 3.3 Myr, which after compression is a
visible fraction of a range, and hiding it would overstate the precision.

---

## 4. Package changes

New module **`src/card/ranges.py`**, **stdlib only** — it runs in Pyodide, so
the `models.py` / `calibrate.py` / `series.py` rule applies.

```python
@dataclass(frozen=True)
class Interval:          # input, secular years, all AGEs
    label: str
    group: str | None
    fad_early: float; fad_late: float
    lad_early: float; lad_late: float
    occurrences: int | None
    extant: bool

@dataclass(frozen=True)
class MappedInterval:    # output
    label: str
    group: str | None
    fad_secular_age: float; lad_secular_age: float
    in_range: bool                     # fad_secular_age <= max_secular_age
    fad_true_age: float | None         # BP
    lad_true_age: float | None
    fad_bracket_true: tuple | None     # the whisker, mapped
    lad_bracket_true: tuple | None
    duration_true: float | None        # young-earth years
    acceleration: float | None         # secular yr per young-earth yr

@dataclass(frozen=True)
class Window:
    layout: str                     # "post_flood" | "flood" | "split"
    flood_days: tuple | None        # (first, last) day after onset holding data
    post_flood_years: tuple | None  # (first, last) year after the Flood's end
    post_flood_scale: str           # "linear" | "log"
    clipped_old: int; clipped_young: int
    in_flood: int                   # FADs before the Flood's end

@dataclass(frozen=True)
class RateBin:
    phase: str                    # "flood" | "post_flood"
    lo: float; hi: float          # days after onset, or years after the end
    originations: int; extinctions: int
    origination_rate: float       # per day inside the Flood, per year after;
    extinction_rate: float        # never converted from one to the other
    standing_diversity: int       # intervals spanning the bin
    turnover_resolved: bool       # median range starting here outlasts the bin
```

Functions:

- `map_intervals(model, chronology, intervals, policy="midpoint")`
- `window_for(mapped, chronology, extent="data")` → `Window`. The layout is
  read off the data: `post_flood` when every FAD is after the Flood's end
  (Proboscidea at K/Pg), `flood` when every LAD is before it (Ammonoidea at
  P-E and younger), and `split` otherwise (Testudines at K/Pg; Ammonoidea at
  K/Pg, where three Paleocene genera decide it, §2.8).
- `rate_bins(mapped, chronology, flood_bins=FLOOD_BINS, post_flood_bins=POST_FLOOD_BINS)`
  → `list[RateBin]`
- `FLOOD_BINS = (0, 1, 3, 7, 14, 30, 60, 120, 240, 365.25)`: roughly doubling
  widths, in days after onset. Equal-width bins fail on the onset crush: at
  K/Pg every Paleozoic ammonoid falls in days 12–36 (§2.8), which a 30-day
  grid would put in one bin. The edges are also deliberately neutral. They do
  not follow the Flood account's days that `breakpoints.ts` marks (40, 150),
  because bins aligned to narrative events would make any count look like a
  response to them.
- `POST_FLOOD_BINS = ((0,1),(1,10),(10,100),(100,500),(500,1000),(1000,2000),(2000,None))`,
  in years after the Flood's end. Both sets are anchored to the chronology's
  Flood, which no calibration moves, so the curves are comparable across all
  70 presets (§2.5).
- `suggest_scale(mapped, chronology, panel)` → `"linear"` or `"log"`. It applies
  one test to each panel: log when more than half the panel's FADs sit in its
  oldest 10%. Proboscidea's post-Flood panel triggers it (§2.4). So does
  Ammonoidea's Flood panel at K/Pg, but only because a `split` layout's Flood
  panel runs to the break at the Flood's end: its FADs fill days 12–192 of a
  panel reaching day 365, and 50.2% sit in its oldest tenth (days 11.7–47.1).
  That is a coin's edge from the threshold, so the toggle matters more than
  the default there. In the `flood` layout from P–E down, the panel ends at
  the last LAD and the test says linear. Testudines' Flood panel is linear at
  every boundary.

Error contract follows `models.py` exactly: invalid input raises `ValueError`,
never a NaN sentinel and never a plausible number. An interval whose
`fad_secular_age` exceeds `model.max_secular_age()` is reported with
`in_range=False` — not dropped — the way `geologic_column` already does, so a
chart can say the record runs off the end of the calibration.

Also new: a PBDB-shaped **loader** that is *not* in the package.
`src/card/ranges.py` reads the generic format only. PBDB field names
(`fea`/`fla`/`lea`/`lla`/`tdf`/`noc`/`ext`) appear in exactly one place,
`web/tools/fetch_pbdb.py`.

**As built (phase B).** The sketch above held, with these additions and one
rule it did not foresee:

- **Instants on a boundary.** Fossil ranges start and end on stratigraphic bin
  boundaries, and the presets' calibration anchors *are* such boundaries, so
  data sits exactly on the Flood's onset and end: 35 proboscidean FADs at N/Q
  under the maximum policy, and 68 ammonoid LADs at K/Pg. Two rules make the
  result deterministic. A secular age within `BOUNDARY_RTOL` (1e-12, relative)
  of the onset or end maps to it exactly, where the root finder had put it a
  few 1e-12 years to one side or the other (§2.5's correction). An instant on
  a boundary then belongs to the side the range occupies: a FAD on the
  Flood's end starts a post-Flood range, and a LAD on it ends an in-Flood one,
  so the 68 ammonoid genera ending there do not make the layout `split`.
  Rate bins follow the same rule at every edge, and a zero-length range is
  one instant, both of its events counted in the bin that holds it.
- `Interval` is keyword-only (four similar floats in a row), carries `id`,
  and applies the policies itself (`range_for`). `IntervalDataset`,
  `parse_dataset` and `load_dataset` read the interchange format: unit
  converted at the loader, unknown keys rejected at both levels,
  `clade_extinct` applied on load, ids unique.
- `MappedInterval` also carries `id`, `extant` and `occurrences`. `in_range`
  describes the FAD; the LAD is still mapped when it can be, so a bar can run
  off the calibration's old end. Each bracket bound past the calibration is
  `None` on its own, and a living taxon's LAD bracket is `None`.
- `Window` adds `extent`, `true_age_span`, `flood_scale`, `visible`, and a FAD
  census (`out_of_range`, `pre_flood`, `in_flood`, `post_flood`) that sums to
  the row count under every extent. `full` is a fourth layout, one linear
  axis.
- `RateBin` adds `median_duration`; `turnover_resolved` is that median
  reaching the bin's width.
- `DAYS_PER_YEAR = 365.25`, with `days_after_onset` and `years_after_flood`.
  `breakpoints.ts` says the package never converts days to years; it now
  does, with the same constant, and phase C's live test pins it (`daysPerYear`).
- Mapping caches by secular value. Bounds are bin edges and repeat heavily,
  so the 2,836 ammonoid genera need 419 root finds rather than 17,016: about
  30 ms per mapping, window and bins in CPython, against 380 ms for the
  uncached midpoints alone (§9). In Pyodide it is 150 ms (§6, phase C).

### 4.1 Tests

Mirroring the existing suite's division of labour:

- `tests/test_ranges.py` — mapping, every range policy, the window modes, bin
  arithmetic, the error contract, and that `in_range=False` is reported rather
  than dropped.
- `tests/test_characterization.py` — **pin the §2.4, §2.5 and §2.7
  tables.** Proboscidea's oldest FAD at 4,376.50 BP, its 0 → 169/217 in-Flood
  swing (35 more on the Flood's end) and 0.300 /yr peak; Testudines' 346/1,055 in-Flood at K/Pg, its days
  30–240 spread and its flat 0.240 aggregate; and, for the §2.8 table,
  Ammonoidea's 2,833/2,836 inside the Flood at K/Pg, its `flood` layout from
  P-E down, and its per-bin counts. These are the numbers the whole feature asserts; if a model change
  moves them, re-pin in the same commit.
- `tests/test_package_structure.py` — add `card.ranges` to the no-numpy /
  no-scipy guard and to `_EXPORTS`.
- A fixture of ~10 hand-written intervals, not the bundled files: one extant,
  one flagged extant with a Jurassic LAD, one wholly inside the Flood, one
  crossing its end, one zero-length, one past `max_secular_age`; plus a
  `clade_extinct` file. The real
  dataset is exercised by the web tests.

---

## 5. Frontend

### 5.1 Model layer

`web/src/model/types.ts` gains `TaxonInterval`, `MappedInterval`, `Window`,
`RateBin` — naming rule unchanged, `*Age` is an AGE and `*Date` is a DATE.

`ModelSource` gains one method:

```ts
intervals(
  calibration: Calibration,
  dataset: IntervalDataset,
  options: { policy: RangePolicy; extent: WindowExtent },
): Promise<MappedSeries>;   // { intervals, window, bins, exact }
```

Both sources implement it:

- **`PyodideSource`** → new `bridge.py:map_intervals`, exact.
- **`PrecomputedSource`** → interpolates on the grid it already holds,
  `exact: false`, per §2.6. This is the first `PrecomputedSource` method that
  answers a question not baked into the payload, which is the architectural
  novelty of this plan and the thing to review hardest.

`supports()` is unchanged: a dataset is not part of `CalibrationRequest`, so it
does not make a request non-preset. Uploading a file must not force a Pyodide
boot.

### 5.2 `TaxonRangeChart.tsx`

A sibling of `GeologicColumnChart`, reusing `axes.ts`, `breakpoints.ts`,
`format.ts` and the existing CSS. One row per interval, bar from FAD to LAD,
whiskers for the brackets, grouped by `group`, sorted by FAD.

Reused wholesale: the right-to-left age axis, the dashed/solid/dotted marker
key, the out-of-range row treatment, the `<details>` data table, the reserved
hover-detail block.

New:

- **A split axis when the data needs one (§2.7).** Two panels share the rows:
  the Flood year in days on the left, the post-Flood period in years on the
  right, with an explicit break at the Flood's end. Rows crossing the break
  draw through it. No single scale holds Testudines at K/Pg, whose in-Flood
  FADs span 200 days and post-Flood ones 4,400 years.
- **Toggles, per §2.4**: extent (`full` / `data` / `flood`) and post-Flood
  scale (`linear` / `log`), defaulting from `window_for` and `suggest_scale`.
  For two-sided data, `data` means the split layout.
- **Colour encodes phase, not family.** Proboscidea has 13 groups and
  Testudines 47 (one of them the 68 species PBDB assigns to no family), far
  more than hue can distinguish. Family is the row label. Colour says whether
  the FAD is inside or after the Flood, which is the quantity that moves with
  the calibration.
- **Collapse to one row per `group` by default**, expanding on click. This is
  required, not optional: 1,055 Testudines rows at the geologic column's
  22 px would be 23,210 px, against 1,034 px for 47 groups. Expansion is
  capped at 100 rows, with "show more", because one ammonoid order,
  Ammonitida, holds 1,361 genera.
- **Zero length is drawn as a point, not a bar.** 1,083 ammonoid genera are
  known from one PBDB bin, so their origination and extinction are the same
  instant. The geologic column widens sub-pixel bars to 2 px, which is right
  for a short range and wrong for a zero one: a genus lasting 10 hours and one
  with no measurable duration must not look alike.
- **Panel widths in a split layout follow the data**, with a floor. At K/Pg,
  three ammonoid genera of 2,836 cross the Flood's end; an even split would
  give them half the chart.
- A **diversity-through-time** band above the rows — standing diversity per
  bin — which is where the compression reads as a result rather than a list.

### 5.3 `RatePanel.tsx`

The §2.5 statistic, stated carefully:

- the binned origination/extinction curve
- in-Flood fraction, prominently, because it is the number that moves
- **inside the Flood, counts per bin, never annualised.** Ammonoidea at K/Pg
  originates 1,313 genera in days 30–60, 43.8 a day. As a yearly rate that is
  about 16,000 genera/yr, a number that would be quoted without its
  denominator. Rates are per day inside the Flood and per year after it, and
  the panel never converts one into the other.
- **a turnover warning where ranges are shorter than bins.** Where a bin's
  `turnover_resolved` is false, origination and extinction coincide by
  construction (1,313 against 1,314 for the ammonoid genera in days 30–60),
  and the panel says so rather than drawing two curves that invite a
  comparison.
- peak binned rate, with the bin it falls in
- **the aggregate rate, shown with its insensitivity stated.** It will be the
  first thing a reader computes; saying "0.050 species/yr, and this is flat
  across all seven boundaries — it is pinned by the window's ends, not by the
  model" is more useful than omitting it and letting someone rediscover it as a
  result.

### 5.4 `DatasetUpload.tsx`

Drag-and-drop or file picker, JSON or CSV, parsed and validated **in the
browser with no network call**. Validation errors surface the package's own
prose, the way `ParameterPanel` already does. Each bundled file is loaded through the
identical path when selected (§1), Proboscidea, the default, at startup.

CSV columns, `_ma` carrying the unit the way `_age`/`_date` carry the
convention: `label,group,fad_early_ma,fad_late_ma,lad_early_ma,lad_late_ma,occurrences,extant`.
Dataset-level fields (`rank`, `group_rank`, `clade_extinct`, `source`) go in
`# key: value` header lines, the convention the CSV *download* already uses
for its provenance.

Not in this prototype: persistence, sharing, a server. An uploaded dataset
lives in page state and is gone on reload. Say so in the UI.

---

## 6. Phases

Each ends with something that runs and is reviewable.

| | work | done when |
| --- | --- | --- |
| **A** | `web/tools/fetch_pbdb.py` (taking `--rank` and `--group-rank`); `web/data/proboscidea-pbdb.json`, `testudines-pbdb.json` and `ammonoidea-pbdb.json` (genus rank, `clade_extinct`) checked in | 217, 1,055 and 2,836 intervals; `--check` passes; synonyms and §2.3 artifacts filtered with counts reported; taxon ids recorded; overridden and contradictory extant flags listed |
| **B** | `card.ranges` + tests + characterization pins | `python -m pytest` green; §2.4/§2.5 tables pinned |
| **C** | `bridge.py:map_intervals`; `ModelSource.intervals` in both sources; live test of the two sources' agreement across all 70 presets × all three datasets; Pyodide time for the ammonoid set measured | green, with the worst case recorded and the UI's accuracy claim set from it (§2.6) |
| **D** | `TaxonRangeChart`: toggles, split axis, colour by phase, point marks, capped expansion | Proboscidea renders under all 7 boundaries, Testudines splits at K/Pg, Ammonoidea takes the `flood` layout from P-E down and splits at K/Pg and P-T, and none scrolls horizontally |
| **E** | `DatasetUpload`, bundled file through the same path | a hand-written 3-row CSV renders |
| **F** | `RatePanel` | reproduces §2.5 in the browser |

A is independent of B. C depends on both. D–F are sequential.

**Phase A is built**, on `feat/fossil-ranges`. Beyond the table:

- The bundled clades are declared in `web/data/pbdb-datasets.json` by taxon id,
  with the name and class each id must resolve to.
- The raw PBDB responses are committed as gzipped snapshots beside the
  datasets (about 200 KB for all three), so `--check` is offline and
  deterministic, like `generate_precomputed.py --check`, and runs in
  `web.yml`.
- `--rebuild` re-derives the files after a conversion change without
  re-fetching, and `--drift` reports what PBDB has changed since a snapshot.
- `tests/test_fetch_pbdb.py` has 25 tests, checked by mutation. They cover the
  filters, extant handling, the homonym guard and staleness detection, run
  `--check` on the real files across the CI matrix, and pin the counts §2
  rests on.

**Phase B is built.** `src/card/ranges.py` as §4 describes, with the
additions listed there.

- `tests/test_ranges.py` has 114 tests. The window and bin rules are tested
  on rows placed by hand exactly on the edges that matter, and mapping
  through a real K/Pg calibration with the hand-written set of §4.1.
- `tests/test_characterization.py` pins §2.5, §2.7 and §2.8 over the bundled
  datasets at all seven boundaries (24 tests, under a second). Every number
  in those tables reproduced, except the corrected counts in §2.5.
- `tests/test_package_structure.py` runs load → map → window → bins with
  numpy and scipy blocked.
- Checked by mutation, 10 of 10 caught: the boundary snap, the LAD edge
  rule, the extant clamp, living taxa counted as extinctions, a LAD on the
  Flood's end leaving it, the minimum-policy guard, `clade_extinct`, unknown
  keys, the out-of-range census, and the turnover flag.
- Exported lazily from `card`, documented at `docs/api/ranges.md`, and
  described in `CLAUDE.md`.

**Phase C is built.** `bridge.py:map_intervals`, and `ModelSource.intervals`
in both sources, as §5.1 describes.

- `web/src/model/ranges.ts` ports what the precomputed source needs from
  `card.ranges`: parsing, policies, the true-age map with the boundary snap,
  the window and the rate bins. It is the first model logic in TypeScript,
  so it is held to the package exactly — see the logic test below. Only the
  inverse is interpolated.
- `ranges.test.ts` (68 unit tests) covers parsing and the rules on
  hand-placed rows, and the precomputed layouts of §2.4/§2.7/§2.8.
- `ranges.live.test.ts` (10 tests, ~30 s) asks two separate questions.
  *Logic*: fed the package's own mapped ages, do the port's window and bins
  equal Python's? Yes, exactly, for all 210 preset × dataset pairs and for
  every policy × extent at K/Pg. *Interpolation*: how far is the precomputed
  mapping from the live one? Asserted against the claim below, at the
  bundled ages and at 40,549 grid probes.
- Accuracy, worst measured against claimed (`PRECOMPUTED_RANGE_ACCURACY`):

  | | bundled data | grid probes | claimed |
  | --- | --- | --- | --- |
  | in-Flood true age | 8.96 h | 17.4 h | 24 h |
  | post-Flood true age | 0.026% | 0.047% | 0.1% |
  | post-Flood duration | 0.59% | — | not claimed |

  A post-Flood duration has no relative bound: a short range far from the
  present is a small difference of two large ages. Layouts and censuses are
  identical in both sources everywhere. Flood rate bins differ in 7 of 210
  pairs, by one to five ranges moved between adjacent bins, never more.
- Pyodide, mapping at K/Pg in Node (median of 3): Proboscidea 16 ms,
  Testudines 61 ms, Ammonoidea 150 ms, about five times CPython's 30 ms.

**Phase D is built.** `web/src/charts/TaxonRangeChart.tsx`, with its
geometry in `rangeLayout.ts`, as §5.2 describes, below the geologic column.

- Checked in the browser for both chronologies × all seven boundaries × all
  three datasets: Proboscidea renders everywhere (`post_flood` at P-T and
  K/Pg, `split` from P-E down), Testudines splits from K/Pg down, Ammonoidea
  splits at P-T and K/Pg and takes the `flood` layout from P-E down, and no
  combination scrolls horizontally.
- `rangeLayout.test.ts` (20 tests) pins the geometry on real presets: the
  Flood's-end tie (a FAD there is drawn at the start of the post-Flood panel,
  a LAD at the end of the Flood panel), clipping, monotone placement across
  the break, split widths and the 20% floor, the colour census against the
  package's, the expansion cap. `TaxonRangeChart.test.tsx` (8) renders it:
  collapse and expand by click and keyboard, "show more", points, the extent
  and scale toggles, and a hand-written three-row file with a range older
  than the calibration.
- Bundled datasets load through `web/src/model/bundledDatasets.ts`, listed
  from `pbdb-datasets.json` and emitted as hashed assets fetched on
  selection, then parsed by `parseDataset` like an upload. A minimal picker
  sits in the chart's caption; phase E adds upload beside it.

Departures from §5.2, each for a reason found while building it:

- **One scale toggle per panel**, not one for the post-Flood panel. In a
  split layout the two panels often want different scales — Ammonoidea at
  K/Pg wants log days and linear years — and a single toggle governed the
  panel that had three genera in it.
- **The ungrouped rows sort last**, whatever their first appearance. "no
  family" in Proboscidea holds the oldest FAD and sorted first, where it
  read as a family.
- **Small files open expanded.** A dataset of 40 ranges or fewer, or with a
  single group, starts expanded: a three-row upload would otherwise open as
  one opaque row.
- **The hover detail is sticky** at the bottom of the charts column, because
  an expanded Ammonitida is thousands of pixels tall and the detail block sat
  below it.
- **Range policy was not yet a control** in D; it arrived with the upload
  panel in E.

**Phase E is built.** `web/src/ui/DatasetUpload.tsx`, wired by
`FossilRanges.tsx`, as §5.4 describes. A hand-written three-row CSV dropped on
the chart renders, in the browser and in `FossilRanges.test.tsx`, which does
it end to end on the precomputed source: split at K/Pg, a point in the Flood,
a bar after it, and the third row reported as older than the calibration
reaches. No request is made and Pyodide is not started.

- **The CSV reader is in the package**, not only the browser:
  `card.ranges.csv_document` translates a CSV into the JSON document and
  `parse_csv` hands that to `parse_dataset`, so every rule stays in one
  place; `load_dataset` takes a `.csv` by its suffix. `ranges.ts` ports it
  line for line. §5.4 put CSV in the upload control alone, but the port's
  rule is that TypeScript does nothing the package does not, and `card
  ranges` in F should read what the browser reads.
- **One contract for both readers**: `tests/data/ranges_csv_cases.json`, 37
  cases (8 accepted, 29 refused), each a CSV and either the document it
  becomes or the exact error. Both suites run all of them. The parser is
  written out rather than taken from Python's `csv` module, whose handling of
  malformed quoting has no counterpart in the browser; the cases include
  unclosed quotes, a value spanning lines, a BOM, CRLF and bare-CR endings.
- The format as built: column names carry the unit (`fad_early_ma`, `_ka`,
  `_yr`, one unit for all four; a bare `fad_early` is refused, as is a
  `# unit:` line); `label` and the four bounds are required, `id`, `group`,
  `occurrences` and `extant` optional, an empty cell null. Leading
  `# key: value` lines set `label` (else the file name), `rank`,
  `group_rank`, `clade_extinct`, `source` (its name) and `source.<field>`;
  any other `#` line is a comment, kept in `$comment`, so a misspelt key is
  refused only when it looks like one. Numbers are plain decimals on both
  sides — not Python's `inf`, not JavaScript's `0x10`. Every error names the
  file line, including a row error from `parse_dataset`, whose
  `intervals[i]` is rewritten.
- **Bundled files take the upload's path** literally: fetched as text and
  read by `parseDatasetFile(name, text)`, which dispatches on the extension
  (sniffing a `{` otherwise) exactly as for a dropped file.
- The control: the dataset select, "Open a file…", and the **range policy**
  (bracket midpoints, longest, shortest), with a sentence on what the chosen
  policy does. Under it, the dataset's provenance — PBDB, retrieval date,
  licence — with the `provisional` badge §3.1 asks for while `reviewed` is
  false, or for an upload, that it was read in the page, sent nowhere, and is
  gone on reload. "Using your own data" shows the layout and offers it as a
  template file, which a test parses.
- The whole fossil section is the drop target, with an overlay while a file
  is held over it, and a file dropped just outside is stopped from replacing
  the page. One file at a time, 10 MB at most. A refused file leaves the
  previous chart up, with the error beside the controls.

Departures found while building it:

- **The chart resets rather than remounts** for a new dataset (`resetKey`).
  Keying it remounted the picker inside it, so changing the select with the
  keyboard dropped focus, and dropping a file collapsed the open format notes.
- **A mapped series travels with its dataset and calibration**, so while a
  new mapping is in flight the chart never pairs one dataset's labels, or one
  chronology, with another's ranges.
- A file with no groups no longer reads "grouped by group".

Tests: `test_ranges.py` 154 (+40), `ranges.test.ts` 111 (+43),
`DatasetUpload.test.tsx` 13, `FossilRanges.test.tsx` 8. Checked by mutation,
6 of 6 caught: remounting instead of resetting, the window drop guard, several
files accepted, a CSV not labelled by its name, an unsafe source URL linked,
and the input not cleared for a second pick (caught only after a vacuous
assertion was replaced).

**The aggregate rate, ahead of F.** Asked for directly: a "post-Flood
speciation rate" per clade, live with the model. `web/src/ui/PostFloodRates.tsx`
is §5.3's last bullet on its own — FADs after the Flood's end (the window
census, so the chart and table agree) ÷ the years from the Flood's end to the
present — for all three bundled clades at once, plus an upload. It is not
§2.5's species ÷ window-years: counting only post-Flood FADs makes it move
with the boundary, which the window version did not. Measured over every
preset and policy *(measured)*, Masoretic, midpoint:

| boundary | Proboscidea | Testudines | Ammonoidea |
| --- | --- | --- | --- |
| P-T | 217 → 0.0493 /yr | 1,055 → 0.240 /yr | 2,121 → 0.482 /yr |
| K/Pg | 217 → 0.0493 | 709 → 0.161 | 0 |
| E-O | 204 → 0.0464 | 446 → 0.101 | 0 |
| N/Q | 51 → 0.0116 | 105 → 0.0239 | 0 |

The range policy moves the count by a few percent (20% for Proboscidea at
O-M), the Septuagint divides by 5,323 years instead of 4,399, and custom
parameters move it through the live model (λ_F to 3.7e9 at N/Q: 48 → 13
proboscideans). **The Ice Age setting moves nothing**, at any preset or
policy: it rearranges ranges inside the post-Flood period without moving one
across the Flood's end. The table says so in its notes and
`PostFloodRates.test.tsx` checks it on all 70 presets × 3 policies, so the
claim cannot go stale. Its caveat is the one §7 requires — first appearances
under an assumed calibration, not a measured speciation rate; genera for
Ammonoidea — and is hidden in power-user mode (see below). The shown clade's row reads the
chart's mapping and updates with it; the others re-map once the calibration
holds still for 150 ms, which keeps a live-model slider drag from queueing
~230 ms of worker time per step. All three bundled files are now fetched at
startup (about 100 kB compressed), not on selection. F's binned curve remains
the measure that responds to the Ice Age and `k_PF`.

**Phase F is built.** `web/src/ui/RatePanel.tsx`, below the chart, as §5.3
describes, and `card ranges` writing the CSV it downloads. §2.5 reproduces in
the browser: Proboscidea at K/Pg under the maximum policy bins 0 / 0 / 12 /
120 / 79 / 6 / 0 after the Flood, peaking at 0.300 a year in years 100–500;
at N/Q, 169 of 217 first appear in the Flood and the 35 on its end make a
35-a-year first-year spike, which the panel calls a tie. §2.8 too: ammonoid
genera at K/Pg peak at 43.8 a day in days 30–60 (1,313 genera).

- **The panel.** The in-Flood fraction leads, large. Then one bar chart per
  phase, per day inside the Flood and per year after it, each on its own
  axis, never converted. First appearances are solid and last appearances
  outlined, in the phase's colour from the chart above. Where turnover is
  unresolved the extinction bar is not drawn, and the bin is marked ≈ with a
  warning saying why. Each phase's peak is stated with its bin and count. A
  nonzero count is drawn at least 1.5 px tall. The panel also notes
  interpolated counts, has a bin table, and repeats the §7 caveats, which
  power-user mode hides (see below).
- **It responds where the aggregate cannot.** Changing the Ice Age at K/Pg
  moves Proboscidea's peak from 0.300 to 0.475 to 1.60 a year (default, 1,000
  yr, 350 yr), while the table's rate stays at 0.0493.
- **One writer.** `card.ranges.to_csv(model, chronology, dataset, policy=,
  table="bins"|"ranges", constraints=, description=, generated=)` maps the
  dataset itself, so nothing upstream of the bytes can differ between
  callers. Its provenance lines are `card.series.header_lines`, now shared
  with the series file. That helper also converts an aware non-UTC timestamp
  rather than mislabelling it Z. The header adds the dataset and its source
  (text fields only: a number in `source` could come back from a browser's
  JSON round trip spelled differently), the policy, the census with the
  on-end count, the aggregate with its insensitivity stated, and the §7
  caveats. A genus or unstated rank gets its own caveat. Text cells are
  quoted when they hold `,`, `"`, a newline or `#` (pandas' `comment='#'`
  cuts unquoted ones).
- **The ranges table** gives each end of a range a phase (`out_of_range`,
  `pre_flood`, `flood`, `post_flood`) by the boundary rule. Its position goes
  in `_flood_day` or `_years_after_flood`, the other left empty.
- **`card ranges <dataset> --config <run.yaml>`** with `--policy`, `--table`,
  `-o` and `--generated`. The dataset is required (§8 Q3), JSON or CSV. It
  solves through `RunConfig.solve_exactly`, like `card series`.
- **Parity, two links.** `test_ranges.py` holds the CLI byte-identical to
  `to_csv` given the config's solve. The live suite holds the browser's
  download byte-identical to `to_csv` run in CPython on the same file, read by
  `load_dataset` rather than taken from the browser's parse. That covers all
  three clades, every policy, both tables, and an uploaded CSV read by each
  side's own parser.
- The bridge's dataset builder is shared by `map_intervals` and
  `ranges_csv`, and now carries `rank`, `group_rank`, `unit` and `source`.

Tests: `test_ranges.py` 175 (+21), `RatePanel.test.tsx` 15,
`FossilRanges.test.tsx` 15 (+2), live +6. Checked by mutation, 14 of 14
caught: a LAD on the Flood's end read as after it, a caveat removed, `#` left
unquoted, the census on the `data` extent (which fails on a dataset the
calibration cannot reach — caught only after that test was added), the CLI
naming the dataset by path or ignoring `--policy`, the bridge dropping the
rank or ignoring the table, extinctions drawn where turnover is unresolved,
in-Flood rates annualised, a tiny count drawn as nothing, the caveat hidden
from power users, the download using another policy, and the on-end note
never shown.

**Power-user mode, after F** (2026-12-08). At the author's request, power-user
mode now hides the fossil section's notes and caveats as well as its
explanation: the §7 caveats in the rate table and panel, the turnover and
Flood's-end warnings, the interpolation and out-of-view notes on the chart,
and the upload's "sent nowhere" line. This reverses the earlier rule that the
caveats survive the mode, for this section only. What stays: errors (a view
with nothing to show, a failed download, a refused file), units, the
dataset's source line with its `provisional` badge, and the panel's ≈ marks,
whose hover text says why. §7's requirement now rests on the CSV, whose header
keeps every caveat in every mode. Tests flipped or added in `RatePanel`,
`PostFloodRates`, `TaxonRangeChart` and `DatasetUpload`; 11 of 11 guards
caught by mutation.

---

## 7. What this does and does not show

The plan's output is **first appearances per young-earth year under an assumed
calibration**. It is not a measured speciation rate, and the document and UI
must both say so:

- **The compression is imposed, not inferred.** The calibration is fitted to
  three radiometric pairs (§2.5 table); the fossil ranges are then mapped
  through it. Nothing about the fossils is evidence for the decay model here.
  Fitting the model *to* the ranges is a different project (§1).
- **FAD is a sampling statistic.** 82 of 217 species are single-occurrence
  (§2.3), where origination and extinction are one observation. A rate curve
  built on those is partly a curve of collection effort.
- **Bin bounds are not dates.** §2.3's ties mean the rate curve has structure
  inherited from PBDB's stratigraphic binning, which after 5,000× compression
  can look like a biological pulse. Inside the Flood it is starker. 64 turtle
  species share one origination day (191.6) and 58 another (140.6), because
  each group shares one FAD bracket. In §2.7's histogram the days 180–210 bar
  is a single tie, and 58 of the 85 in days 120–150 are another. The worst
  case is a tie on a calibration anchor: at N/Q under the maximum policy, 35
  proboscideans whose oldest possible FAD is the base of the Quaternary all
  start on the Flood's end, a 35-per-year spike in its first year (§2.5).
- **The rows crossing the Flood's end are the least trustworthy.** The split
  axis draws them through its break, so they will draw the eye. They include
  *Toxochelys latiremis*, a Late Cretaceous sea turtle carrying a Miocene LAD
  (16.3–9.4 Ma). That is more likely a data problem than a 74-Myr species, and
  worth a spot-check before it is drawn across the break.
- **The Flood-account markers sit on the data.** `breakpoints.ts` marks days 40
  and 150, and Testudines' in-Flood FADs cluster in days 60–150. The chart
  should keep those markers visually quiet in this view, because setting them
  beside origination bars suggests a link the model does not make. The
  ammonoids make this acute. At K/Pg the end-Permian maps to day 35.80, and
  110 genera sharing an Olenekian last appearance land on day 36.65, three
  days before the "40 days" marker.
- **Three PBDB records decide a layout.** *Scaphites* carries a Danian LAD,
  *Baculites* and *Libycoceras* Thanetian ones. Danian survival of a few
  ammonite genera is reported but debated, and the Thanetian records are
  harder to credit. At K/Pg these three rows alone turn Ammonoidea from
  `flood` to `split`. The chart should show that rather than hide it, but it
  is a fact about three records, not about the clade.
- **Genera are not species.** The ammonoid curve counts originating genera.
  It is not a speciation rate even in the restricted sense above, and setting
  it beside the two species-rank curves compares different things (§3.1).
- **An origination rate of 0.3 species/yr for a 217-species order is not
  absurd on its face**, which is exactly why the caveats have to be loud: the
  number will travel further than the method.

A defensible version of the stronger claim needs a null model — ranges
resampled under the calibration's own time-warping — to ask whether the
observed clustering exceeds what the warp alone produces. That is worth doing
and is out of scope here. Flag it rather than imply this answers it.

---

## 8. Open questions

1. **Should Ammonoidea also ship at species rank?** *(The earlier versions of
   this question, a K/Pg-crossing clade and an in-Flood one, are resolved by
   §2.7 and §2.8.)* Species rank would match the other two datasets and is
   strictly inside the Flood at K/Pg. But 73% of its 11,502 species are
   zero-length, so it adds rows, not ranges. Leaning no:
   `fetch_pbdb.py --rank species` produces it for anyone who wants it.
2. **Is `midpoint` the right default range policy?** §3.2 picks it as the usual
   compromise. If the intended audience reads these as maximum extents, the
   default should be `maximum` and the plan's numbers shift.
3. **Should the bundled dataset be package data instead of `web/data/`?**
   `web/data/` follows the `ics-units.json` precedent and keeps `card`
   ignorant of PBDB. But `card ranges` (§6) would then have no default
   dataset, where `card init` has one. Leaning `web/data/` plus a `--dataset`
   argument that is required.
4. ~~PBDB reproducibility~~ **Resolved in phase A.** Each dataset is built
   from a committed snapshot of PBDB's raw responses, so `--check` reproduces
   it exactly and offline. `--drift` reports what PBDB has changed since.
   Refreshing is a deliberate re-fetch, after which §2's measurements and the
   counts pinned in `tests/test_fetch_pbdb.py` have to be redone.
5. **ICS review blocks publication either way.** `OPEN_ITEMS` §3 — the
   geologic column's boundary ages are unverified, and this feature puts fossil
   ranges beside them. Same reviewer, same pass.

---

## 9. Risks

| risk | mitigation |
| --- | --- |
| `PrecomputedSource.intervals` is the first method answering an unbaked question (§5.1); interpolation measured on one preset, where 11 of 1,814 in-Flood ranges already exceed 1% | **Done at C:** measured over all 70 presets, three datasets and every in-Flood grid segment; stated in hours (24 h claimed, 17.4 h worst) and asserted by the live suite |
| 4,108 rows × 70 presets × 2 sources is a large visual surface with no snapshot tests | group-collapsed default (§5.2); assert row counts, layouts and window bounds, not pixels |
| PBDB's `extant` flag is wrong in both directions (§3.2) | `clade_extinct` where the clade is unambiguously extinct; list contradictions for review, never auto-correct |
| Exact mapping of the ammonoid set is the heaviest live call yet: 380 ms in CPython for midpoints alone, Pyodide unmeasured | **Retired at C:** 150 ms in Pyodide with the mapping cache, in the worker, behind a precomputed first paint |
| Merging `main` into this branch | `OPEN_ITEMS` §7: after any merge, confirm `generate_precomputed.py --check` passes, web test counts have not dropped, and the app renders |
| The rate number gets quoted without §7 | caveats in `RatePanel` itself, not only in docs; the CSV header carries them too |
| Scope creep into fitting the model to fossils | explicitly out (§1, §7); it needs a null model first |

---

## 10. Branch

`feat/fossil-ranges`, off `main`. Phases A–C are package + tooling and land
first; D–F are `web/` and can be reviewed separately.
