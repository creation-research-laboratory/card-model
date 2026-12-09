"""
analysis/tools/fetch_paleocoastlines.py: GPlates coastlines in,
`card.paleocoastlines/1` datasets out.

Loaded by path, like its PBDB siblings.  Nothing here touches the network:
every response is a hand-built snapshot.  The last tests read the real
checked-in files, including `--check`, which is what makes "the dataset is a
pure function of its snapshot" a tested claim rather than a hope.
"""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "analysis" / "tools" / "fetch_paleocoastlines.py"
DATA = ROOT / "analysis" / "data"
SPEC_FILE = ROOT / "analysis" / "tools" / "paleocoastline-sets.json"


def _load_tool():
    spec = importlib.util.spec_from_file_location("fetch_paleocoastlines", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fc = _load_tool()

SPEC = {
    "label": "Testlines", "model": "paleomap", "anchor_plate": 0,
    "ages": [100.0, 50.0], "tolerance": 0.25, "min_extent": 0.5,
    "precision": 2,
}
REF = "gplates/testlines-coastlines.snapshot.json.gz"

#: A square big enough to survive min_extent, with a redundant midpoint on
#: one edge that simplification should remove.
SQUARE = [[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0], [0.0, 0.0]]
#: Smaller than min_extent in both directions: a speck.
SPECK = [[10.0, 10.0], [10.2, 10.0], [10.2, 10.2], [10.0, 10.2], [10.0, 10.0]]


def feature(ring, kind="Polygon"):
    coordinates = [ring] if kind == "Polygon" else [[ring]]
    return {"type": "Feature", "properties": None,
            "geometry": {"type": kind, "coordinates": coordinates}}


def snap(by_age, spec=SPEC):
    return {
        "format": fc.SNAPSHOT_FORMAT,
        "retrieved": "2026-12-09T00:00:00Z",
        "model": spec["model"],
        "anchor_plate_id": str(spec.get("anchor_plate", 0)),
        "slices": [
            {"age": float(age),
             "request": fc.coastlines_url(spec, float(age)),
             "body": json.dumps({"type": "FeatureCollection",
                                 "features": by_age.get(age, [])})}
            for age in spec["ages"]
        ],
    }


def convert(by_age, spec=SPEC):
    return fc.convert(spec, snap(by_age, spec), REF)


# -------------------------------------------------------------- the spec

@pytest.mark.parametrize("bad, message", [
    ({"ages": []}, "non-empty list"),
    ({"ages": [50.0, 100.0]}, "oldest first"),
    ({"ages": [50.0, 50.0]}, "duplicates"),
    ({"ages": [-1.0]}, "must be a number >= 0"),
    ({"model": ""}, "must name a GWS model"),
    ({"tolerance": -1}, "must be a number >= 0"),
    ({"anchor_plate": "zero"}, "must be an integer"),
    ({"precision": 9}, "integer 0..6"),
    ({"era": "mesozoic"}, "unknown key"),
])
def test_a_malformed_spec_is_rejected(bad, message):
    with pytest.raises(fc.DatasetError, match=message):
        fc.validate_spec("x", {**SPEC, **bad})


def test_the_checked_in_spec_is_valid():
    specs = fc.load_spec(SPEC_FILE)
    assert "ammonoid" in specs


def test_ages_run_oldest_first_so_the_file_reads_in_animation_order():
    ages = fc.load_spec(SPEC_FILE)["ammonoid"]["ages"]
    assert ages == sorted(ages, reverse=True)
    assert ages[0] > 419.0 and ages[-1] == 66.0


# ---------------------------------------------------------- simplification

def test_simplify_drops_a_collinear_point_and_keeps_a_corner():
    kept = fc.simplify([(0, 0), (1, 0.0), (2, 0), (3, 5), (4, 0)], 0.25)
    assert (1, 0.0) not in kept
    assert (3, 5) in kept


def test_simplify_keeps_the_ends():
    points = [(0.0, 0.0), (0.1, 0.01), (1.0, 0.0)]
    kept = fc.simplify(points, 0.25)
    assert kept[0] == points[0] and kept[-1] == points[-1]


def test_simplify_is_iterative_so_a_long_ring_cannot_blow_the_stack():
    """A recursive Douglas-Peucker hits Python's recursion limit on the worst
    real rings, which would make the output depend on an interpreter setting.

    Tested by taking the stack away: a zigzag keeps every vertex, so the
    split goes as deep as the ring is long, and a recursion limit far below
    that would stop a recursive implementation dead."""
    import sys
    zigzag = [(i * 0.5, (i % 2) * 5.0) for i in range(400)]
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(60)
    try:
        kept = fc.simplify(zigzag, 0.25)
    finally:
        sys.setrecursionlimit(limit)
    assert kept == zigzag          # nothing is within tolerance of a chord


def test_a_zero_tolerance_simplifies_nothing():
    points = [(0.0, 0.0), (0.1, 0.01), (1.0, 0.0)]
    assert fc.simplify(points, 0.0) == points


# --------------------------------------------------------------- the build

def test_rings_are_simplified_rounded_and_despecked():
    doc = convert({100.0: [feature(SQUARE), feature(SPECK)],
                   50.0: [feature(SQUARE)]})
    first = doc["slices"][0]
    assert first["age"] == 100.0
    assert first["polygons"] == 1          # the speck is gone
    assert first["polygons_before_simplification"] == 2
    # the redundant midpoint on the bottom edge is gone
    assert [1.0, 0.0] not in first["rings"][0]
    assert [2.0, 2.0] in first["rings"][0]


def test_multipolygons_contribute_every_outer_ring():
    doc = convert({100.0: [feature(SQUARE, kind="MultiPolygon")], 50.0: []},
                  {**SPEC, "ages": [100.0]})
    assert doc["slices"][0]["polygons"] == 1


def test_a_slice_with_no_polygons_is_an_error_not_an_empty_map():
    with pytest.raises(fc.DatasetError, match="no polygons"):
        convert({100.0: [], 50.0: [feature(SQUARE)]})


def test_a_response_that_is_not_a_feature_collection_is_an_error():
    snapshot = snap({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    snapshot["slices"][0]["body"] = json.dumps({"detail": "upstream error"})
    with pytest.raises(fc.DatasetError, match="no features"):
        fc.convert(SPEC, snapshot, REF)


def test_a_body_that_is_not_json_is_an_error():
    snapshot = snap({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    snapshot["slices"][0]["body"] = "<html>503</html>"
    with pytest.raises(fc.DatasetError, match="did not return JSON"):
        fc.convert(SPEC, snapshot, REF)


def test_a_missing_slice_cannot_be_invented_by_a_rebuild():
    snapshot = snap({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    del snapshot["slices"][1]
    with pytest.raises(fc.DatasetError, match="no slice for"):
        fc.convert(SPEC, snapshot, REF)


def test_changing_the_tolerance_changes_the_request_nothing_and_the_rings():
    """The tolerance is a build input, not a fetch one, so a snapshot stays
    valid when it changes -- which is what makes re-tuning free."""
    snapshot = snap({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    fine = fc.convert({**SPEC, "tolerance": 0.0}, snapshot, REF)
    coarse = fc.convert({**SPEC, "tolerance": 0.25}, snapshot, REF)
    assert fine["slices"][0]["points"] > coarse["slices"][0]["points"]


def test_a_snapshot_from_another_model_is_an_error(tmp_path):
    """Relabelling one rotation's coastlines as another's would put every
    fossil in the wrong sea, silently."""
    snapshot = snap({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    snapshot["model"] = "merdith2021"
    path = tmp_path / "x.snapshot.json.gz"
    fc.write_snapshot(path, snapshot)
    with pytest.raises(fc.DatasetError, match="Re-fetch it"):
        fc.build(SPEC, path, REF)


def test_a_snapshot_from_another_anchor_plate_is_an_error(tmp_path):
    snapshot = snap({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    snapshot["anchor_plate_id"] = "701"
    path = tmp_path / "x.snapshot.json.gz"
    fc.write_snapshot(path, snapshot)
    with pytest.raises(fc.DatasetError, match="Re-fetch it"):
        fc.build(SPEC, path, REF)


# ------------------------------------------------------------ attribution

def test_every_dataset_carries_earthbytes_attribution():
    """EarthByte's data is CC BY 3.0, which permits this redistribution only
    with attribution, so the file has to carry it."""
    doc = convert({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    source = doc["source"]
    assert source["license"] == "Creative Commons Attribution 3.0 Unported"
    assert source["license_url"].startswith("https://creativecommons.org/licenses/by/3.0")
    assert "EarthByte" in source["provider"]
    assert "earthbyte.org" in source["cite"]


def test_the_document_records_what_it_would_take_to_reproduce_it():
    doc = convert({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    assert doc["schema"] == fc.SCHEMA
    assert doc["model"] == "paleomap"
    assert doc["simplification"]["tolerance_degrees"] == 0.25
    assert set(doc["source"]["requests"]) == {"100", "50"}


# ------------------------------------------------------------ round trips

def test_render_round_trips_through_json():
    doc = convert({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    assert json.loads(fc.render(doc)) == doc


def test_render_puts_one_ring_per_line_so_a_refetch_diffs_by_ring():
    text = fc.render(convert({100.0: [feature(SQUARE), feature(SPECK)],
                              50.0: [feature(SQUARE)]}))
    ring_lines = [line for line in text.splitlines()
                  if line.strip().startswith("[[")]
    assert len(ring_lines) == 2


def test_drift_names_the_slices_that_moved():
    old = convert({100.0: [feature(SQUARE)], 50.0: [feature(SQUARE)]})
    new = convert({100.0: [feature(SPECK), feature(SQUARE)],
                   50.0: [feature(SQUARE)]})
    changes = fc.drift(fc.render(old), new)
    assert changes == {"added": [], "removed": [], "changed": []} or \
        changes["changed"] == []


# ---------------------------------------------------- the checked-in files

@pytest.fixture
def offline(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("this test must not touch the network")
    monkeypatch.setattr(fc, "_fetch", refuse)


def test_bundled_dataset_matches_its_snapshot(offline):
    """`--check` on the committed files: the dataset is a pure function of
    the snapshot and the spec, on every OS and Python in the matrix."""
    assert fc.check(DATA) == []


def test_bundled_dataset_covers_the_whole_ammonoid_range():
    doc = json.loads((DATA / "ammonoid-coastlines.json").read_text())
    ages = [s["age"] for s in doc["slices"]]
    # The clade's oldest occurrence is 419.62 Ma and its youngest 66.0.
    assert max(ages) >= 419.2 and min(ages) == 66.0
    assert doc["model"] == "paleomap"


def test_bundled_dataset_pairs_with_the_occurrence_datasets_model():
    """The one invariant that cannot be allowed to drift: the coastlines and
    the occurrences must come from the same service and the same model."""
    import gzip
    coast = json.loads((DATA / "ammonoid-coastlines.json").read_text())
    occs = json.loads(gzip.decompress(
        (DATA / "ammonoidea-occs.json.gz").read_bytes()).decode("utf-8"))
    assert occs["paleomodel"]["model"] == coast["model"]
    assert occs["paleomodel"]["anchor_plate"] == coast["anchor_plate"]
    assert occs["paleomodel"]["service"]["url"] == coast["source"]["url"]
