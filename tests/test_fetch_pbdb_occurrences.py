"""
analysis/tools/fetch_pbdb_occurrences.py: PBDB occurrences in,
`card.occurrences/1` datasets out.

The tool lives outside the package (PBDB is the analysis's concern, not the
model's), so it is loaded by path, the way `test_fetch_pbdb.py` loads its
sibling. Nothing here touches the network: every response is a hand-built
snapshot, and the tests that cover fetching replace `_fetch`.

The last tests read the real checked-in dataset. One is `--check`, run on every
OS and Python in the matrix, which is what makes "the dataset is a pure
function of its snapshot" a tested claim rather than a hope. The others pin the
counts that proboscidea_migration_plan.md sections 2.2 and 2.8 are built on.
"""

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "analysis" / "tools" / "fetch_pbdb_occurrences.py"
DATA = ROOT / "analysis" / "data"
SPEC_FILE = ROOT / "analysis" / "tools" / "pbdb-occurrence-datasets.json"


def _load_tool():
    spec = importlib.util.spec_from_file_location("fetch_pbdb_occurrences", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fp = _load_tool()

SPEC = {
    "label": "Testclade", "taxon_id": "txn:1", "taxon_name": "Testclade",
    "class": "Testclass", "rank": "species",
    "continents": ["AFR", "NOA"], "basis_excluded": ["P"], "cell_degrees": 2,
}
REF = "pbdb/testclade-occs.snapshot.json.gz"

#: Points comfortably inside the boxes of the two continents SPEC fetches.
IN_AFR = {"lat": "0.0", "lng": "20.0"}
IN_NOA = {"lat": "40.0", "lng": "-100.0"}


def occ(oid, name="Genus species", **fields):
    """A PBDB occurrence record; a field passed as None is left out."""
    record = {"oid": oid, "rnk": 3, "tna": name, "tid": "txn:9",
              "idg": name.split()[0], "ids": name.split()[1],
              "prc": "MS", "cc2": "ZA", "eag": 10.0, "lag": 5.0,
              "oei": "Tortonian"}
    record.update(IN_AFR)
    record.update(fields)
    return {k: v for k, v in record.items() if v is not None}


def taxon_record(spec=SPEC, **fields):
    record = {"oid": spec["taxon_id"], "nam": spec["taxon_name"],
              "cll": spec.get("class")}
    record.update(fields)
    return record


def snap(by_continent, spec=SPEC, taxon=None):
    """A snapshot from {continent: [records]}; missing continents get none."""
    return {
        "format": fp.SNAPSHOT_FORMAT,
        "retrieved": "2026-12-09T00:00:00Z",
        "taxon_request": fp.taxon_url(spec),
        "taxon_body": json.dumps({"records": [taxon or taxon_record(spec)]}),
        "lists": {
            continent: {
                "request": fp.occs_url(spec, continent),
                "body": json.dumps({"data_license": "Creative Commons CC0",
                                    "records": by_continent.get(continent, [])}),
            }
            for continent in spec["continents"]
        },
    }


def convert(by_continent, spec=SPEC, taxon=None):
    return fp.convert(spec, snap(by_continent, spec, taxon), REF)


# ------------------------------------------------------------- the filters

def test_keeps_identified_species_and_counts_what_it_drops():
    doc = convert({"AFR": [
        occ("occ:1"),
        occ("occ:2", rnk=5, ids=None),                      # genus-rank accepted name
        occ("occ:3", ids="sp."),                            # no species epithet
        occ("occ:4", prc="P1"),                             # political-unit basis
        occ("occ:5", lat="47.0", lng="7.1"),                # Europe, fetched as AFR
        occ("occ:6", eag=1.0, lag=2.0),                     # bracket runs backwards
    ]})
    assert doc["filtering"]["records"] == 6
    assert doc["filtering"]["kept"] == 1
    assert doc["filtering"]["dropped"] == {
        "accepted name not at species rank": 1,
        "not identified to species": 1,
        "coordinate basis based on political unit": 1,
        "coordinates outside their continent": 1,
        "age bracket runs backwards": 1,
    }
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1"]


def test_subspecies_rank_counts_as_a_species_identification():
    doc = convert({"AFR": [occ("occ:1", rnk=2, ids="subspecies")]})
    assert doc["filtering"]["kept"] == 1


def test_unknown_basis_is_kept_and_counted():
    """533 of Africa's species rows have no basis; dropping them would delete
    most of the continent, so absence of the field is not a filter."""
    # PBDB writes a missing basis as '_', keeping `prc` two characters wide.
    doc = convert({"AFR": [occ("occ:1", prc=None), occ("occ:2", prc="_4")]})
    assert doc["filtering"]["kept"] == 2
    assert doc["summary"]["basis"] == {fp.UNKNOWN: 2}
    assert doc["summary"]["precision"] == {fp.UNKNOWN: 1, "4": 1}
    assert doc["review"]["unknown_basis"] == 2


def test_basis_and_precision_are_split_apart():
    doc = convert({"AFR": [occ("occ:1", prc="LM")]})
    row = doc["occurrences"][0]
    assert (row["basis"], row["precision"]) == ("L", "M")


def test_a_basis_code_pbdb_does_not_use_is_unknown_not_an_error():
    doc = convert({"AFR": [occ("occ:1", prc="ZS")]})
    assert doc["occurrences"][0]["basis"] == fp.UNKNOWN
    assert doc["occurrences"][0]["precision"] == "S"


def test_degree_precision_is_kept_because_a_degree_fits_a_two_degree_cell():
    doc = convert({"AFR": [occ("occ:1", prc="MD")]})
    assert doc["filtering"]["kept"] == 1
    assert doc["summary"]["precision"] == {"D": 1}


@pytest.mark.parametrize("continent, lat, lng, inside", [
    ("NOA", 40.0, -100.0, True),
    ("NOA", 57.2, -170.3, True),     # the Pribilof Islands, correctly entered
    ("NOA", 47.0, 7.1, False),       # occ:1601057 as PBDB actually holds it
    ("AFR", -34.0, 18.0, True),
    ("AFR", 47.0, 7.1, False),
    ("ASI", 16.0, 54.0, True),       # Oman: PBDB's ASI reaches Arabia
])
def test_continent_boxes_accept_the_continent_and_reject_the_rest(
        continent, lat, lng, inside):
    assert fp.in_continent_box(continent, lat, lng) is inside


def test_an_unboxed_continent_code_passes_rather_than_emptying_a_dataset():
    assert fp.in_continent_box("XXX", 0.0, 0.0) is True


def test_coordinates_outside_their_continent_are_dropped_and_named():
    doc = convert({"NOA": [occ("occ:bad", cc2="US", lat="47.0", lng="7.1")]})
    assert doc["filtering"]["kept"] == 0
    assert doc["review"]["coordinates_outside_continent"] == [
        "occ:bad (US 47,7.1)"]


def test_continent_is_recorded_per_row_from_the_request_it_came_from():
    doc = convert({"AFR": [occ("occ:1")], "NOA": [occ("occ:2", **IN_NOA)]})
    assert {row["id"]: row["continent"] for row in doc["occurrences"]} == {
        "occ:1": "AFR", "occ:2": "NOA"}


def test_bounds_are_copied_verbatim():
    doc = convert({"AFR": [occ("occ:1", eag=13.82, lag=11.63)]})
    row = doc["occurrences"][0]
    assert (row["early"], row["late"]) == (13.82, 11.63)


def test_rows_are_sorted_by_id_so_a_refetch_diffs_by_row():
    doc = convert({"NOA": [occ("occ:9", **IN_NOA), occ("occ:1", **IN_NOA)]})
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1", "occ:9"]


def test_an_occurrence_in_two_continents_responses_is_an_error():
    with pytest.raises(fp.DatasetError, match="more than one"):
        convert({"AFR": [occ("occ:1")], "NOA": [occ("occ:1", **IN_NOA)]})


def test_a_non_numeric_coordinate_is_an_error_not_a_dropped_row():
    with pytest.raises(fp.DatasetError, match="not a number"):
        convert({"AFR": [occ("occ:1", lat="about 3 degrees")]})


# -------------------------------------------------------------- the review

def test_review_counts_what_needs_a_person():
    doc = convert({
        "AFR": [occ("occ:1", name="Aa one"), occ("occ:2", name="Aa one", cc2="KE")],
        "NOA": [occ("occ:3", name="Bb two", cc2="US", **IN_NOA)],
    })
    assert doc["review"]["taxa_in_one_country"] == 1          # Bb two
    assert doc["review"]["taxa_on_two_or_more_continents"] == []
    assert doc["summary"]["countries"] == 3


def test_a_taxon_on_two_continents_is_listed():
    doc = convert({"AFR": [occ("occ:1", name="Aa one")],
                   "NOA": [occ("occ:2", name="Aa one", **IN_NOA)]})
    assert doc["review"]["taxa_on_two_or_more_continents"] == ["Aa one"]


def test_summary_is_generated_so_it_cannot_disagree_with_the_rows():
    doc = convert({"AFR": [occ(f"occ:{i}", name=f"Aa s{i}") for i in range(4)]})
    assert doc["summary"]["taxa"] == 4
    assert doc["summary"]["by_continent"] == {"AFR": 4}
    assert sum(doc["summary"]["basis"].values()) == len(doc["occurrences"])
    assert doc["filtering"]["kept"] == len(doc["occurrences"])


def test_no_cell_derived_count_is_written():
    """A cell is a function of cell_degrees, and card.grid owns that."""
    doc = convert({"AFR": [occ("occ:1")]})
    generated = json.dumps({k: doc[k] for k in ("filtering", "summary", "review")})
    for forbidden in ("cell", "pairs", "distinct"):
        assert forbidden not in generated
    # The declared intent stays; it is not a count of anything.
    assert doc["cell_degrees"] == 2


# ------------------------------------------------------- the homonym guard

def test_id_must_resolve_to_the_named_clade():
    taxon = taxon_record(nam="Something else")
    with pytest.raises(fp.DatasetError, match="Check the id"):
        convert({"AFR": [occ("occ:1")]}, taxon=taxon)


def test_class_mismatch_is_reported_as_a_likely_homonym():
    """txn:43230 and txn:328308 are both Proboscidea; only the class differs,
    and the insect one has more occurrences."""
    taxon = taxon_record(cll="Insecta")
    with pytest.raises(fp.DatasetError, match="probably one"):
        convert({"AFR": [occ("occ:1")]}, taxon=taxon)


# ---------------------------------------------------------- the spec rules

@pytest.mark.parametrize("change, message", [
    ({"taxon_id": "Proboscidea"}, "must look like"),
    ({"rank": "family"}, "rank must be one of"),
    ({"continents": []}, "non-empty"),
    ({"continents": ["EARTH"]}, "unknown continent code"),
    ({"continents": ["NOA", "AFR"]}, "must be sorted"),
    ({"continents": ["AFR", "AFR"]}, "repeats a code"),
    ({"basis_excluded": "P"}, "must be a list"),
    ({"basis_excluded": ["Z"]}, "unknown code"),
    ({"basis_excluded": [fp.UNKNOWN]}, "unknown code"),
    ({"cell_degrees": 0}, "positive number"),
    ({"nonsense": 1}, "unknown key"),
])
def test_spec_is_validated(change, message):
    spec = dict(SPEC)
    spec.update(change)
    with pytest.raises(fp.DatasetError, match=message):
        fp.validate_spec("test", spec)


def test_spec_requires_every_key_but_class():
    spec = {k: v for k, v in SPEC.items() if k not in ("class", "rank")}
    with pytest.raises(fp.DatasetError, match=r"missing key\(s\) \['rank'\]"):
        fp.validate_spec("test", spec)


def test_the_checked_in_spec_is_valid():
    specs = fp.load_spec(SPEC_FILE)
    assert "proboscidea" in specs
    assert specs["proboscidea"]["taxon_id"] == "txn:43230"
    assert specs["proboscidea"]["continents"] == [
        "AFR", "ASI", "EUR", "NOA", "SOA"]


# ------------------------------------------------------- render and modes

def test_render_round_trips_with_one_occurrence_per_line():
    doc = convert({"AFR": [occ("occ:1"), occ("occ:2")]})
    text = fp.render(doc)
    assert json.loads(text) == json.loads(json.dumps(doc))
    body = text[text.index('"occurrences": ['):]
    assert body.count("\n    {") == 2


def test_render_handles_an_empty_dataset():
    doc = convert({})
    text = fp.render(doc)
    assert json.loads(text)["occurrences"] == []


def test_drift_reports_added_removed_and_changed():
    old = fp.render(convert({"AFR": [occ("occ:1"), occ("occ:2")]}))
    new = convert({"AFR": [occ("occ:2", eag=99.0), occ("occ:3")]})
    assert fp.drift(old, new) == {
        "added": ["occ:3 Genus species"],
        "removed": ["occ:1 Genus species"],
        "changed": ["occ:2 Genus species"],
    }


@pytest.fixture
def offline(monkeypatch):
    def refuse(url):
        raise AssertionError(f"this path must not touch the network: {url}")
    monkeypatch.setattr(fp, "_fetch", refuse)


@pytest.fixture
def fake_repo(tmp_path):
    """A data dir and spec laid out the way the real one is."""
    (tmp_path / "tools").mkdir()
    (tmp_path / "data" / fp.SNAPSHOT_DIR).mkdir(parents=True)
    (tmp_path / "tools" / fp.SPEC_NAME).write_text(
        json.dumps({"datasets": {"testclade": SPEC}}), encoding="utf-8")
    out, snap_path, ref = fp.paths_for(tmp_path / "data", "testclade")
    fp.write_snapshot(snap_path, snap({"AFR": [occ("occ:1")],
                                       "NOA": [occ("occ:2", **IN_NOA)]}))
    out.write_text(fp.build(SPEC, snap_path, ref), encoding="utf-8")
    return tmp_path / "data", out, snap_path


def test_check_passes_on_a_fresh_build_without_the_network(fake_repo, offline):
    data_dir, _, _ = fake_repo
    assert fp.check(data_dir) == []


def test_check_catches_a_hand_edit(fake_repo, offline):
    data_dir, out, _ = fake_repo
    out.write_text(out.read_text().replace('"kept": 2', '"kept": 7'))
    assert any("stale" in p for p in fp.check(data_dir))


def test_check_catches_a_spec_change_a_rebuild_cannot_satisfy(fake_repo, offline):
    data_dir, _, _ = fake_repo
    spec_path = data_dir.parent / "tools" / fp.SPEC_NAME
    changed = dict(SPEC, continents=["AFR", "ASI", "NOA"])
    spec_path.write_text(json.dumps({"datasets": {"testclade": changed}}))
    assert any("no list for" in p or "Re-fetch" in p for p in fp.check(data_dir))


def test_check_catches_files_without_a_spec_entry(fake_repo, offline):
    data_dir, _, _ = fake_repo
    (data_dir / "orphan-occs.json").write_text("{}")
    assert any("orphan-occs.json" in p for p in fp.check(data_dir))


def test_rebuild_is_offline_and_restores_a_stale_file(fake_repo, offline):
    data_dir, out, _ = fake_repo
    good = out.read_text()
    out.write_text("{}")
    code = fp.main(["testclade", "--rebuild", "--data-dir", str(data_dir)])
    assert code == 0
    assert out.read_text() == good


def test_a_variant_without_out_is_refused(fake_repo, offline):
    data_dir, _, _ = fake_repo
    code = fp.main(["testclade", "--continents", "AFR,ASI,EUR,NOA",
                    "--data-dir", str(data_dir)])
    assert code == 2


def test_a_variant_goes_to_out_with_its_own_snapshot(fake_repo, monkeypatch, tmp_path):
    data_dir, _, _ = fake_repo
    bodies = {}

    def fake_fetch(url):
        if "taxa/single" in url:
            return json.dumps({"records": [taxon_record()]})
        bodies[url] = True
        return json.dumps({"data_license": "Creative Commons CC0",
                           "records": [occ("occ:1")]})

    monkeypatch.setattr(fp, "_fetch", fake_fetch)
    out = tmp_path / "variant.json"
    code = fp.main(["testclade", "--basis-excluded", "", "--out", str(out),
                    "--data-dir", str(data_dir)])
    assert code == 0
    doc = json.loads(out.read_text())
    assert doc["filtering"]["basis_excluded"] == []
    assert out.with_name("variant.snapshot.json.gz").exists()


def test_mixing_out_with_a_mode_is_refused(fake_repo, offline, tmp_path):
    data_dir, _, _ = fake_repo
    code = fp.main(["testclade", "--check", "--out", str(tmp_path / "x.json"),
                    "--data-dir", str(data_dir)])
    assert code == 2


# --------------------------------------------------- the real checked-in data

def test_bundled_dataset_matches_its_snapshot(offline):
    """`--check` on the committed files: the dataset is a pure function of the
    snapshot and the spec, on every OS and Python in the matrix."""
    assert fp.check(DATA) == []


def test_bundled_dataset_pins_the_plans_funnel():
    """proboscidea_migration_plan.md section 2.2. If a PBDB refresh moves
    these, section 2 has to be re-measured in the same commit."""
    doc = json.loads((DATA / "proboscidea-occs.json").read_text())
    assert doc["schema"] == "card.occurrences/1"
    assert doc["source"]["license"] == "Creative Commons CC0"
    assert doc["source"]["taxon_id"] == "txn:43230"
    assert doc["source"]["class"] == "Mammalia"
    assert doc["filtering"]["records"] == 4370
    assert doc["filtering"]["kept"] == 2538
    assert doc["filtering"]["dropped"] == {
        "accepted name not at species rank": 1570,
        "coordinate basis based on political unit": 261,
        "coordinates outside their continent": 1,
    }
    assert doc["summary"]["taxa"] == 203
    assert doc["summary"]["by_continent"] == {
        "AFR": 671, "ASI": 349, "EUR": 709, "NOA": 637, "SOA": 172}
    assert len(doc["occurrences"]) == 2538


def test_bundled_dataset_pins_the_african_deep_end():
    """Section 2.1: Africa holds the oldest occurrences, which is why it is in
    scope. Eritherium azzouzorum, 59.24-56 Ma, Morocco."""
    doc = json.loads((DATA / "proboscidea-occs.json").read_text())
    assert doc["summary"]["oldest_early"] == 59.24
    oldest = max(doc["occurrences"], key=lambda row: row["early"])
    assert oldest["taxon"] == "Eritherium azzouzorum"
    assert (oldest["continent"], oldest["cc2"]) == ("AFR", "MA")
    assert (oldest["early"], oldest["late"]) == (59.24, 56.0)


def test_bundled_dataset_pins_the_multi_continent_species():
    """Section 2.8, rewritten as the scope widened on 2026-12-08.

    Over the three-continent dataset this was the artifact's weakest point:
    eight species on two continents, **none on three**, so the aggregate
    Africa-to-America ordering had no taxon-level corroboration at all.

    Europe supplied the Old World connective tissue, and South America the
    New World one.  Both long steps the aggregate ordering implies are now
    carried by named taxa: *Mammuthus primigenius* occurs in Asia, Europe
    and North America, and three gomphothere species occur in both Americas
    -- the Great American Biotic Interchange, which is the one continental
    crossing proboscideans are known to have made late and once.

    The caveat does not disappear.  Twelve of the twenty-five are merely
    Asia-Europe pairs across a shared land border, which is the cheapest
    kind of two-continent species there is."""
    doc = json.loads((DATA / "proboscidea-occs.json").read_text())
    spanning = doc["review"]["taxa_on_two_or_more_continents"]
    assert len(spanning) == 25
    assert "Mammuthus primigenius" in spanning

    by_taxon = {}
    for row in doc["occurrences"]:
        by_taxon.setdefault(row["taxon"], set()).add(row["continent"])
    spans = Counter(tuple(sorted(v)) for v in by_taxon.values() if len(v) >= 2)
    assert spans == Counter({
        ("ASI", "EUR"): 12,
        ("AFR", "ASI", "EUR"): 5,
        ("NOA", "SOA"): 3,
        ("AFR", "EUR"): 2,
        ("ASI", "EUR", "NOA"): 1,
        ("AFR", "ASI"): 1,
        ("ASI", "NOA"): 1,
    })
    on_three = [taxon for taxon, continents in by_taxon.items()
                if len(continents) >= 3]
    assert len(on_three) == 6
    assert sorted(by_taxon["Mammuthus primigenius"]) == ["ASI", "EUR", "NOA"]

    across_panama = sorted(taxon for taxon, continents in by_taxon.items()
                           if continents == {"NOA", "SOA"})
    assert across_panama == ["Cuvieronius hyodon", "Cuvieronius tropicus",
                             "Mastotherium hyodon"]


def test_bundled_dataset_names_the_one_bad_coordinate():
    """Section 2.2: a Pribilof Islands mammoth entered at 47.02N 7.13E. It is
    dropped and named, so a refresh cannot quietly reintroduce it."""
    doc = json.loads((DATA / "proboscidea-occs.json").read_text())
    assert doc["review"]["coordinates_outside_continent"] == [
        "occ:1601057 (US 47.0167,7.13333)"]
    assert "occ:1601057" not in {row["id"] for row in doc["occurrences"]}


def test_bundled_dataset_shows_nothing_coarser_than_a_degree():
    """Section 2.2's first surprise: the requested 2-degree resolution filter
    removes nothing, because PBDB's coarsest precision is whole degrees."""
    doc = json.loads((DATA / "proboscidea-occs.json").read_text())
    assert set(doc["summary"]["precision"]) <= set("12345678DMS") | {fp.UNKNOWN}
    assert doc["summary"]["precision"]["D"] == 36


def test_bundled_dataset_keeps_africas_unknown_basis_rows():
    """Section 2.2: dropping unknown-basis rows would cut Africa from 671
    occurrences to 138, which is why basis_excluded is ['P'] alone.

    Africa remains the continent the choice decides: 533 of its 679
    species-rank rows state no basis, against 53 of Europe's 716 and 16 of
    South America's.  Widening the scope did not dilute the problem, it
    sharpened the contrast."""
    doc = json.loads((DATA / "proboscidea-occs.json").read_text())
    assert doc["filtering"]["basis_excluded"] == ["P"]
    assert doc["review"]["unknown_basis"] == 669
    unknown = Counter(row["continent"] for row in doc["occurrences"]
                      if row["basis"] == fp.UNKNOWN)
    assert unknown["AFR"] == 533
    assert unknown["EUR"] == 53
    assert unknown["SOA"] == 16
