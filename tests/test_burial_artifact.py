"""
analysis/ammonoid_burial/build.py: the static ammonoid Flood-burial page.

Loaded by path, like the fetch tools.  Nothing here touches the network.

The claims worth testing are the ones a reader would be misled by if they
quietly stopped holding: that every ammonoid really does fall inside the
Flood year, that the four panels really do agree on everything but the
dates (which is what lets the page carry one cell table), that no number in
the prose is hard-coded to one chronology, and that the committed page is
exactly what the script builds.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "analysis" / "ammonoid_burial" / "build.py"
OUT = ROOT / "analysis" / "ammonoid_burial" / "out"
PAGE = OUT / "index.html"
DATA = OUT / "data.json"


def _load():
    spec = importlib.util.spec_from_file_location("ammonoid_build", BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ab = _load()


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


# --------------------------------------------------------- the projection

def test_project_puts_the_corners_where_they_belong(payload):
    assert ab.project(90.0, -180.0) == (0.0, 0.0)
    x, y = ab.project(-90.0, 180.0)
    assert (round(x, 1), round(y, 1)) == (payload["width"], payload["height"])


def test_a_ring_crossing_the_antimeridian_is_cut_not_striped():
    ring = [[170, 0], [-170, 0], [-170, 10], [170, 10], [170, 0]]
    pieces = ab.split_at_antimeridian(ring)
    assert len(pieces) == 2
    for piece in pieces:
        for i in range(len(piece) - 1):
            assert abs(piece[i + 1][0] - piece[i][0]) <= 180.0


def test_splitting_keeps_every_vertex_of_every_real_ring():
    """A ring that crosses an even number of times leaves a first and a last
    piece that are really one piece either side of the start vertex.  Getting
    that wrong drops coastline silently."""
    doc = json.loads((ROOT / "analysis" / "data"
                      / "ammonoid-coastlines.json").read_text())
    for entry in doc["slices"]:
        for ring in entry["rings"]:
            kept = sum(len(p) for p in ab.split_at_antimeridian(ring))
            # The closing vertex repeats the first, and a rejoin may drop one
            # more duplicate; nothing else may go.
            assert kept >= len(ring) - 2


def test_no_drawn_edge_jumps_the_map():
    doc = json.loads((ROOT / "analysis" / "data"
                      / "ammonoid-coastlines.json").read_text())
    for entry in doc["slices"]:
        for ring in entry["rings"]:
            for piece in ab.split_at_antimeridian(ring):
                for i in range(len(piece) - 1):
                    assert abs(piece[i + 1][0] - piece[i][0]) <= 180.0


# ------------------------------------------------------------ the periods

@pytest.mark.parametrize("ma, period", [
    (419.62, "Silurian"),       # the clade's oldest occurrence, by a whisker
    (400.0, "Devonian"),
    (300.0, "Carboniferous"),
    (260.0, "Permian"),
    (220.0, "Triassic"),
    (180.0, "Jurassic"),
    (100.0, "Cretaceous"),
    (61.66, "Paleogene"),       # the clade's youngest, almost certainly reworked
])
def test_period_for(ma, period):
    assert ab.period_for(ma) == period


def test_a_boundary_age_takes_the_older_period():
    """66.0 Ma is the Flood's end under the K/Pg calibration, and card.ranges
    snaps instants near it to exactly that, so the busiest instant on the
    page carries that age.  Calling it Paleogene would file the last
    Cretaceous ammonoids in the Cenozoic."""
    assert ab.period_for(66.0) == "Cretaceous"
    assert ab.period_for(143.1) == "Jurassic"


def test_years_and_ma_are_not_confused():
    """card carries ages in years whatever the source file's unit was.
    Printing one beside "Ma" is wrong by a factor of a million, and the first
    build drew every step on the oldest coastline because of it."""
    assert ab.to_ma(66_930_000.0) == pytest.approx(66.93)


# -------------------------------------------------------- the four panels

def test_the_page_carries_four_panels_and_two_chronologies(payload):
    assert len(payload["panels"]) == 4
    assert [c[0] for c in payload["chronologies"]] == ["masoretic", "septuagint"]
    assert {p["boundary"] for p in payload["panels"]} == {"kpg", "nq"}


def test_every_cell_falls_inside_the_flood_year(payload):
    """The artifact's whole premise.  If a calibration ever placed an ammonoid
    outside the Flood, the page would be making a different claim."""
    for item in payload["panels"]:
        assert all(day is not None for day in item["cellDays"]), item["key"]
        assert all(after is None for after in item["cellAfters"]), item["key"]
        assert item["afterFlood"] == 0
        assert item["outOfRange"] == 0
        assert 0.0 < item["firstDay"] < item["lastDay"] <= payload["floodDays"]


def test_the_contact_decides_how_much_of_the_year_is_used(payload):
    """The headline: the same fossils in the same order, four times as much
    of the Flood year at one contact as at the other."""
    kpg = panel_of(payload, "masoretic-kpg")
    nq = panel_of(payload, "masoretic-nq")
    assert (kpg["firstDay"], kpg["lastDay"]) == (12.11, 236.64)
    assert (nq["firstDay"], nq["lastDay"]) == (7.28, 56.39)
    assert kpg["span"] / nq["span"] > 4.0


def test_the_chronology_barely_moves_anything(payload):
    """The other half of the headline, and the reason the page says the
    toggle is the knob that does not matter."""
    assert payload["chronEffect"] == "6%"
    for boundary in ("kpg", "nq"):
        first = panel_of(payload, f"masoretic-{boundary}")
        second = panel_of(payload, f"septuagint-{boundary}")
        for a, b in zip(first["cellDays"], second["cellDays"]):
            assert abs(b - a) / a < 0.07


def test_the_panels_share_one_cell_table_and_one_step_table(payload):
    """The saving that lets four calibrations cost less than two: the mapping
    is monotone, so a chronology moves every date without reordering
    anything.  Only sound while the panels really do agree."""
    assert len(payload["cells"]) == 1929
    assert len(payload["steps"]) == 214
    for item in payload["panels"]:
        assert len(item["cellDays"]) == len(payload["cells"])
        assert len(item["stepDays"]) == len(payload["steps"])


def test_steps_run_oldest_first_and_days_increase_with_them(payload):
    for item in payload["panels"]:
        days = item["stepDays"]
        assert days == sorted(days), item["key"]
    secular = [s["secular"] for s in payload["steps"]]
    assert secular == sorted(secular, reverse=True)


def test_every_step_names_a_period_and_a_coastline(payload):
    ages = {entry["sliceAge"] for entry in payload["steps"]}
    assert ages <= {419.2, 389.05, 358.9, 328.9, 298.9, 275.4, 251.9,
                    226.65, 201.4, 172.25, 143.1, 104.55, 66.0}
    for entry in payload["steps"]:
        assert entry["period"] is not None
        assert 0 <= entry["slice"] < len(payload["coast"])
        # The nearest slice really is the nearest.
        best = min(ages, key=lambda a: abs(a - entry["secular"]))
        assert entry["sliceAge"] == best


def test_the_coastline_changes_across_the_record(payload):
    """If every step drew the same slice the maps would be static geography
    with moving dots, which is the thing this artifact exists not to do."""
    used = {entry["slice"] for entry in payload["steps"]}
    assert len(used) >= 10


def test_cells_carry_what_a_reader_must_be_told(payload):
    for cell in payload["cells"]:
        assert cell["occurrences"] >= 1
        assert cell["taxa"] >= 1
        assert cell["period"] is not None
        assert -90.0 <= cell["lat"] <= 90.0
        assert -180.0 <= cell["lng"] <= 180.0


def test_brackets_are_in_days_like_every_other_duration(payload):
    """In young-earth years a typical ammonoid bracket rounds to zero on a
    two-decimal field, which is what the page first printed."""
    kpg = panel_of(payload, "masoretic-kpg")
    assert kpg["medianBracket"] == 1.49
    assert kpg["wideCells"] == 85


# ----------------------------------------------------------- the page text

def test_no_chronology_dependent_figure_is_hard_coded(page_text):
    """Every figure that moves with the toggle is filled by script.  A page
    that left "day 236.6" standing over a Septuagint map would be worse than
    one with no toggle at all."""
    body = page_text.split("var D = ")[0]
    for stale in ("236.6", "56.4", "12.1", "7.3", "1.49", "1,412"):
        assert stale not in body, f"{stale!r} is hard-coded in the prose"
    for fill in ("spanKpg", "spanNq", "chronEffect", "medianBracket",
                 "singleCell", "wideCells", "afterFlood"):
        assert f'data-fill="{fill}"' in body


def test_the_page_carries_the_licence_it_is_required_to(page_text):
    """EarthByte's data is CC BY 3.0: redistribution is permitted with
    attribution, so the attribution is not optional."""
    assert "creativecommons.org/licenses/by/3.0" in page_text
    assert "EarthByte" in page_text
    assert "earthbyte.org/gplates-2-4-software-and-data-sets" in page_text
    assert "paleobiodb.org" in page_text


def test_the_page_names_the_geographic_bias(page_text):
    """5,342 occurrences cannot be placed and they are not a random 5,342:
    Hungary alone is 3,159.  A map that quietly lost southern Europe would be
    making a claim about the Tethys it has no business making."""
    assert "3,159" in page_text
    assert "Tethyan" in page_text or "Tethys" in page_text


def test_the_page_says_the_coastline_is_the_nearest_slice(page_text):
    assert "nearest slice" in page_text or "closest one" in page_text


def test_the_provisional_chronology_is_marked(page_text, payload):
    septuagint = [c for c in payload["chronologies"] if c[0] == "septuagint"][0]
    assert septuagint[2] is True
    assert "Provisional" in page_text


def test_the_page_is_self_contained(page_text):
    """A static artifact that fetched anything would break the moment it was
    opened somewhere else."""
    assert "<script src=" not in page_text
    assert "<link" not in page_text
    assert "XMLHttpRequest" not in page_text
    # The one fetch is the page's own file, by relative path.
    fetches = re.findall(r"fetch\(([^)]*)\)", page_text)
    assert fetches == [f'"{ab.DATA_NAME}"']
    for host in ("http://", "https://cdn", "//unpkg"):
        assert host not in page_text.split("<footer>")[0]


# ------------------------------------------------------- the committed page

def test_the_committed_page_is_what_the_script_builds():
    """The same claim `--check` makes, run on every OS and Python in the
    matrix: the page is a pure function of the committed data."""
    page, data = ab.build()
    assert PAGE.read_text(encoding="utf-8") == page
    assert DATA.read_text(encoding="utf-8") == data


def test_the_payload_is_beside_the_page_not_inside_it():
    """A megabyte of numbers in the middle of the HTML helps nobody who has
    to edit it next."""
    text = PAGE.read_text(encoding="utf-8")
    assert len(text) < 60_000
    assert "var D = null;" in text
    assert f'fetch("{ab.DATA_NAME}")' in text
    assert DATA.stat().st_size > 500_000
