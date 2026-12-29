# Open items — CARD web front end

Things known to be unresolved, with enough context to act on them without the
conversation that produced them. Kept in `web/` so it travels with the subtree
if this ever splits into its own repository.

Ordered by what would block publication first.

---

## 1. The Septuagint chronology is provisional

**Status:** blocks publication. Flagged in the data, surfaced in the UI.

`web/presets/presets.json` declares two chronologies, and they are **not on the
same footing**:

| | Masoretic | Septuagint |
| --- | --- | --- |
| `age_of_earth` | 6056 | **7500 — placeholder** |
| `flood_start_date` | 1656 | 2176 |
| Flood AGE | 4400 BP | 5324 BP *(the author's figure)* |
| `ice_age_end_date` | 3500 → 2556 BP | 3300 → 4200 BP |
| `provisional` | `false` | `true` |

The Masoretic entry is the package default (`card.chronology.DEFAULT_CHRONOLOGY`)
and is sound. For the Septuagint, only the Flood's AGE comes from the author's
presentation; `age_of_earth` was invented to make the arithmetic work, and the
Ice Age date is the author's stated AGE taken at face value rather than derived
the way Masoretic's is.

**To close:** get `age_of_earth`, `flood_start_date`, `flood_end_date` and
`ice_age_end_date` for the Septuagint from Rick, with a citation to display, then
set `provisional: false`. The UI already renders a warning notice while the flag
is true, so nothing else needs changing.

**Since 2026-12-28 the paper publishes this placeholder.**
`docs/paper/CARD_model.qmd` builds its Example 2 figure from
`Chronology(age_of_earth=7500.0, flood_start_date=2176.0, flood_end_date=2177.0,
ice_age_end_date=3300.0)` — character for character the entry below, invented
`age_of_earth` included. Either Rick adopted it or the placeholder propagated
into print unexamined, and the two readings call for opposite actions. **Ask
which before touching the value**, because changing it now moves a published
figure.

**Watch out for:** the DATE/AGE trap. `ice_age_end_date` counts years *after*
Creation. The author's presentation quotes "3,500 years before present" for the
Masoretic Ice Age; the package stores `3500` as a DATE, giving **2556 BP**.
Same numeral, opposite convention. The paper now states the DATE reading as the
package default (§IV.A) and titles §V.A for it — but that is this repository
quoted back, not an independent confirmation: see item 4 for the dates.

---

## 2. The package's run config is out of step with the paper

**Status:** open, but on the *package* side. The app was fixed 2026-12-28.

Three different Ice Age secular ages were in the repo at once:

| | pre-Flood contact | Ice Age end |
| --- | --- | --- |
| `docs/paper/CARD_model.qmd` | 541 Ma | **11.7 ka** |
| `web/presets/presets.json` | 541 Ma | ~~12 ka~~ → **11.7 ka** |
| `src/card/data/flood_only.yaml` | **540 Ma** | **11.5 kyr** |

The app's 12 ka came from the author's presentation notes and predates the
paper. It mattered because the paper **names the app as where its examples
live** — "available in the CARDulator web app", §V.A and §V.B — while the app
calibrated on a different anchor and so missed the paper's own published
figures:

| | paper states | app at 12 ka | app at 11.7 ka |
| --- | --- | --- | --- |
| Ex. 1, λ within 1% of background | 3600 yr, **A.D. 1210** | 3596 yr, A.D. 1222 | 3584 yr, **A.D. 1210** |
| Ex. 2, λ within 1% of background | 2710 yr, **585 B.C.** | 2730 yr, 568 B.C. | 2713 yr, **585 B.C.** |

`presets.json` now carries 11.7 ka and both reproduce. What is left is the run
config and the docs built on it, which still ship 540 Ma / 11.5 kyr — so
`card`'s own documented numbers are the ones that no longer match the paper.

**To close:** ask whether `flood_only.yaml` should move to 541 Ma / 11.7 ka. It
is a one-line edit, but `tests/test_docs.py` executes every number printed in
`docs/`, so the tutorials re-pin in the same commit. Not the web app's call.

---

## 3. ICS unit boundaries are unverified

**Status:** blocks publication. Flagged in the data and shown in the UI.

`web/data/ics-units.json` carries 14 chronostratigraphic units, and the
generated payload records `ics: {version: "v2023/09", url:
"https://stratigraphy.org/chart", reviewed: false}`. The boundary ages were
entered from memory, **not transcribed from the published chart**.

**To close:** check each `base_secular_age` against the ICS chart at the recorded
version, then set `reviewed: true`. The geologic-column chart reads that flag and
labels itself provisional while it is false.

This is the same class of problem as item 1: no test in this repo can catch a
wrong boundary age, because the tests only check that the model computes
correctly on whatever it is handed.

---

## 4. Where the Masoretic Ice Age date came from

**Status:** open, and the most likely thing in this file to be actually wrong.
Blocks publication of any Masoretic figure.

The Ice Age selector offers five intervals after the Flood:

| 350 | 500 | 700 | 1,000 | 1,843 / 1,123 *(chronology default)* |
| --- | --- | --- | --- | --- |

The first four were chosen to span the creationist literature, where the Ice
Age is over within roughly a millennium of the Flood. The fifth is each
chronology's own date, and for Masoretic it is **1,843 years** — far outside
that range.

**The paper prints the late one, but the record says it came from here.**
Reading the paper alone, §V.A is titled "Ice Age ends at 2556 YBP" and §III.D
hand-writes an example ending 560 B.C. Reading the history, the influence runs
the other way:

| date | what happened |
| --- | --- |
| 2026-07-31 | `deddf62`, "formalize YE chronology information", makes `ice_age_end_date` a DATE. The Masoretic Ice Age moves 3500 BP → 2556 BP. A refactor; its message says nothing about chronology. |
| ← 2026-12-14 | every example in the paper still ends the Ice Age at **4200 YBP**, in all three, whatever the chronology. |
| 2026-12-14 | `2a08c6e` rewrites them. Example 1 is headed **"Masoretic chronology … Ice Age ends at 1123 years after the Flood"** — the *Septuagint* offset, in a phrase the paper uses nowhere else and that exists as the label of an option in this app. |
| 2026-12-26 | `b865a16`, "initial update after Claude review", replaces the round B.C. dates with the exact values this app emits: 4400 / 4399 / 2556 and 5324 / 5323 / 4200, and 12 ka → 11.7 ka. |
| 2026-12-28 | `96d4c28` hardens §II.C's "could require" to "would require". |

So 2556 YBP reached the manuscript from the software, five months after a
refactor put it there, and a crossed offset came with it. **The author has
since asked where the Ice Age dates came from, which is what started this.**
Treat nothing in the paper as independent confirmation of them.

**And §II.C does not actually license 1,843 years.** Its claim is about when
λ returns to background — "extended all the way to the historic period (~1000
B.C.)" — not about when the Ice Age ended. Those are different events, and the
numbers do not line up either way: the calibration has the Ice Age ending 531
B.C. and λ within 1% of background in A.D. 1210, both later than the bound the
prose argues for. A long relaxation tail is a real consequence of the model; an
Ice Age ending in the Persian period is not the same claim.

**Worth knowing:** the author's own earliest numbers were the conventional
ones. `tests/test_characterization.py` at `08c2bc0` records two pins taken from
his `todo.md` of 2026-07-11 — `(5324, 4200)` and `(4374, 3500)` YBP, which are
**1,124** and **874** years after the Flood. `solve_flood_only` still
reproduces both λ_F and k to fourteen significant figures. The Septuagint pair
was stored as a converted AGE and survived the refactor, which is why 1,123 is
still his original figure; only the Masoretic one moved.

**To close:** ask Rick which interval he intends for the Masoretic chronology,
showing him the 2026-07-11 pins and the DATE/AGE flip. Three outcomes, and they
are not a UI question until he answers:

* He wants 874 years (3500 BP, his original). `ice_age_end_date` becomes 2556
  and every Masoretic figure in the app **and the paper** moves — k_PF roughly
  doubles, 0.00482 → 0.00996.
* He wants the late reading after all. Then the app adds a sentence saying so,
  in his words, and §II.C needs to argue for the Ice Age date rather than for
  the relaxation tail.
* He wants the Ice Age end to stop being a chronology field at all, and to be
  chosen per run like the offsets already are. Arguably the honest structure,
  since it is a calibration input and not a genealogical date.

**Do not resolve this by reading the paper.** That is the loop this item exists
to record.

---
## 5. The grid refinement window — fixed, and now load-bearing

**Status:** closed. Kept for the measurement history.

`_relaxation_span()` in `web/tools/generate_precomputed.py` used to size the age
grid's log-spaced refinement window from **`k_F` alone**. With two relaxation
rates three orders of magnitude apart that covered the fast in-Flood drop and
missed the millennia-long post-Flood tail, and the precomputed layer's worst
interpolation error sat at **0.77% forward / 0.86% inverse**.

That was tolerable while the presets were four curves of similar shape. Adding
the Ice Age offsets made it not: a 350-year offset forces `k_PF` an order of
magnitude above the default, so the tail to resolve is shorter and steeper, and
the worst error reached **4.2%** against a UI that promises about 1%. The live
suite caught it rather than a reader.

The window is now sized from both rates, taking whichever needs the wider one.
Worst forward error across all 70 presets is **0.98%** (at `septuagint:pt:y700`),
so the "≈1%" the UI advertises still holds — but with less headroom than
before. Another dimension of presets should be accompanied by re-measuring it.

---

## 6. The Phase 2 boot stall was never explained

**Status:** open, not reproduced since.

During the Phase 2 spike, roughly half of repeated page loads in one long-lived
browser process hung inside `loadPyodide` — after the wasm had fully downloaded
(server logs confirm), promise neither resolving nor rejecting, no console error,
main-thread heap at 1.2 MB on a 32 GB machine. Headless Node ran 6/6 with the
identical sequence.

Phase 4 re-tested it: **4 load-and-boot cycles, no stall**, times 3.1 / 11.4 /
16.1 / 13.6 s — high variance on a loaded machine but not a monotonic climb.
`worker.terminate()` on `pagehide` is in place and was not sufficient on its own
when it did occur.

Four cycles is a small sample and the original failure needed repeated loads to
appear. Phase 5 makes boots far more frequent (a slider is the gesture that
triggers one), so it is worth watching there. If it recurs with real users it is
a go/no-go issue, and the fallback ladder is in `../frontend_plan.md` §14.

---

## 7. Untested on real low-end hardware

**Status:** open.

Pyodide holds ~50–100 MB resident. Every measurement so far is a desktop browser
or headless Node; the throttling used in Phase 2 models bandwidth but not a
slower CPU or a tighter memory ceiling. "Mid-range phone", from the original
Phase 2 brief, remains genuinely unmeasured.

---

## 8. Housekeeping

- **`experiment/two-part-flood-decay`** holds the plateau experiment
  (`experiments/two_part_flood.py`), committed but never pushed. Superseded by
  the authors' model — their in-Flood exponential is a better answer than its
  constant plateau — but its three-constraint solve is what diagnosed the
  disparity, so it is worth keeping until the model settles.
- **Merges from `main` need checking by hand.** PR #12 was authored against a
  Phase-3-era front end; git merged it without a conflict and the result blanked
  the app (a field the render path indexes had vanished from
  `precomputed.json`) and silently reverted ~20 tests. After any merge from
  main, confirm: `generate_precomputed.py --check` passes, the web test counts
  have not dropped, and the app renders.
- **`--check` compares numbers with a tolerance, not bytes.** The payload is
  ~43,000 solver-derived floats, and the last significant digit of `exp`/`log`
  is not identical across libm implementations — CI is Linux/x64 on Python
  3.12. Byte comparison held while there were four presets and failed at
  seventy with nothing actually stale. Numbers now compare to 1e-9 relative;
  keys, ordering, strings and which presets exist still compare exactly.
  The absolute floor matters as much as the relative one: residuals sit at
  ~1e-14, where -4.585e-14 and -4.630e-14 differ by 1% relative and are both
  zero to any purpose. Verified by mutation: a 1e-12 nudge and the exact
  residual CI disagreed on both pass, while a 0.01% drift in lambda_F, a
  residual at 1e-6, a removed preset, a changed label and a 1% curve change
  all fail.
- **The app fits exactly three pairs; the package no longer has to.**
  `src/card/least_squares.py` and `card.load_pairs_table` landed on main
  2026-12-27 and the paper introduces them in §III.D with a four-pair example
  (`examples/ice_age_pairs.yaml`) that adds the Ice Age's *start*. `bridge.py`
  and the generator both call `solve_flood_rate`, which is the exact three-pair
  solve, so nothing in the app can express an over-determined fit or report a
  misfit in sigma. Not urgent — the paper's Examples 1 and 2, the ones it says
  live in CARDulator, are all three-pair — but the gap will show the moment
  anyone reads §III.D and goes looking for it.
- **`web/spike/`** is Phase 2 measurement scaffolding. It still builds and is
  the only thing exercising the Worker path by hand, but nothing depends on it.
- **The rejected-parameter panel cannot fire in the shipped UI.** It shows the
  package's prose when a combination is refused, and the rule that reaches it is
  the ordering one (`t_c <= t_F <= t_F2`) — which needs two date sliders. The
  shipped mode is `flood_only`, offering `lambda_F`, `k_F`, `k_PF`, each clamped
  to its own spec, so no combination it can produce is invalid. The path is
  covered by unit tests and by a live test that pins the Python→JS prose, but it
  is unexercised by hand and only becomes load-bearing when `general` mode is
  turned on. Check it by hand at that point.

---

## What is *not* open

Recorded so these do not get re-litigated:

- **The model structure.** The authors confirmed the GitHub model now matches
  the presentation: an in-Flood relaxation at `k_F` handing over continuously to
  a post-Flood one at `k_PF`. λ jumps only at `t_F`. Verified — 318,135 either
  side of `t_F2`.
- **Which pairs calibrate it.** Three: the pre-Flood contact at the onset, the
  post-Flood contact a year later, and the end of the Ice Age. Both the
  generator and `bridge.py` call `solve_flood_rate`. The package gained a
  least-squares path for *more* than three pairs on 2026-12-27 (`least_squares.py`,
  `examples/ice_age_pairs.yaml`, paper §III.D); the app does not expose it, and
  that is a feature gap, not a disagreement — see item 8.
- **That the Flood year is one year.** Confirmed twice, and the model treats its
  length as an input rather than an unknown.
- **The age converter's settle time.** A browser probe appeared to show ~2 s
  against a 200 ms debounce. It was the instrument: the automation pane runs
  hidden, and browsers clamp `setTimeout` in a hidden tab — a requested 200 ms
  measured 1069 ms. The component schedules one timer, and a unit test pins that
  it settles within one debounce of the last keystroke. Any future timing taken
  through the pane needs `document.visibilityState` checked first, or it is
  measuring the clamp.
