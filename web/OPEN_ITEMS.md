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
| `ice_age_end_date` | 2556 → 3500 BP | 3300 → 4200 BP |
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

**Watch out for:** the DATE/AGE trap. `ice_age_end_date` counts years *after*
Creation, and the author's figures are AGEs. The Masoretic entry got this
wrong for five months — see item 4, which is closed but worth reading before
touching either chronology's dates. The Septuagint entry stores `3300`, which
is the author's 4200 BP converted, and has always been right.

---

## 2. The anchor values are the author's, not the package's

**Status:** a decision, not a defect. One line either way.

`presets.json` uses **541 Ma / 66 Ma / 12 ka**, taken from the presentation.
The package's own shipped run config (`src/card/data/flood_only.yaml`) uses
**540 Ma / 66 Ma / 11.5 kyr**.

The consequence, for Masoretic / K-Pg:

| | this app (541 / 12 ka) | `card` reference (540 / 11.5 kyr) |
| --- | --- | --- |
| λ_F | 4.55e9 | 4.53e9 |
| k_F | 9.571 | 9.56 |
| k_PF | 0.00480 | 4.83e-3 |

Both are defensible. Switching to the package's would make the app reproduce
`card`'s documented numbers exactly, which has some value for anyone comparing
the two. Switching is editing `calibration` in `presets.json` and regenerating.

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

## 4. The Masoretic Ice Age date was wrong for five months — fixed

**Status:** closed 2026-12-28, with the author's confirmation. Kept because the
*mechanism* is still live and no test could have caught it.

`Chronology.ice_age_end_date` shipped as `3500`. It is a DATE, so the Ice Age
ended at **2556 BP — 1,843 years after the Flood**, later than any young-earth
creationist position. Nobody chose that number.

**What happened.** The author's matched pairs, recorded in `todo.md` on
2026-07-11 and still pinned in `tests/test_characterization.py`, were
`(4374, 3500)` and `(5324, 4200)` YBP — **874** and **1,124** years after the
Flood. `solve_flood_only` still reproduces both λ_F and k from them to fourteen
significant figures. On 2026-07-19 the `ICE_AGE_END_AGE` DATE/AGE ambiguity was
resolved in favour of the DATE reading, which is the right convention; the
value was not converted with it. 3500 as an AGE is 2556 as a DATE, and writing
3500 moved the Ice Age 944 years later. The Septuagint entry stored `3300`,
already converted from the author's 4200 BP, so it came through untouched —
which is why 1,123 is still his original figure and 1,843 never was.

**Why nothing failed.** The characterization suite passes `3500` as a literal
rather than reading the constant. The docstring added that same day says so in
as many words: the tests "were unaffected by that fix." A green suite was not
evidence. It still is not — after this correction only sixteen tests failed,
and most of the surface that moved was prose.

**It reached the paper from here, not the other way round.** Until 2026-12-14
every example in `docs/paper/CARD_model.qmd` ended the Ice Age at 4200 YBP,
whatever the chronology. The rewrite that day headed the *Masoretic* example
"Ice Age ends at 1123 years after the Flood" — the Septuagint offset, in a
phrase the paper uses nowhere else and that exists as an option label in this
app. On 2026-12-26 the bullets were replaced with the exact values this app
emits. So the manuscript's 2556 YBP was never independent confirmation of it;
the paper is annotated in place and its Example 1 figures all move.

**What it cost.** k_PF roughly doubles, 0.00480 → 0.00996 at the app's anchors.
Every Masoretic figure moved: the whole precomputed store, the package's
headline solve, four doc pages of pinned output, and the paper's Table 3, where
the post-Flood epochs roughly halve.

**Still open, downstream:** `examples/ice_age_pairs.csv` had its Ice Age *start*
pair moved from 3700 to 4059 YBP, because at 3700 the corrected model misses by
12.6 sigma and the Ice Age would be 200 years long. 4059 is 340 years after the
Flood, the paper's own §III.D figure, and misses by 2.0 sigma. **That one needs
Rick's confirmation.**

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
  a post-Flood one at `k_PF`. λ jumps only at `t_F`. Verified — 657,555 either
  side of `t_F2`.
- **Which pairs calibrate it.** Three: the pre-Flood contact at the onset, the
  post-Flood contact a year later, and the end of the Ice Age. Both the
  generator and `bridge.py` call `solve_flood_rate`.
- **That the Flood year is one year.** Confirmed twice, and the model treats its
  length as an input rather than an unknown.
- **The age converter's settle time.** A browser probe appeared to show ~2 s
  against a 200 ms debounce. It was the instrument: the automation pane runs
  hidden, and browsers clamp `setTimeout` in a hidden tab — a requested 200 ms
  measured 1069 ms. The component schedules one timer, and a unit test pins that
  it settles within one debounce of the last keystroke. Any future timing taken
  through the pane needs `document.visibilityState` checked first, or it is
  measuring the clamp.
