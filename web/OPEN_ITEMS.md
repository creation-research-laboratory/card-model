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
Same numeral, opposite convention — and the DATE reading is now the paper's
published position, not a local choice: §IV.A states the default as "the Ice Age
ending 3500 years after Creation (2556 years before present)", and §V.A is
titled for it. See item 4 for what that costs.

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

## 4. The Ice Age offsets and the paper disagree, and the UI says nothing

**Status:** open. Not a defect — a gap between what the app offers and what the
paper argues.

The Ice Age selector offers five intervals after the Flood:

| 350 | 500 | 700 | 1,000 | 1,843 / 1,123 *(chronology default)* |
| --- | --- | --- | --- | --- |

The first four were chosen to span the creationist literature, where the Ice
Age is over within roughly a millennium of the Flood. The fifth is each
chronology's own date, and for Masoretic it is **1,843 years** — far outside
that range.

**The paper takes the late one, deliberately, and gives a reason.** §II.C
argues that the apparent millions of years in the Pleistocene can only
accumulate if the rate "decayed back to background over a period of time that
extended all the way to the historic period (~1000 B.C.)", and uses that
against a step-function model. §V.A has Example 1's rate reaching 1% above
background in **A.D. 1210**. §III.D hand-writes a third example — round
numbers, derived from no constant — with the Flood at 2400 B.C. and the Ice Age
ending 560 B.C., 1,840 years later.

So picking 350 does not give a more conventional version of the paper's model;
it gives one the paper argues against, by forcing a relaxation fast enough to
leave the Pleistocene unexplained. The selector presents all five as peers.

**Worth knowing:** the author's own earliest numbers were the conventional
ones. `tests/test_characterization.py` at `08c2bc0` records two pins taken from
his `todo.md` of 2026-07-11 — `(5324, 4200)` and `(4374, 3500)` YBP, which are
**1,124** and **874** years after the Flood. `solve_flood_only` still
reproduces both λ_F and k to fourteen significant figures. The Masoretic one
moved to 1,843 when `deddf62` ("formalize YE chronology information", Rick
Sanders, 2026-07-31) made `ice_age_end_date` a DATE; the Septuagint one was
already stored as a converted AGE and so survived, which is why 1,123 is still
his original figure and 1,843 is not. The paper has since adopted the late
reading in print, so this is history, not a defect to repair.

**To close:** one sentence in the UI, under the Ice Age selector, saying which
end of the range the paper argues for. Needs Rick's wording — he is making a
claim the literature does not, and the app should not paraphrase it for him.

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
