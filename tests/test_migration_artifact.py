"""
analysis/proboscidea_migration/build.py: the static page.

The page is committed, so the test that matters is `--check`: it rebuilds from
the committed occurrence dataset, the committed coastline and the repository's
presets, and fails if the bytes differ. That is what makes the artifact a pure
function of its inputs rather than something someone once ran.

The rest check the projection, which is the only real geometry in the
generator, and that the page carries the things section 7 requires it to say.
Nothing here opens a browser: the page's behaviour is in its data, and its
data comes from `card.grid`, which `test_grid.py` and
`test_characterization.py` cover.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "analysis" / "proboscidea_migration" / "build.py"
PAGE = ROOT / "analysis" / "proboscidea_migration" / "out" / "index.html"
LAND = ROOT / "analysis" / "data" / "land-110m.json"


def _load():
    spec = importlib.util.spec_from_file_location("build_migration", BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bp = _load()


def joined(payload, key="masoretic-kpg"):
    """One panel with the shared tables zipped back in.

    The page holds one cell table and one step table and gives each panel
    only the dates that move (see `view()` in the page's script). This is
    the same join, so a test can speak about "the panel's cells" as before.
    """
    panel, = [p for p in payload["panels"] if p["key"] == key]
    span = max(panel["oldest"] - panel["youngest"], 1.0)
    cells = [
        dict(cell, age=age, bracket=bracket,
             wide=bracket is not None and bracket > payload["wideBracket"] * span,
             in_flood=age >= panel["flood_end_age"])
        for cell, age, bracket in zip(payload["cells"], panel["cellAges"],
                                      panel["cellBrackets"])
    ]
    steps = [
        dict(step, age=age, flood_day=day, after=after,
             in_flood=age >= panel["flood_end_age"])
        for step, age, day, after in zip(payload["steps"], panel["stepAges"],
                                         panel["stepDays"],
                                         panel["stepAfters"])
    ]
    return dict(panel, cells=cells, steps=steps)


def both(payload, chronology="masoretic"):
    """That chronology's two panels, K/Pg then N/Q."""
    return [joined(payload, f"{chronology}-{b}") for b in ("kpg", "nq")]


@pytest.fixture(scope="module")
def payload():
    """The JSON the page carries, which is the page's whole state."""
    text = PAGE.read_text(encoding="utf-8")
    match = re.search(
        r'<script id="card-data" type="application/json">(.*?)</script>',
        text, re.S)
    assert match, "the page no longer carries its data as JSON"
    return json.loads(match.group(1))


# --------------------------------------------------------------- the build

def test_the_committed_page_is_what_build_produces():
    """`--check`, the one that makes the artifact reproducible. If this fails
    after a model or data change, rerun build.py in the same commit."""
    assert bp.main(["--check"]) == 0


def test_the_page_is_self_contained():
    """No network: no CDN, no tiles, no external stylesheet or script."""
    text = PAGE.read_text(encoding="utf-8")
    assert "<script src=" not in text
    assert "<link " not in text
    external = [url for url in re.findall(r'https?://[^\s"\'<)]+', text)
                # The SVG namespace is an identifier, not a fetch.
                if url != "http://www.w3.org/2000/svg"]
    allowed = ("https://paleobiodb.org/", "https://www.naturalearthdata.com/")
    assert all(url.startswith(allowed) for url in external), external


def test_the_page_carries_no_build_timestamp():
    """Deliberately: it would say nothing the retrieval time does not, and it
    would make the artifact differ from itself on every run."""
    text = PAGE.read_text(encoding="utf-8")
    assert "no build timestamp" in text
    stamps = re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", text)
    # The only timestamp is the dataset's own retrieval time.
    assert set(stamps) == {"2026-12-09T01:16:55"}


def test_build_writes_where_it_is_told(tmp_path):
    out = tmp_path / "page.html"
    assert bp.main(["-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == PAGE.read_text(encoding="utf-8")


def test_check_fails_on_a_stale_page(tmp_path):
    out = tmp_path / "page.html"
    out.write_text("<!DOCTYPE html>stale\n", encoding="utf-8")
    assert bp.main(["--check", "-o", str(out)]) == 1


def test_check_fails_when_the_page_is_missing(tmp_path):
    assert bp.main(["--check", "-o", str(tmp_path / "nothing.html")]) == 1


# ---------------------------------------------------------- the projection

@pytest.mark.parametrize("lng, expected", [
    (0.0, 0.0),
    (54.0, 54.0),        # Oman stays put
    (160.0, 160.0),      # easternmost Asian cell
    (-172.0, 188.0),     # westernmost North American cell, shifted east
    (-100.0, 260.0),
    (-30.0, -30.0),      # the meridian itself is not shifted
    (-30.1, 329.9),
])
def test_the_shift_puts_beringia_in_the_middle(lng, expected):
    assert bp.shift(lng) == pytest.approx(expected)


def test_asia_ends_left_of_where_north_america_begins():
    """Which is the whole reason for the shift: unshifted, the two continents
    the Bering crossing connects sit at opposite edges of the image."""
    assert bp.shift(160.0) < bp.shift(-172.0)
    assert bp.shift(-172.0) - bp.shift(160.0) == pytest.approx(28.0)


def test_a_ring_crossing_the_shift_meridian_is_split():
    """Otherwise it is drawn as a band straight across the map. The ring
    crosses twice, so the two end fragments join into one piece and nothing
    is lost."""
    ring = [[-40.0, 10.0], [-20.0, 10.0], [-20.0, 0.0], [-40.0, 0.0]]
    pieces = bp.split_at_meridian(ring)
    assert pieces == [[[320.0, 0.0], [320.0, 10.0]],
                      [[-20.0, 10.0], [-20.0, 0.0]]]
    assert sum(len(p) for p in pieces) == len(ring)


def test_a_ring_that_does_not_cross_is_left_alone():
    ring = [[10.0, 10.0], [20.0, 10.0], [20.0, 0.0], [10.0, 0.0]]
    assert bp.split_at_meridian(ring) == [[[10.0, 10.0], [20.0, 10.0],
                                           [20.0, 0.0], [10.0, 0.0]]]


def test_no_land_path_wraps_across_the_map():
    """The invariant is per edge, not per path: Antarctica legitimately spans
    every longitude, so a wide path is not a bug, but a single edge jumping
    most of the way across the image is one."""
    land = json.loads(LAND.read_text(encoding="utf-8"))
    paths = bp.land_paths(land)
    assert len(paths) >= len(land["polygons"])
    limit = 180.0 * bp.SCALE
    for path in paths:
        xs = [float(p.split(",")[0]) for p in
              path[1:-1].replace("M", "").split("L")]
        assert all(abs(b - a) < limit for a, b in zip(xs, xs[1:])), path[:60]


def test_splitting_keeps_every_vertex():
    """The fragments a naive split drops are real coastline: Greenland
    crosses the shift meridian four times."""
    land = json.loads(LAND.read_text(encoding="utf-8"))
    for ring in land["polygons"]:
        kept = sum(len(piece) for piece in bp.split_at_meridian(ring))
        assert kept == len(ring), ring[0]


def test_the_coastline_is_public_domain_and_says_where_it_came_from():
    land = json.loads(LAND.read_text(encoding="utf-8"))
    assert land["source"]["license"] == "public domain"
    assert land["source"]["dataset"] == "ne_110m_land"
    assert land["source"]["url"].startswith("https://www.naturalearthdata.com/")


# ------------------------------------------------------------- the content

def test_both_calibrations_are_on_the_page(payload):
    assert [p["boundary"] for p in both(payload)] == ["kpg", "nq"]
    labels = [p["label"] for p in both(payload)]
    assert "Cretaceous-Paleogene" in labels[0]
    assert "Neogene-Quaternary" in labels[1]


def test_the_two_panels_are_different_objects(payload):
    """§2.4: K/Pg is a migration map, N/Q is 47% burial during the Flood."""
    kpg, nq = both(payload)
    assert (kpg["layout"], kpg["in_flood"]) == ("post_flood", 0)
    assert (nq["layout"], nq["in_flood"]) == ("split", 540)
    assert kpg["pairs"] == nq["pairs"] == 1082
    assert kpg["out_of_range"] == nq["out_of_range"] == 0


def test_the_steps_are_the_distinct_instants(payload):
    """§2.5: 81 steps, the largest filling 94 of the 513 cells."""
    for panel in both(payload):
        assert len(panel["steps"]) == 81
        assert len(panel["cells"]) == 513
        assert max(len(s["cells"]) for s in panel["steps"]) == 94
        assert panel["steps"][-1]["occupied"] == 513
        ages = [s["age"] for s in panel["steps"]]
        assert ages == sorted(ages, reverse=True)


def test_in_flood_cells_are_marked_so_they_cannot_read_as_very_early(payload):
    kpg, nq = both(payload)
    assert not any(c["in_flood"] for c in kpg["cells"])
    assert any(c["in_flood"] for c in nq["cells"])


def test_wide_bracket_cells_are_marked(payload):
    """§2.6: a cell whose bracket exceeds a quarter of the window has no
    meaningful place in the sequence, so the page hatches it."""
    for panel in both(payload):
        wide = [c for c in panel["cells"] if c["wide"]]
        assert wide, "no cell is marked wide; the threshold is not working"
        assert len(wide) < len(panel["cells"])


def test_the_region_tables_carry_the_cline(payload):
    """§2.7, the headline result."""
    kpg = payload["panels"][0]
    kpg = joined(payload)
    assert [r["region"] for r in kpg["regions"]] == ["AFR", "ASI", "EUR",
                                                     "NOA", "SOA"]
    assert [r["cells"] for r in kpg["regions"]] == [66, 124, 110, 144, 70]
    assert [r["earliest"] for r in kpg["regions"]] == [4370.7, 4238.9, 4145.2,
                                                       4089.1, 4057.6]


def test_the_earliest_cells_are_african(payload):
    kpg = joined(payload)
    first = kpg["cells"][:12]
    assert sum(1 for c in first if c["region"] == "AFR") == 11
    assert first[0]["taxon"] == "Eritherium azzouzorum"


def test_the_caveats_sit_below_the_maps_behind_a_collapsed_disclosure():
    """The maps get top billing, so the caveats are a `<details>` after the
    region tables, shut on load. §7 still has to reach a reader who does not
    open it, which is what the `.jump` line above the maps is for: it names
    the section and links to it, so the page cannot show a map without
    saying there is something to read."""
    text = PAGE.read_text(encoding="utf-8")

    assert text.index('id="panels"') < text.index('id="caveats"')
    assert text.index('id="regions"') < text.index('id="caveats"')

    # Collapsed: a <details> with no `open` attribute.
    assert '<details class="caveat" id="caveats">' in text
    assert "<summary>" in text
    assert "id=\"caveats\" open" not in text

    # And pointed at from above the maps.
    jump = text.index('class="jump"')
    assert jump < text.index('id="panels"')
    assert 'href="#caveats"' in text[jump:text.index('id="panels"')]

    for claim in [
        "no migration rate is measured",
        "There are 81 steps",
        "This map draws no arrows",
        "A blank region is a real absence",
        "not rotated to any",
        "342 of 513 cells have their",
        "95 of 203 species never leave one cell",
    ]:
        # Normalised: the generated HTML wraps, so a claim spans newlines.
        assert claim in " ".join(text.split()), claim


def test_the_page_names_its_sources_and_its_review_state():
    text = PAGE.read_text(encoding="utf-8")
    assert "Creative Commons CC0" in text
    assert "txn:43230" in text
    assert "Natural Earth 1:110m land" in text
    assert "have not been reviewed by" in text or "reviewed by\na person" in text


def test_the_page_says_the_cline_does_not_survive_nq():
    """The comparison the artifact exists to make. At N/Q the three leading
    edges are 0.1 years apart instead of 281.6, because 142 of 334 cells are
    first occupied during the Flood year -- so the headline result is a
    consequence of where the contact is placed, not a fact about fossils."""
    text = " ".join(PAGE.read_text(encoding="utf-8").split())
    assert "The ordering survives only under K/Pg" in text
    assert "222 of 513 cells are first" in text
    assert "is not a migration signal" in text
    # The spans the script fills, since the figures move with the toggle.
    for name in ("spreadKpg", "spreadNq", "spreadNqDays"):
        assert f'data-fill="{name}"' in text


def test_the_two_panels_report_their_own_in_flood_cell_counts(payload):
    kpg, nq = both(payload)
    assert sum(1 for c in kpg["cells"] if c["in_flood"]) == 0
    assert sum(1 for c in nq["cells"] if c["in_flood"]) == 222
    assert sum(1 for s in nq["steps"] if s["in_flood"]) == 60


def test_the_nq_leading_edges_are_a_tenth_of_a_year_apart(payload):
    kpg, nq = both(payload)
    def spread(panel):
        ages = [r["earliest"] for r in panel["regions"]]
        return round(max(ages) - min(ages), 1)
    assert spread(kpg) == 313.1
    assert spread(nq) == 0.1


def test_a_step_carries_days_inside_the_flood_and_years_outside_it(payload):
    """card.ranges' rule, which the page has to honour too: days after the
    Flood's onset inside it, years after its end beyond it, never one
    converted into the other. Each field is null on the other side, so the
    readout cannot print a day as a year by reaching for the wrong one.

    This is a regression pin. The first version guarded `after` with
    `true_age < flood_end_age` and then read it on the in-Flood branch, so
    every in-Flood step rendered "day null of the Flood year" -- 57 of the
    N/Q panel's 76 steps."""
    for panel in both(payload):
        for step in panel["steps"]:
            if step["in_flood"]:
                assert step["flood_day"] is not None
                assert step["after"] is None
                assert 0.0 <= step["flood_day"] <= 366.0
            else:
                assert step["after"] is not None
                assert step["flood_day"] is None

    kpg, nq = both(payload)
    assert not [s for s in kpg["steps"] if s["in_flood"]]
    in_flood = [s for s in nq["steps"] if s["in_flood"]]
    assert len(in_flood) == 60
    assert in_flood[0]["flood_day"] == pytest.approx(60.54, abs=5e-3)
    assert in_flood[-1]["flood_day"] == pytest.approx(230.01, abs=5e-3)
    # Not the plan's 60.54-365.25: that is the in-Flood extent of every
    # arrival, while a frame is only a cell's *first* one, and no cell is
    # first occupied after day 230.


def test_every_occupied_cell_falls_inside_the_drawn_frame(payload):
    """The frame is hand-set, so widening the dataset can silently push cells
    off the edge. South America did exactly that: it reaches shifted
    longitude 322 against an east edge of 305, and sat on the south edge at
    -42. A cell owns its south-west corner, so the cell's far corner is what
    has to fit."""
    view = payload["view"]
    for panel in both(payload):
        for cell in panel["cells"]:
            x = bp.shift(cell["lng"])
            assert view["west"] <= x, (cell, "off the west edge")
            assert x + 2.0 <= view["east"], (cell, "off the east edge")
            assert view["south"] <= cell["lat"], (cell, "off the south edge")
            assert cell["lat"] + 2.0 <= view["north"], (cell,
                                                        "off the north edge")


def test_the_frame_is_not_wastefully_larger_than_the_data():
    """The other half of the previous test: a frame that grew and was never
    trimmed wastes most of the image on empty ocean. Nothing here is precise
    -- it just fails if someone doubles the extent and forgets."""
    margin_x = (bp.VIEW["east"] - bp.VIEW["west"]) - (322.0 - -18.0 + 2.0)
    margin_y = (bp.VIEW["north"] - bp.VIEW["south"]) - (74.0 - -42.0 + 2.0)
    assert 0 < margin_x <= 40, margin_x
    assert 0 < margin_y <= 40, margin_y


def test_the_page_counts_its_own_regions(payload):
    """The prose said "three", then "four", and each was wrong within a day
    of being written. The count is spelled from the data now, so this pins
    that it is and not what it currently says."""
    # Normalised: the generated HTML wraps, so the phrase spans a newline.
    text = " ".join(PAGE.read_text(encoding="utf-8").split())
    n = len(payload["panels"][0]["regions"])
    word = {3: "three", 4: "four", 5: "five"}[n]
    assert f"the {word} leading edges are" in text
    for wrong in {"three", "four", "five"} - {word}:
        assert f"the {wrong} leading edges are" not in text


def test_the_page_does_not_narrate_its_own_revisions():
    """It is a result, not a changelog. Earlier drafts said things like
    "adding Europe changed this" and "that was not true of earlier versions
    of this page", which tell a reader about the build history rather than
    about proboscideans."""
    text = " ".join(PAGE.read_text(encoding="utf-8").split()).lower()
    for phrase in [
        "widening the scope",
        "adding europe",
        "europe was added",
        "south america was added",
        "earlier versions of this page",
        "was added on",
        "out of scope, not empty",
        "three-continent",
        "was not true of earlier",
    ]:
        assert phrase not in text, phrase


# ------------------------------------------------------------- the epochs

@pytest.mark.parametrize("ma, expected", [
    (70.0, None),           # older than the chart reaches
    (66.0, "Paleocene"),
    (59.24, "Paleocene"),   # the dataset's oldest occurrence
    (56.0, "Eocene"),       # a boundary age is the base of the younger unit
    (33.9, "Oligocene"),
    (23.03, "Miocene"),
    (13.32, "Miocene"),
    (5.333, "Pliocene"),
    (2.58, "Pleistocene"),
    (0.0117, "Holocene"),
    (0.0, "Holocene"),
])
def test_an_age_lands_in_the_epoch_the_chart_gives_it(ma, expected):
    assert bp.epoch_for(ma * 1e6) == expected


def test_the_epochs_tile_the_cenozoic_without_a_gap_or_an_overlap():
    tops = [top for _, _, top in bp.EPOCHS]
    bases = [base for _, base, _ in bp.EPOCHS]
    assert tops[:-1] == bases[1:], "an epoch's top is the next one's base"
    assert bases == sorted(bases, reverse=True)
    assert tops[-1] == 0.0


def test_every_step_names_its_epoch(payload):
    """What the animation shows besides a number: 13.32 Ma means nothing to
    most readers and "Miocene" does."""
    for panel in both(payload):
        assert all(s["epoch"] for s in panel["steps"])
        assert all(c["epoch"] for c in panel["cells"])


def test_the_epoch_runs_forward_through_the_animation(payload):
    """It never flickers back. The steps are ordered oldest-first by secular
    age and the epoch is a function of that age, so the label is monotone --
    which is what makes it readable during playback rather than noise."""
    order = [name for name, _, _ in bp.EPOCHS]
    for panel in both(payload):
        ranks = [order.index(s["epoch"]) for s in panel["steps"]]
        assert ranks == sorted(ranks), panel["key"]

    kpg = joined(payload)
    seen = []
    for step in kpg["steps"]:
        if not seen or seen[-1] != step["epoch"]:
            seen.append(step["epoch"])
    assert seen == ["Paleocene", "Eocene", "Oligocene", "Miocene",
                    "Pliocene", "Pleistocene", "Holocene"]


def test_the_epoch_is_the_same_under_both_calibrations(payload):
    """It is a secular fact, read off the occurrence's own age, so the
    calibration cannot move it. If these ever differ, an epoch is being
    derived from a young-earth date by mistake."""
    kpg, nq = both(payload)
    assert [s["epoch"] for s in kpg["steps"]] == [s["epoch"]
                                                  for s in nq["steps"]]


def test_the_page_has_the_search_tag_the_server_asks_for():
    text = PAGE.read_text(encoding="utf-8")
    match = re.search(r'<meta name="claude:search" content="([^"]+)">', text)
    assert match, "the claude:search tag is missing"
    assert len(match.group(1)) < 600
    assert "\n" not in match.group(1)
    assert text.index("<title>") < text.index('name="claude:search"')


# -------------------------------------------------------- the two timelines

def test_the_page_carries_both_chronologies(payload):
    assert [c["key"] for c in payload["chronologies"]] == ["masoretic",
                                                           "septuagint"]
    assert [c["provisional"] for c in payload["chronologies"]] == [False, True]
    assert [p["key"] for p in payload["panels"]] == [
        "masoretic-kpg", "masoretic-nq",
        "septuagint-kpg", "septuagint-nq"]


def test_the_masoretic_set_is_the_one_the_page_opens_on(payload):
    """It is the package default and the only non-provisional one, so it
    cannot be the second tab."""
    assert payload["chronologies"][0]["key"] == "masoretic"
    assert payload["panels"][0]["chronology"] == "masoretic"


def test_the_septuagint_is_labelled_provisional_wherever_it_appears():
    """presets.json marks it provisional and says the figures need
    confirming. A toggle that offered the two as equals would be the page
    quietly promoting an unsettled chronology."""
    text = " ".join(PAGE.read_text(encoding="utf-8").split())
    assert "Provisional" in text
    assert "Masoretic set is the one to quote" in text
    assert "provisional" in text.lower()


def test_the_four_panels_share_one_cell_and_step_table(payload):
    """The mapping is monotone, so a chronology or a contact moves the dates
    and nothing else: the same cells, in the same order, entered in the same
    order. Four copies of the taxon names would be four chances to disagree,
    and about 100 KB."""
    assert len(payload["cells"]) == 513
    assert len(payload["steps"]) == 81
    for panel in payload["panels"]:
        assert "cells" not in panel and "steps" not in panel
        assert len(panel["cellAges"]) == 513
        assert len(panel["cellBrackets"]) == 513
        assert len(panel["stepAges"]) == 81
        assert len(panel["stepDays"]) == 81
        assert len(panel["stepAfters"]) == 81


def test_the_chronology_moves_the_dates_and_only_the_dates(payload):
    masoretic, septuagint = payload["panels"][0], payload["panels"][2]
    assert masoretic["boundary"] == septuagint["boundary"] == "kpg"
    assert masoretic["cellAges"] != septuagint["cellAges"]
    assert masoretic["stepAges"] != septuagint["stepAges"]
    # Everything read off the secular record is untouched by it.
    assert masoretic["pairs"] == septuagint["pairs"]
    assert masoretic["in_flood"] == septuagint["in_flood"]
    assert [r["cells"] for r in masoretic["regions"]] == [
        r["cells"] for r in septuagint["regions"]]


def test_the_cline_survives_the_chronology(payload):
    """The direction is the result; the magnitude is not. Under the
    Septuagint the same five regions keep the same order and the leading
    edges close from 313.1 years to 186.7."""
    def edges(panel):
        return [(r["region"], r["earliest"]) for r in panel["regions"]]

    masoretic, septuagint = payload["panels"][0], payload["panels"][2]
    assert [r for r, _ in edges(masoretic)] == [r for r, _
                                                in edges(septuagint)]
    for panel, span in ((masoretic, 313.1), (septuagint, 186.7)):
        ages = [a for _, a in edges(panel)]
        assert ages == sorted(ages, reverse=True), panel["key"]
        assert round(max(ages) - min(ages), 1) == span, panel["key"]


def test_the_septuagint_puts_the_flood_a_thousand_years_earlier(payload):
    masoretic, septuagint = payload["panels"][0], payload["panels"][2]
    assert masoretic["flood_end_age"] == pytest.approx(4399.0)
    assert septuagint["flood_end_age"] == pytest.approx(5323.0)


def test_numbers_that_move_with_the_chronology_are_filled_by_script():
    """A toggle that left "313.1 years apart" standing over a Septuagint map
    would be worse than no toggle. Every figure that depends on the
    chronology is a data-fill span, not text in the HTML."""
    text = PAGE.read_text(encoding="utf-8")
    body = re.sub(r"<script.*?</script>", "", text, flags=re.S)
    flat = " ".join(re.sub(r"<style.*?</style>", "", body, flags=re.S).split())
    names = set(re.findall(r'data-fill="([a-zA-Z]+)"', text))
    assert names == {"cellBracket", "bracketShare", "pairBracket",
                     "spreadKpg", "spreadNq", "spreadNqDays"}
    # The prose must not also hard-code the Masoretic values.
    for stale in ["313.1 years apart", "377 young-earth years",
                  "the median is 251", "2,021-year window"]:
        assert stale not in flat, stale


def test_an_epoch_does_not_move_with_the_chronology(payload):
    """It is read off the secular age, which no chronology touches. This is
    the same invariant the shared step table rests on."""
    assert all(s["epoch"] for s in payload["steps"])
    assert all(c["epoch"] for c in payload["cells"])
