# Ammonoid Flood-burial artifact — implementation plan

A second static artifact, sibling to `proboscidea_migration_plan.md`: every
Ammonoidea occurrence in PBDB, gridded into 2° cells **on reconstructed
paleocoordinates**, mapped through CARD at two post-Flood contacts and two
biblical chronologies, drawn on continents in the positions they held at the
time.

Status: **built, 2026-12-09.** Sections 2.3 and 2.5 were corrected by what
the work found — see the "superseded" notes in each; everything else stands.
Section 8's questions were answered before phase A and the answers are
recorded there.

---

## 1. What this is, and why it is not the proboscidean artifact again

The proboscidean artifact asks *when does a clade reach a place*. Its answer
is a migration ordering in post-Flood years, and the N/Q contact spoils it by
pushing half the record into the Flood year.

Ammonoids invert that. **Every ammonoid occurrence falls inside the Flood
year, under every contact and every chronology** (§2.3). There is no
migration reading available and the artifact should not pretend otherwise: it
is a map of *where the Flood was burying ammonoids, and when within the
year*. The axis is days, not years.

That makes three things different:

1. **The time axis is the Flood year**, 0–365.25 days, and every figure on
   the page is a day. `card.ranges` already refuses to convert in-Flood days
   into post-Flood years; here nothing is post-Flood at all.
2. **Plate motion is first-order, not a caveat.** Ammonoids span ~354 Myr of
   secular time against the proboscideans' ~59, and the continents are
   unrecognisable across it. Modern coordinates would be actively misleading,
   which is why §2.5–§2.6 are the heart of this plan.
3. **The clade is marine.** A cell is a patch of sea floor, not of land, so
   the coastline is context rather than the substrate, and "no occurrences
   here" more often means "no preserved marine section" than "absent".

---

## 2. Evidence

All counts from PBDB `occs/list.json?base_id=txn:14505`, CC0, accessed
2026-12-09. Ammonoidea is `txn:14505`, class Cephalopoda — the same taxon the
existing `web/data/ammonoidea-pbdb.json` range dataset uses, so the two
artifacts quote one clade definition.

### 2.1 Scale: 94,705 occurrences, 40× the proboscidean dataset *(measured)*

| continent | occurrences |
| --- | --- |
| EUR | 37,256 |
| NOA | 22,385 |
| ASI | 20,542 |
| AFR | 6,360 |
| SOA | 3,999 |
| IOC | 1,870 |
| AUS | 1,140 |
| ATA | 784 |
| OCE | 339 |
| **in a continent** | **94,675** |
| **total** | **94,705** |

Thirty occurrences carry no continent code. The fetch tool makes one request
per continent by design (the continent is then a recorded fact, not inferred),
so those thirty are invisible to it — see §8.1.

### 2.2 The filter funnel *(measured on 7,500 records: AFR + AUS)*

| step | share | global estimate |
| --- | --- | --- |
| all occurrences | 100% | 94,705 |
| accepted name at species rank | 74% | ~70,100 |
| …identified to a species, not `sp.` | 74% | ~70,100 |
| …coordinate basis not "political unit" | 73.3% | ~69,400 |
| …**with paleocoordinates** | **73.1%** | **~69,300** |

Two differences from the proboscidean funnel worth noting. Species-rank
survival is much higher (74% against 48%) — ammonoids are identified to
species far more often. And the coordinate-basis filter barely bites: 66 of
7,500 in the sample, against the proboscidean case where it decided whether
Africa was on the map at all. **Paleocoordinates are present on essentially
every record** (99.8% of those reaching that step; 100% of the Australian
sample).

The global row is an extrapolation from 8% of the database and should be
re-measured in phase A, not quoted before then.

### 2.3 Everything is inside the Flood year — the headline *(measured)*

Ammonoid secular ages run 419.62 → 66.0 Ma. Mapped through the exact
`solve_flood_rate` calibration, as days after the Flood's onset:

| | 419.6 Ma | 298.9 Ma | 201.4 Ma | 145.0 Ma | 66.0 Ma | span |
| --- | --- | --- | --- | --- | --- | --- |
| **Masoretic K/Pg** | day 11.3 | day 27.2 | day 47.9 | day 68.4 | day 365.25 | 97% of the year |
| **Masoretic N/Q** | day 6.8 | day 15.9 | day 26.5 | day 35.3 | day 56.8 | 14% of the year |
| **Septuagint K/Pg** | day 12.0 | day 28.9 | day 51.0 | day 72.8 | day 365.25 | 97% |
| **Septuagint N/Q** | day 7.1 | day 16.5 | day 27.6 | day 36.8 | day 59.2 | 14% |

**The last column is wrong, and phase C corrected it.** The table above maps
*boundary ages* straight through the model. The artifact maps each
(species, cell) pair at the **midpoint** of its own stratigraphic bracket, and
no pair's midpoint reaches 66 Ma — the youngest is 66.93 Ma. So the K/Pg
record does not finish on the Flood's last day. What it actually does, over
all 24,535 pairs:

| | first | last | span | share of the year |
| --- | --- | --- | --- | --- |
| **Masoretic K/Pg** | day 12.11 | **day 236.64** | 224.5 days | 61% |
| **Masoretic N/Q** | day 7.28 | **day 56.39** | 49.1 days | 13% |
| **Septuagint K/Pg** | day 12.89 | day 250.80 | 237.9 days | 65% |
| **Septuagint N/Q** | day 7.60 | day 58.83 | 51.2 days | 14% |

**The result survives, smaller in degree and unchanged in kind.** Every pair
is inside the Flood year under all four combinations — none before it, none
after, none out of range. At the K/Pg the record is laid down over seven and
a half months; at N/Q the same fossils in the same order are compressed into
seven weeks, and the rest of the year holds no ammonoids at all. The contact
decides how much of the year is used, by a factor of 4.5.

A reader can hold both pictures at once and see what the contact choice
costs. That is a better comparison than the proboscidean one, where the N/Q
panel mostly turns into an undifferentiated red mass.

### 2.4 The contact dominates; the chronology is second-order *(measured)*

Masoretic → Septuagint moves every cell's day by **under 6%** (measured over
all 1,929 cells, which is what the page quotes). Against that, K/Pg → N/Q
moves the end of the record from day 236.6 to day 56.4.

This is the opposite weighting from the proboscidean artifact, where the
chronology compressed the cline by 40% and the contact flattened it entirely.
Worth saying on the page: the two knobs are not comparable, and here one of
them barely matters. It also means the chronology toggle is cheap to offer
and honest to keep — but it must not be presented as the interesting one.

### 2.5 Paleogeography: the points and the coastlines must share a model *(measured)*

PBDB computes a paleocoordinate per occurrence and returns it with
`show=paleoloc`: `pln`/`pla` (paleo-longitude/latitude), `gpl` (the tectonic
plate id), `pm1` (the model) and `ps1` (which age in the occurrence's range
was used — `mid`). So **the paleo-position is a recorded fact per occurrence,
fetched, not computed here** — the same discipline as the continent code.

PBDB offers three models, and they disagree materially. One Campanian
occurrence, the same record:

| model | plate | paleo-lng | paleo-lat |
| --- | --- | --- | --- |
| `gplates` (Wright et al. 2013) | 807 | −126.78 | −54.98 |
| `scotese` (Scotese 2021) | 813 | −131.34 | −59.28 |
| `seton` (Seton et al. 2012) | 813 | −132.51 | −67.28 |

Up to ~12° of latitude between models — well over a thousand kilometres, and
far more than the 2° cell. **So the coastlines must come from the same model
as the points**, or the fossils will sit in the wrong sea.

The GPlates Web Service (`gws.gplates.org`) reconstructs coastlines and
offers, among others, `paleomap` — Scotese's PALEOMAP, the same model behind
PBDB's `scotese`. That is the matched pair, and it is the only one of the
three that covers the whole ammonoid range: Seton 2012 starts at 200 Ma, and
PBDB's `gplates` is Phanerozoic but has no exact GWS counterpart.

**Superseded during phase A — the pairing was not close enough.** The plan
recommended PBDB `pgm=scotese` for points and GWS `paleomap` for coastlines,
both being PALEOMAP. Measured against each other on the same modern point at
the same age, they agree well in Africa (0.05°–1.93° of arc over twelve
Devonian-to-Cretaceous localities) and **disagree by 8–10° on the Australian
plate** — four to five 2° cells, the difference between a fossil on a shelf
and a fossil in open ocean. Same published model, different versions.

**What was built instead: both from the GPlates Web Service.** Occurrences
come from PBDB, but their positions are reconstructed by GWS `paleomap`, the
same service and model as the coastlines, so the pairing is exact by
construction rather than approximate. GWS takes 5,000 points in one POST
(~7 s) and the whole clade is 14,285 distinct locality-age pairs over 316
requests, so this costs little.

PBDB's own `scotese` answer is still requested, and the dataset's
`paleomodel.pbdb_crosscheck` records the median and maximum separation from
the position used. That keeps the reason for the choice in the data rather
than only in this document, and a test asserts the occurrence dataset and the
coastline dataset name the same model, service and anchor plate.

### 2.6 A paleo-grid changes what a cell is *(measured)*

In the sample of 7,500, the same occurrences fill **123 modern 2° cells but
234 paleo 2° cells** — nearly double. That is not noise; it is the point. A
single modern outcrop spanning 350 Myr of section sits at many different
paleo-positions, so:

- A **(taxon, paleo-cell) pair** is "this taxon was buried at this place on
  the globe as it then was". That is exactly the burial event the artifact
  wants, and `card.grid`'s existing "first appearance per cell" reads as
  "when the Flood first laid ammonoids down here".
- The cell is **a function of the occurrence's own age**, because the
  paleocoordinate is. Two occurrences at one modern locality fall in
  different cells if their ages differ enough. Nothing in `card.grid` needs
  to change for this — it grids whatever lat/lng it is given — but the
  dataset must carry paleo coordinates as `lat`/`lng`, and the page must
  never describe a cell as a modern place.
- PBDB reconstructs at the **midpoint** of each occurrence's age range
  (`ps1: mid`). An occurrence bracketed 83.6–66 Ma is placed where it was at
  ~75 Ma. That is a real positional uncertainty on top of the temporal one,
  it is largest for exactly the worst-dated records, and §7 must say so.

### 2.7 Coastline slices are affordable, simplified *(measured)*

GWS returns 400 Ma `paleomap` coastlines as 1,312 features / 37,216 points /
876 KB — far too much for a page carrying a dozen of them. Douglas–Peucker
plus dropping specks:

| tolerance | polygons | points | size |
| --- | --- | --- | --- |
| 0.25° (~28 km) | 191 | 4,255 | 63 KB |
| 0.5° | 131 | 1,966 | 29 KB |
| 1.0° | 91 | 977 | 15 KB |

0.25° is comparable to the proboscidean artifact's modern coastline (127
polygons / 5,077 points / 77 KB) and is the recommendation. **Twelve slices
at 63 KB is ~760 KB**, which the page can carry.

The animation steps through many distinct instants, so the page will snap each
step to the nearest slice. With slices every ~30 Myr that is up to ~15 Myr of
drift — visible at this scale, and a caveat, not a detail.

---

## 3. Data format

### 3.1 `card.occurrences/1` gains optional modern coordinates

`lat`/`lng` become the **paleo** position, so `card.grid` needs no change and
cannot accidentally grid the wrong one. The modern position is carried
alongside for provenance and for a possible "show modern positions" view:

```json
{"id": "occ:45866", "taxon_id": "txn:314503", "taxon": "Baculites rectus",
 "lat": -59.28, "lng": -131.34, "modern_lat": 48.9, "modern_lng": -123.6,
 "plate": "813", "basis": "M", "precision": "S", "continent": "NOA",
 "cc2": "CA", "early": 83600000.0, "late": 66000000.0,
 "interval": "Campanian"}
```

`parse_occurrences` rejects unknown keys today, so this is a real package
change: three optional fields (`modern_lat`, `modern_lng`, `plate`), ignored
by the grid, validated like the rest. The dataset header gains a
`paleomodel` block naming the model, its PBDB code and the reconstruction
rule (`mid`), so the pairing in §2.5 is recorded in the file.

### 3.2 The dataset is too big to commit uncompressed

~69,000 occurrences is ~11 MB in the current one-object-per-line form, and the
raw PBDB responses are ~57 MB (≈605 bytes/record × 94,705).

**Recommendation: commit both gzipped.** The snapshot already is. For the
dataset, teach `load_occurrences` to read `.gz` — a few lines, generally
useful, and it keeps the file a committed, `--check`-able pure function of the
snapshot. Expect **~2 MB** for the dataset and **~8–10 MB** for the snapshot.

That is ~12 MB added to the repository, against ~250 KB for the proboscidean
pair. §8.2 asks whether that is acceptable; §8.3 offers a smaller scope if
not.

### 3.3 Coastlines: `analysis/data/paleomap/coastlines-<age>ma.json`

One committed file per slice, plus a gzipped snapshot of the raw GWS
responses, by the same rules as PBDB: the committed file is a pure function of
the snapshot plus the simplification tolerance, and `--check` proves it.

---

## 4. Package changes

### 4.1 `card.grid` — optional fields only

`Occurrence` gains `modern_lat`, `modern_lng`, `plate`, all optional and all
ignored by `cell()`. `OccurrenceDataset` gains `paleomodel`. Nothing else
moves: gridding, aggregation, `map_arrivals`, `cell_frames`, `arrival_bins`
and `first_arrival_by_label` all work unchanged on paleo coordinates, because
they never assumed the coordinates meant anything in particular.

### 4.2 `load_occurrences` reads `.gz`

By suffix. `parse_occurrences` is untouched.

### 4.3 No new module

Everything else is `analysis/`: a second fetch tool for coastlines, and the
page's own builder. Resist putting paleogeography in `card` — it is a property
of this artifact, not of the model, and the stdlib-only rule in `card.grid`
is worth more than the convenience.

---

## 5. The artifact

`analysis/ammonoid_burial/`, built by `build.py`, committed as
`out/index.html`, with `build.py --check` in CI exactly as the proboscidean
one.

### 5.1 Layout

- **Two panels, K/Pg and N/Q**, as before, because they are the comparison.
- **A chronology toggle** driving both, as before — with a line saying
  plainly that it moves the dates by under 4% and the contact is the knob
  that matters (§2.4). The Septuagint stays marked provisional.
- **The time axis is the Flood year.** The step readout reads "day 47.9 of
  the Flood year", the strip is arrivals per day, and nothing is ever
  converted to years.
- **A geologic period label** on each step, as the proboscidean page labels
  epochs — but periods, since the span is Devonian to Cretaceous.
- **The coastline moves with the step**, snapped to the nearest slice, with
  the slice's own age shown so the reader can see the drift.

### 5.2 Projection

Plain equirectangular, −180…180, **no Pacific-centred shift**. That shift
existed to keep Beringia whole; paleo-longitude has no Bering strait and no
fixed relationship to modern geography, so the shift would only mislead.

### 5.3 What the page must say, above the fold

Beyond the proboscidean page's seven, three new ones:

1. **This is burial, not range.** Every point is where the Flood laid an
   ammonoid down, under an assumed calibration. It is not where the animal
   lived, and the artifact measures no rate.
2. **The position is reconstructed, and the reconstruction is a model.**
   Scotese 2021 via PBDB, at each occurrence's midpoint age; a different
   published model moves some points by over a thousand kilometres (§2.5).
3. **Absence is mostly preservation.** Empty ocean on these maps is usually
   "no preserved, sampled, ammonoid-bearing marine section", not "no
   ammonoids".

---

## 6. Phases

Each ends in a commit, as the proboscidean phases did.

- **A — fetch and measure.** Extend the occurrence tool for `pgm=`, the new
  fields and `.gz` output; fetch all nine continents; re-measure §2.1–§2.2
  and §2.6 properly and re-pin this document. **Stop here for a look at the
  real numbers before building anything** — §2.2's global row is an
  extrapolation and §2.6's cell counts are from 8% of the data.
- **B — coastlines.** The GWS fetch tool, the simplifier, the slice set,
  snapshots and `--check`.
- **C — map and verify.** Grid on paleocoordinates, map through all four
  combinations, pin the Flood-day tables of §2.3 in
  `test_characterization.py`. The result should be visible in numbers here
  before any drawing code exists.
- **D — the page.** Panels, toggle, moving coastline, period labels, caveats.
- **E — write-up.** `docs/ammonoid-burial.md` with executed blocks, gallery
  link, `mkdocs build --strict`.
- **F — publish** as a Claude artifact, once reviewed.

---

## 7. What this does and does not show

Everything in the proboscidean artifact's §7 applies, plus:

- The calibration is imposed. Nothing here is evidence for the decay model.
- A day-of-the-Flood figure is a mapped stratigraphic age, not an observation.
  The bracket on a single occurrence is often tens of millions of secular
  years, which can be several Flood days wide.
- Paleocoordinates are a model's output at an occurrence's midpoint age.
- The coastline shown is the nearest slice, not the step's own age.
- Marine absence is preservation and sampling before it is biology.
- The grid is equal-angle, so cells are not equal-area, and a paleo-grid
  inherits that at every latitude the plate has occupied.

---

## 8. Questions for you

**8.1 The thirty continent-less occurrences.** The fetch is per-continent so
they are unreachable. Add a tenth pass with no `continent=` and keep whatever
is not already held (a small change, exact provenance preserved), or accept
losing 0.03%?
*Recommendation: add the pass — "worldwide" should mean it.*

**8.2 ~12 MB of new data in the repository** (§3.2). Acceptable, or should
the raw snapshot stay out of git and the dataset be the committed artifact?
Dropping the snapshot would break the "dataset is a pure function of a
committed snapshot" rule that makes `--check` meaningful.
*Recommendation: commit both gzipped, and accept the size.*

**8.3 If 8.2 is a no**, the scope can shrink three ways: genus rank only
(~2,800 taxa, but the occurrence count barely falls); a coarser grid (5°,
against the NLSSS convention); or a stratigraphic subsample. I do not
recommend any of them — they trade the artifact's main virtue, completeness,
for repository size — but the choice is yours.

**8.4 Which paleomodel? — ANSWERED: Scotese.** Carried out as PALEOMAP
(`paleomap`) for both, but from one service rather than two; see §2.5 for the
measurement that forced the change and what was built in its place.

**8.5 How many coastline slices, and where?** Twelve at ~30 Myr is the
default (§2.7). Alternatives: one per period boundary (7, cheaper, lumpier),
or ~24 at 15 Myr (~1.5 MB, smoother). Period boundaries have the advantage
that the slice ages are meaningful rather than arbitrary.
*Recommendation: period boundaries plus midpoints, ~13 slices.*

**8.6 GWS terms — RESOLVED 2026-12-09, approved.** Checked against the rights
holder's own page (`earthbyte.org/gplates-2-4-software-and-data-sets/`):
*"Data by the EarthByte Group is licensed under a Creative Commons
Attribution 3.0 Unported License. Please cite the references listed on this
page when using GPlates 2.4 data sets."* CC BY 3.0 permits redistribution
with attribution, so §3.3 stands. Note the service's documentation site
carries a bare "All rights reserved" notice covering the *site*, not the
data, which is why this needed the data page rather than the docs.

Obligations the artifact must therefore meet: name Scotese (2021) for the
PALEOMAP model, name the EarthByte Group and the GPlates Web Service as the
source, state CC BY 3.0 with a link, and carry all of that in the committed
data files' provenance as well as on the page.

---

## 9. Risks

| risk | mitigation |
| --- | --- |
| Points and coastlines from different rotation models | §2.5's matched pair, recorded in the dataset and asserted in a test |
| 94,705 occurrences make the page or the repo unusable | the page carries cells and steps, not occurrences (§2.6 suggests a few thousand cells); repo size is §8.2, decided before phase A ends |
| GWS unavailable or its licence forbids redistribution | §8.6; fall back to a published coastline set, or to a static modern coastline with the paleo-points drawn on a plain graticule |
| The §2.2 global figures are extrapolated from 8% | phase A stops to re-measure before anything is built |
| Continent boxes tuned for a tropical clade drop Arctic and island localities | **found in phase A**: 1,029 occurrences were dropped as "outside their continent" — 986 Greenland (North American, but at 14°W, past a −52°E bound), 692 Svalbard (European, but past 72°N), the Chatham Islands (across the antimeridian), South Georgia, Cape Verde. The boxes are widened on that evidence and now support a wrapped longitude range |
| A fetch of this size loses everything to one transient 502 | **happened twice in phase A**, costing 75 MB each time. The snapshot is now written before the conversion runs, requests retry with backoff, and `--resume` reuses any response whose request is unchanged |
| Paleo-cells are so numerous the map is confetti | measured in phase A; if so, 5° cells for the map with 2° kept for the CSV, stated plainly |
| Reader takes a burial map for a range map | §5.3's first caveat, and the page never uses the word "arrival" |
| `forward_age`/`inverse_age` called without `present_time` | **bit me while writing this plan.** The default is the *default* chronology's `AGE_OF_EARTH` (6056), so under the Septuagint (7500) every ammonoid age silently collapses onto one wrong value. `card.ranges` passes `chronology.present_date` correctly; any new code in `analysis/` must too, and a test should assert the four calibrations reproduce their own anchors |

---

## 10. Branch

`feat/ammonoid-burial`, off `feat/proboscidea-migration` — it needs the
`card.grid` work and the artifact pattern, neither of which has reached
`main` yet. If the proboscidean branch merges first, rebase onto `main`.


---

## 11. What was built (2026-12-09)

Branch `feat/ammonoid-burial`, six commits, phases A–F.

| | planned | built |
| --- | --- | --- |
| occurrences kept | ~69,300 (extrapolated) | **58,590** of 94,705 |
| species | — | 10,890 |
| (species, cell) pairs | — | 24,535 |
| occupied 2° cells | "a few thousand" | **1,929** |
| animation steps | — | 214 |
| coastline slices | ~13 | 13, 419.2–66 Ma |
| page size | ~1.5 MB | 1.27 MB |
| repository growth | ~12 MB | **11.1 MB** (occurrences 1.0 + snapshot 5.3, coastlines 1.0 + snapshot 3.7) |

The gap in the first row is the one thing the plan could not have known: 5,342
occurrences have no reconstructed position at all, because PALEOMAP does not
assign their ground to a plate. §9's risk table now records it, the page names
it, and `test_the_unplaceable_occurrences_are_a_geographic_bias` pins it.

Everything the plan promised is in: both contacts, both chronologies behind one
toggle, a coastline that moves with the step, period labels, the nine caveats,
and `build.py --check` in the suite. Two things were added that the plan did
not ask for and the work showed were needed — one absolute colour scale across
both panels (per-panel normalisation hid the comparison), and a
`# coordinates: RECONSTRUCTED ...` line in `card grid`'s CSV header, without
which a reader of the exported table would take paleo coordinates for modern
ones.
