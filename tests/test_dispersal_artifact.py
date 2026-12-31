"""
analysis/sauropodomorph_dispersal/build.py: the static dispersal page.

The claims worth testing are the ones a reader would be misled by if they
quietly stopped holding: that the clade really is inside the Flood year under
every calibration (which is why it was chosen), that the signal-to-noise
comparison the page is built around measures both halves on the same
population, that no chronology-dependent figure is hard-coded in the prose,
and that the committed page is what the script builds.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "analysis" / "sauropodomorph_dispersal" / "build.py"
OUT = ROOT / "analysis" / "sauropodomorph_dispersal" / "out"
PAGE = OUT / "index.html"
DATA = OUT / "data.json"


def _load():
    spec = importlib.util.spec_from_file_location("dispersal_build", BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


db = _load()


@pytest.fixture(scope="module")
def payload():
    return json.loads(DATA.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def page_text():
    return PAGE.read_text(encoding="utf-8")


def panel_of(payload, key):
    for item in payload["panels"]:
        if item["key"] == key:
            return item
    raise AssertionError(f"no panel {key}")


# --------------------------------------------------------- the constraint

def test_every_cell_is_inside_the_flood_year(payload):
    """Why this clade was chosen over six others: both contacts place all of
    it inside the Flood, so a dispersal question can be put to the Flood year
    itself.  The build refuses to produce a page if this stops holding."""
    for item in payload["panels"]:
        assert all(day is not None for day in item["cellDays"]), item["key"]
        assert 0.0 < item["firstDay"] < item["lastDay"] <= payload["floodDays"]


@pytest.mark.parametrize("key, first, last", [
    ("masoretic-kpg", 37.88, 191.62),
    ("masoretic-nq", 21.51, 55.51),
    ("septuagint-kpg", 40.32, 203.63),
    ("septuagint-nq", 22.44, 57.91),
])
def test_the_four_calibrations(payload, key, first, last):
    item = panel_of(payload, key)
    assert (item["firstDay"], item["lastDay"]) == (first, last)


# ------------------------------------------------- the artifact's result

@pytest.mark.parametrize("key, spread, bracket, ratio", [
    ("masoretic-kpg", 5.97, 5.49, 1.09),
    ("masoretic-nq", 2.99, 2.12, 1.41),
    ("septuagint-kpg", 6.36, 5.84, 1.09),
    ("septuagint-nq", 3.12, 2.21, 1.41),
])
def test_the_signal_is_the_size_of_the_noise(payload, key, spread, bracket, ratio):
    """The page's headline, and the same numbers `test_characterization.py`
    pins from the package directly."""
    item = panel_of(payload, key)
    assert (item["spread"], item["medianBracket"], item["ratio"]) == \
        (spread, bracket, ratio)


def test_both_halves_of_the_comparison_measure_the_same_population():
    """A region's leading edge is the earliest of its (taxon, cell) PAIRS, so
    the uncertainty it is read against must be the pairs' bracket, not the
    brackets of the cells the map draws.  Mixing the two made the page quote
    5.91 days where the pinned figure is 5.49."""
    import statistics

    from card.calibrate import solve_flood_rate
    from card.chronology import Chronology
    from card.grid import load_occurrences, map_arrivals

    presets = json.loads((ROOT / "web" / "presets" / "presets.json").read_text())
    spec = presets["chronologies"]["masoretic"]
    chronology = Chronology(
        age_of_earth=float(spec["age_of_earth"]),
        flood_start_date=float(spec["flood_start_date"]),
        flood_end_date=float(spec["flood_end_date"]),
        ice_age_end_date=float(spec["ice_age_end_date"]))
    model = solve_flood_rate(
        pre_flood_secular_age=541e6, post_flood_secular_age=66e6,
        ice_age_secular_age=12000.0, chronology=chronology).model
    arrivals = map_arrivals(model, chronology,
                            load_occurrences(ROOT / "analysis" / "data"
                                             / "sauropodomorpha-occs.json"))
    widths = [a.bracket_width * db.DAYS_PER_YEAR for a in arrivals
              if a.bracket_width is not None]
    payload = json.loads(DATA.read_text(encoding="utf-8"))
    assert panel_of(payload, "masoretic-kpg")["medianBracket"] == \
        pytest.approx(statistics.median(widths), abs=0.01)


def test_thin_regions_are_shown_but_kept_out_of_the_spread(payload):
    """Antarctica has one cell and the Indian Ocean region four.  Letting
    them into the spread would roughly triple the headline figure for free,
    so they are drawn greyed and excluded."""
    item = panel_of(payload, "masoretic-kpg")
    counted = [r for r in item["regions"] if r["counted"]]
    uncounted = [r for r in item["regions"] if not r["counted"]]
    assert {r["region"] for r in counted} == {"AFR", "ASI", "EUR", "NOA", "SOA"}
    assert all(r["cells"] >= payload["minCells"] for r in counted)
    assert all(r["cells"] < payload["minCells"] for r in uncounted)
    firsts = [r["first"] for r in item["regions"]]
    assert max(firsts) - min(firsts) > 2 * item["spread"]


def test_three_regions_are_tied_exactly(payload):
    """Africa, Europe and South America enter on the same day because their
    earliest pairs share one PaleobioDB stratigraphic bin -- the signature of
    a record whose base is everywhere the same stratigraphic level."""
    item = panel_of(payload, "masoretic-kpg")
    firsts = {r["region"]: r["first"] for r in item["regions"]}
    assert firsts["AFR"] == firsts["EUR"] == firsts["SOA"] == 37.88
    assert firsts["NOA"] == 40.08
    assert firsts["ASI"] == 43.86


def test_asia_enters_last_with_the_most_cells(payload):
    """The one detail that cuts against the null: later arrival with more
    sampling is the opposite of what a sampling artifact produces."""
    item = panel_of(payload, "masoretic-kpg")
    regions = {r["region"]: r for r in item["regions"]}
    counted = [r for r in item["regions"] if r["counted"]]
    assert regions["ASI"]["cells"] == max(r["cells"] for r in counted)
    assert regions["ASI"]["first"] == max(r["first"] for r in counted)


# ------------------------------------------------------- shape and shared

def test_the_panels_share_one_cell_table_and_one_step_table(payload):
    assert len(payload["cells"]) == 340
    assert len(payload["steps"]) == 85
    for item in payload["panels"]:
        assert len(item["cellDays"]) == len(payload["cells"])
        assert len(item["stepDays"]) == len(payload["steps"])


def test_only_the_coastline_slices_the_record_reaches_are_shipped(payload):
    """The committed set runs 419.2-66 Ma for the ammonoids; this clade
    starts at 247, so six slices would never be drawn and would be close to
    half the payload."""
    assert payload["coastAges"] == [251.9, 226.65, 201.4, 172.25, 143.1,
                                    104.55, 66.0]
    assert len(payload["coast"]) == len(payload["coastAges"])
    used = {s["slice"] for s in payload["steps"]}
    assert used == set(range(len(payload["coast"])))
    for step in payload["steps"]:
        assert payload["coastAges"][step["slice"]] == step["sliceAge"]


def test_the_coastline_changes_across_the_record(payload):
    """A static map with moving dots is the thing this artifact exists not to
    be: for most of the window the continents are one landmass."""
    assert len({s["slice"] for s in payload["steps"]}) >= 6


def test_steps_run_oldest_first_and_days_increase(payload):
    secular = [s["secular"] for s in payload["steps"]]
    assert secular == sorted(secular, reverse=True)
    for item in payload["panels"]:
        assert item["stepDays"] == sorted(item["stepDays"]), item["key"]


@pytest.mark.parametrize("ma, period", [
    (247.0, "Triassic"), (221.34, "Triassic"), (180.0, "Jurassic"),
    (100.0, "Cretaceous"), (69.1, "Cretaceous"), (66.0, "Cretaceous"),
])
def test_period_for(ma, period):
    assert db.period_for(ma) == period


# ----------------------------------------------------------- the page text

def test_no_chronology_dependent_figure_is_hard_coded(page_text):
    body = page_text.split("var D = ")[0]
    for stale in ("5.97", "5.49", "1.09", "37.88", "191.62"):
        assert stale not in body, f"{stale!r} is hard-coded in the prose"
    for fill in ("spreadOnly", "bracketOnly", "singleCell"):
        assert f'data-fill="{fill}"' in body


def test_the_page_states_the_null_rather_than_burying_it(page_text):
    assert "The answer: no" in page_text
    assert "not a pattern" in page_text or "sn-verdict" in page_text
    assert "Pangaea" in page_text


def test_the_page_carries_the_licence_it_is_required_to(page_text):
    assert "creativecommons.org/licenses/by/3.0" in page_text
    assert "EarthByte" in page_text
    assert "paleobiodb.org" in page_text


def test_the_page_is_self_contained(page_text):
    assert "<script src=" not in page_text
    assert "<link" not in page_text
    assert "XMLHttpRequest" not in page_text
    assert re.findall(r"fetch\(([^)]*)\)", page_text) == [f'"{db.DATA_NAME}"']


def test_the_payload_is_beside_the_page_not_inside_it(page_text):
    assert len(page_text) < 60_000
    assert "var D = null;" in page_text
    assert DATA.stat().st_size > 200_000


def test_the_committed_page_is_what_the_script_builds():
    page, data = db.build()
    assert PAGE.read_text(encoding="utf-8") == page
    assert DATA.read_text(encoding="utf-8") == data


# ------------------------------------------------- tracks, nests, exposure

def test_the_dataset_records_what_kind_of_evidence_each_row_is():
    """The distinction is physical, not taxonomic: a trackway records an
    animal walking on a surface and a nest records eggs laid on one, so both
    need that surface to have been exposed above water.  A bone needs nothing
    of the sort -- a carcass can be deposited under water, and can have
    travelled."""
    doc = json.loads((ROOT / "analysis" / "data"
                      / "sauropodomorpha-occs.json").read_text())
    assert doc["review"]["by_kind"] == {"body": 1204, "nest": 198, "track": 214}


def test_the_kinds_are_parataxonomic_so_one_per_taxon():
    """Which is what makes the per-taxon lookup in the build sound: an
    ichnogenus names footprints and an oogenus names eggshell, so no taxon
    carries two kinds."""
    doc = json.loads((ROOT / "analysis" / "data"
                      / "sauropodomorpha-occs.json").read_text())
    kinds = db.kinds_by_taxon(doc)
    assert len(kinds) == 503
    assert set(kinds.values()) == {"body", "track", "nest"}


def test_exposure_marks_are_events_not_states(payload):
    """**The rule this feature turns on.**  A trackway dates one moment: the
    animal crossed that surface then.  Exposure at that instant is not
    exposure at the next, so a mark belongs to its own step and is never
    carried forward -- a cell can be marked at one step and ordinary again at
    the following one.

    The payload therefore carries marks per STEP, not a day per cell from
    which a page could persist them."""
    assert "stepMarks" in payload
    assert len(payload["stepMarks"]) == len(payload["steps"])
    assert not any("cellExposureDays" in p for p in payload["panels"])
    marked_steps = [s for s in payload["stepMarks"] if s]
    assert len(marked_steps) == 56
    assert sum(len(s) for s in payload["stepMarks"]) == 146
    # A cell marked at more than one step is exactly what "not a state" means.
    seen = [i for s in payload["stepMarks"] for i in s]
    assert len(seen) > len(set(seen))


def test_marks_are_shared_because_the_step_order_is(payload):
    """An arrival lands on the same step whatever the calibration, so which
    cells are marked at which step does not depend on it -- only the step's
    date does.  The build refuses to publish if that stops being true."""
    for item in payload["panels"]:
        assert item["exposureCells"] == 129
        assert item["exposureMarks"] == 146
        assert item["exposureInstants"] == 56


def test_every_marked_cell_is_already_drawn_when_it_is_marked(payload):
    """A cell is drawn from its first burial onwards, so a mark that landed
    on an earlier step would be invisible."""
    for item in payload["panels"]:
        for step_index, cells in enumerate(payload["stepMarks"]):
            step_day = item["stepDays"][step_index]
            for cell_index in cells:
                assert item["cellDays"][cell_index] <= step_day + 1e-9


def test_only_track_and_nest_cells_are_ever_marked(payload):
    marked = {i for s in payload["stepMarks"] for i in s}
    for i, cell in enumerate(payload["cells"]):
        if i in marked:
            assert cell["exposureKinds"], cell
            assert set(cell["exposureKinds"]) <= set(db.EXPOSURE_KINDS)
        if not cell["exposureKinds"]:
            assert i not in marked
    assert len({i for i, c in enumerate(payload["cells"])
                if c["exposureKinds"]}) == 129


@pytest.mark.parametrize("key, snap", [
    ("masoretic-kpg", 1.71), ("masoretic-nq", 0.43),
    ("septuagint-kpg", 1.82), ("septuagint-nq", 0.45),
])
def test_the_snap_to_a_step_is_small_against_the_dating_bracket(payload, key, snap):
    """A step is an instant at which some cell is FIRST occupied, so later
    evidence in an already-occupied cell has no step of its own and is drawn
    at the nearest.  That is only honest while the move is small."""
    item = panel_of(payload, key)
    assert item["markSnap"] == snap
    assert item["markSnap"] < item["medianBracket"] / 2


def test_the_page_explains_what_the_second_colour_means(page_text):
    """A reader must not take the green cells for a taxonomic category.

    Whitespace-normalised: the prose is wrapped, so a sentence that reads as
    one line in the source spans two in the file."""
    flat = " ".join(page_text.split())
    assert "exposed above water" in flat
    assert "a carcass can be deposited under water" in flat
    assert "Exposure at that instant is not exposure at the next" in flat
    assert "ramp exposure" in flat
