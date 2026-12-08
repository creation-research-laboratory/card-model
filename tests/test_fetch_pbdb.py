"""
web/tools/fetch_pbdb.py: PBDB responses in, `card.ranges/1` datasets out.

The tool lives outside the package (PBDB is the front end's concern, not the
model's), so it is loaded by path, the way `bridge.py` is meant to be. Nothing
here touches the network: every response is a hand-built snapshot, and the
tests that cover fetching replace `_fetch`.

The last two tests read the real checked-in datasets. One is `--check`, run on
every OS and Python in the matrix, which is what makes "the dataset is a pure
function of its snapshot" a tested claim rather than a hope. The other pins the
counts that fossil_series_plan.md section 2 is built on.
"""

import importlib.util
import json
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "web" / "tools" / "fetch_pbdb.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("fetch_pbdb", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fp = _load_tool()

SPEC = {
    "label": "Testclade", "taxon_id": "txn:1", "taxon_name": "Testclade",
    "class": "Testclass", "rank": "species", "group_rank": "family",
    "clade_extinct": False,
}
REF = "pbdb/testclade.snapshot.json.gz"


def rec(name, oid, **fields):
    """A PBDB species record; a field passed as None is left out."""
    record = {"oid": oid, "rnk": 3, "nam": name, "fml": "Fam", "odl": "Ord",
              "noc": 4, "ext": "0", "fea": 20.0, "fla": 15.0, "lea": 10.0, "lla": 5.0}
    record.update(fields)
    return {k: v for k, v in record.items() if v is not None}


def taxon_record(spec=SPEC, **fields):
    record = {"oid": spec["taxon_id"], "nam": spec["taxon_name"],
              "cll": spec.get("class"), "ext": "0"}
    record.update(fields)
    return record


def snap(records, spec=SPEC, taxon=None):
    return {
        "format": fp.SNAPSHOT_FORMAT,
        "retrieved": "2026-12-07T00:00:00Z",
        "taxon_request": fp.taxon_url(spec),
        "taxon_body": json.dumps({"records": [taxon or taxon_record(spec)]}),
        "list_request": fp.list_url(spec),
        "list_body": json.dumps({"data_license": "Creative Commons CC0",
                                 "records": records}),
    }


def convert(records, spec=SPEC, taxon=None):
    return fp.convert(spec, snap(records, spec, taxon), REF)


# ------------------------------------------------------------- filtering

def test_keeps_accepted_dated_rows_and_counts_what_it_drops():
    doc = convert([
        rec("Aus aus", "txn:10"),
        rec("Aus bus", "txn:11", tdf="subjective synonym of"),
        rec("Aus cus", "txn:12", tdf="nomen dubium"),
        rec("Aus dus", "txn:13", fea=None),
        rec("Aus", "txn:14", rnk=5),
    ])
    assert [row["label"] for row in doc["intervals"]] == ["Aus aus"]
    assert doc["filtering"] == {
        "records": 5,
        "dropped": {"no appearance data": 1, "nomen dubium": 1,
                    "not at species rank": 1, "subjective synonym of": 1},
        "kept": 1,
    }


def test_bounds_are_copied_verbatim():
    """No range is chosen and nothing is rounded; an int stays an int."""
    row = convert([rec("Aus aus", "txn:10", fea=20.45, fla=16.9,
                       lea=11.63, lla=0)])["intervals"][0]
    assert row == {"id": "txn:10", "label": "Aus aus", "group": "Fam",
                   "fad_early": 20.45, "fad_late": 16.9, "lad_early": 11.63,
                   "lad_late": 0, "occurrences": 4, "extant": False}
    assert isinstance(row["lad_late"], int)


def test_inconsistent_brackets_are_dropped_and_named():
    """PBDB's brackets satisfy fea >= fla >= lla and fea >= lea >= lla by
    construction, so a row that does not is corrupt."""
    doc = convert([rec("Bad", "txn:10", fea=10.0, fla=15.0), rec("Good", "txn:11")])
    assert [row["label"] for row in doc["intervals"]] == ["Good"]
    assert doc["filtering"]["dropped"] == {"inconsistent appearance brackets": 1}
    assert doc["review"]["inconsistent_brackets"] == ["Bad"]


def test_unassigned_groups_are_null():
    doc = convert([
        rec("A", "txn:10"),
        rec("B", "txn:11", fml="NO_FAMILY_SPECIFIED"),
        rec("C", "txn:12", fml=None),
        # Placed directly in the clade: PBDB reports the clade's own name.
        rec("D", "txn:13", fml="Testclade"),
    ])
    assert [row["group"] for row in doc["intervals"]] == ["Fam", None, None, None]
    assert (doc["summary"]["groups"], doc["summary"]["ungrouped"]) == (1, 3)


def test_group_rank_picks_the_field():
    doc = convert([rec("A", "txn:10")], spec=dict(SPEC, group_rank="order"))
    assert doc["intervals"][0]["group"] == "Ord"


# -------------------------------------------------------------- extancy

def test_extant_flag_has_three_states():
    doc = convert([rec("A", "txn:10", ext="1", lea=0.0117, lla=0),
                   rec("B", "txn:11", ext="0"),
                   rec("C", "txn:12", ext=None)])
    assert [row["extant"] for row in doc["intervals"]] == [True, False, None]


def test_clade_extinct_overrides_every_row_and_says_so():
    """The Ammonoidea case: PBDB flags a Jurassic genus, and the clade itself,
    as living."""
    spec = dict(SPEC, clade_extinct=True)
    doc = convert([rec("Ludwigia", "txn:10", ext="1", fea=184.2, fla=170.9,
                       lea=170.9, lla=168.2),
                   rec("Other", "txn:11")],
                  spec=spec, taxon=taxon_record(spec, ext="1"))
    assert all(row["extant"] is False for row in doc["intervals"])
    assert doc["review"]["extant_overridden"] == ["Ludwigia"]
    assert doc["review"]["clade_extant_overridden"] is True
    # Overridden before review, so it is not also reported as a contradiction.
    assert doc["review"]["extant_with_pre_quaternary_lad"] == []


def test_review_lists_but_never_corrects():
    """The rule cannot tell a bad flag from a living taxon with an old record
    (Elseya lavarackorum was described from fossils before it was found
    alive), so a flagged row is reported and left as PBDB has it."""
    doc = convert([
        rec("Living recent", "txn:10", ext="1", fea=1.0, fla=0.5, lea=0.0117, lla=0),
        rec("Living old record", "txn:11", ext="1", fea=20.0, fla=15.0, lea=15.98, lla=11.63),
        rec("Extinct open", "txn:12", fea=0.5, fla=0.129, lea=0.0117, lla=0),
        rec("Dup", "txn:13"),
        rec("Dup", "txn:14"),
    ])
    review = doc["review"]
    assert review["extant_with_pre_quaternary_lad"] == ["Living old record"]
    assert review["extinct_with_lad_open_to_present"] == ["Extinct open"]
    assert review["duplicate_labels"] == ["Dup"]
    rows = {row["id"]: row for row in doc["intervals"]}
    assert rows["txn:11"]["extant"] is True
    assert [row["id"] for row in doc["intervals"] if row["label"] == "Dup"] == ["txn:13", "txn:14"]


# --------------------------------------------------------------- the guard

def test_id_must_resolve_to_the_named_clade():
    with pytest.raises(fp.DatasetError, match="resolves to"):
        convert([rec("A", "txn:10")], taxon=taxon_record(nam="Something else"))


def test_class_mismatch_is_reported_as_a_likely_homonym():
    """txn:43230 and txn:328308 are both 'Proboscidea'; only the class differs."""
    spec = dict(SPEC, taxon_id="txn:43230", taxon_name="Proboscidea", **{"class": "Mammalia"})
    with pytest.raises(fp.DatasetError, match="homonyms"):
        convert([rec("A", "txn:10")], spec=spec, taxon=taxon_record(spec, cll="Insecta"))


@pytest.mark.parametrize("change, message", [
    ({"colour": "red"}, "unknown key"),
    ({"taxon_id": "Proboscidea"}, "homonyms"),
    ({"rank": "family"}, "rank must be"),
    ({"rank": "genus", "group_rank": "genus"}, "must be above"),
    ({"clade_extinct": "yes"}, "true or false"),
])
def test_spec_is_validated(change, message):
    with pytest.raises(fp.DatasetError, match=message):
        fp.validate_spec("x", dict(SPEC, **change))


# ---------------------------------------------------------------- output

def test_render_round_trips_with_one_interval_per_line():
    doc = convert([rec("Aus aus", "txn:10"), rec("Bus bus", "txn:11")])
    text = fp.render(doc)
    assert json.loads(text) == doc
    assert text == fp.render(doc)
    assert sum(1 for line in text.splitlines() if line.lstrip().startswith('{"id"')) == 2
    assert text.endswith("]\n}\n")
    assert json.loads(fp.render(convert([])))["intervals"] == []


def _write_dataset_dir(root: Path, spec=SPEC, records=None):
    (root / fp.SPEC_NAME).write_text(json.dumps({"datasets": {"testclade": spec}}))
    out, snap_path, ref = fp.paths_for(root, "testclade")
    fp.write_snapshot(snap_path, snap(records or [rec("Aus aus", "txn:10")], spec))
    out.write_text(fp.build(spec, snap_path, ref), encoding="utf-8")
    return out


@pytest.fixture
def offline(monkeypatch):
    def refuse(url):
        raise AssertionError(f"tried to fetch {url}")
    monkeypatch.setattr(fp, "_fetch", refuse)


def test_check_passes_on_a_fresh_build_without_the_network(tmp_path, offline):
    _write_dataset_dir(tmp_path)
    assert fp.check(tmp_path) == []
    assert fp.main(["--check", "--data-dir", str(tmp_path)]) == 0


def test_check_catches_a_hand_edit(tmp_path, offline):
    out = _write_dataset_dir(tmp_path)
    out.write_text(out.read_text().replace('"Aus aus"', '"Aus edited"'))
    assert any("stale" in p for p in fp.check(tmp_path))
    assert fp.main(["--check", "--data-dir", str(tmp_path)]) == 1


def test_check_catches_a_spec_change_a_rebuild_cannot_satisfy(tmp_path, offline):
    _write_dataset_dir(tmp_path)
    (tmp_path / fp.SPEC_NAME).write_text(json.dumps(
        {"datasets": {"testclade": dict(SPEC, rank="genus")}}))
    assert any("Re-fetch" in p for p in fp.check(tmp_path))


def test_check_catches_files_without_a_spec_entry(tmp_path, offline):
    _write_dataset_dir(tmp_path)
    (tmp_path / "stray-pbdb.json").write_text("{}")
    assert fp.check(tmp_path) == ["stray-pbdb.json: not in pbdb-datasets.json"]


def test_rebuild_is_offline_and_restores_a_stale_file(tmp_path, offline):
    out = _write_dataset_dir(tmp_path)
    good = out.read_text()
    out.write_text("{}")
    assert fp.main(["--rebuild", "--data-dir", str(tmp_path)]) == 0
    assert out.read_text() == good


def test_a_variant_goes_to_out_with_its_own_snapshot(tmp_path, monkeypatch):
    _write_dataset_dir(tmp_path)
    genus = rec("Aus", "txn:20", rnk=5)
    bodies = {
        "single.json": json.dumps({"records": [taxon_record()]}),
        "list.json": json.dumps({"data_license": "Creative Commons CC0", "records": [genus]}),
    }
    monkeypatch.setattr(fp, "_fetch", lambda url: next(b for k, b in bodies.items() if k in url))
    variant = tmp_path / "variants" / "testclade-genus.json"
    variant.parent.mkdir()
    status = fp.main(["testclade", "--rank", "genus", "--group-rank", "order",
                      "--out", str(variant), "--data-dir", str(tmp_path)])
    assert status == 0
    doc = json.loads(variant.read_text())
    assert (doc["rank"], doc["group_rank"], doc["filtering"]["kept"]) == ("genus", "order", 1)
    assert doc["source"]["snapshot"] == "testclade-genus.snapshot.json.gz"
    assert (variant.parent / "testclade-genus.snapshot.json.gz").exists()
    # The checked-in dataset is untouched.
    assert fp.check(tmp_path) == []


def test_a_variant_without_out_is_refused(tmp_path, offline):
    _write_dataset_dir(tmp_path)
    assert fp.main(["testclade", "--rank", "genus", "--data-dir", str(tmp_path)]) == 2


# ----------------------------------------------------- the bundled files

def test_bundled_datasets_match_their_snapshots(offline):
    assert fp.check(fp.DATA) == []


def _bundled(key):
    return json.loads((fp.DATA / f"{key}-pbdb.json").read_text(encoding="utf-8"))


def test_bundled_datasets_pin_the_plans_counts():
    """The numbers fossil_series_plan.md section 2 was measured on. A
    re-fetch is expected to move them; when it does, the plan's measurements
    have to be redone against the new data, which is why they are pinned."""
    proboscidea = _bundled("proboscidea")
    assert proboscidea["source"]["taxon_id"] == "txn:43230"
    assert proboscidea["filtering"]["kept"] == 217
    assert proboscidea["summary"]["extant"] == 3
    assert "Mammut americanum" in proboscidea["review"]["extinct_with_lad_open_to_present"]

    testudines = _bundled("testudines")
    assert testudines["filtering"]["kept"] == 1055
    assert testudines["summary"]["extant"] == 113
    flagged = testudines["review"]["extant_with_pre_quaternary_lad"]
    assert len(flagged) == 10
    assert {"Lytoloma jeanesii", "Elseya lavarackorum"} <= set(flagged)

    ammonoidea = _bundled("ammonoidea")
    assert (ammonoidea["rank"], ammonoidea["group_rank"]) == ("genus", "order")
    assert ammonoidea["filtering"]["kept"] == 2836
    assert ammonoidea["summary"]["one_bin"] == 1083
    assert ammonoidea["review"]["clade_extant_overridden"] is True
    assert ammonoidea["review"]["extant_overridden"] == ["Baculites", "Ludwigia"]
