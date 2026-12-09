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

#: The same clade, asking for reconstructed coordinates and the two extra
#: passes that make a fetch worldwide.
PALEO_SPEC = {**SPEC, "include_unplaced": True, "paleomodel": {
    "model": "paleomap", "anchor_plate": 0, "pbdb_crosscheck": "scotese"}}

#: PBDB's own model descriptions, as `config.json?show=pgmodels` returns them.
PGMODELS = [{"cfg": "pgm", "cod": "scotese", "lbl": "Scotese",
             "dsc": "Scotese, C.R., 2021. An Atlas of Paleogeographic Maps."},
            {"cfg": "pgm", "cod": "gplates", "lbl": "GPlates", "dsc": "Wright"}]

#: What PBDB adds to a record when asked to reconstruct it. Only the
#: cross-check reads these: the dataset's own coordinates come from GWS.
PALEO = {"pm1": "scotese", "ps1": "mid", "pln": -131.34, "pla": -59.28,
         "gpl": "813"}

#: Where the stand-in GWS puts a point: 1 degree north of PBDB's answer, so
#: a test can tell the two apart and the cross-check has something to measure.
GWS_LAT, GWS_LNG = -58.28, -131.34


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


def _reconstruction(spec, record_groups, reconstructed):
    """A stand-in GWS reconstruction pass covering every record given.

    Mirrors what `reconstruct` builds: one entry per age, the points sent
    stored beside the response. `reconstructed` overrides the position for a
    named (lng, lat); anything else lands at GWS_LNG/GWS_LAT.
    """
    by_age = {}
    for records in record_groups:
        for r in records:
            if r.get("lat") is None or r.get("eag") is None:
                continue
            age = fp.recon_age(r)
            point = (round(float(r["lng"]), 4), round(float(r["lat"]), 4))
            if point not in by_age.setdefault(age, []):
                by_age[age].append(point)
    entries = []
    for age in sorted(by_age):
        points = by_age[age]
        url, fields = fp.reconstruct_request(spec, age, points)
        coords = [list((reconstructed or {}).get(p, (GWS_LNG, GWS_LAT)))
                  for p in points]
        entries.append({
            "request": url, "age": age, "model": fields["model"],
            "anchor_plate_id": fields["anchor_plate_id"],
            "points": [list(p) for p in points],
            "body": json.dumps({"type": "MultiPoint", "coordinates": coords}),
        })
    return entries


def snap(by_continent, spec=SPEC, taxon=None, roster=None, unplaced=None,
         pgmodels=PGMODELS, reconstructed=None):
    """A snapshot from {continent: [records]}; missing continents get none.

    `roster` is a list of occurrence ids the clade has anywhere and
    `unplaced` a list of records fetched by id, together standing in for the
    two passes `include_unplaced` adds.
    """
    extra = {}
    if spec.get("paleomodel"):
        extra["reconstruction"] = _reconstruction(
            spec, list(by_continent.values()) + [unplaced or []], reconstructed)
    if fp._crosscheck(spec):
        extra["pgmodels_request"] = fp.pgmodels_url()
        extra["pgmodels_body"] = json.dumps({"records": pgmodels})
    if roster is not None:
        extra["roster_request"] = fp.roster_url(spec)
        extra["roster_body"] = json.dumps(
            {"records": [{"oid": oid} for oid in roster]})
    if unplaced is not None:
        extra["unplaced"] = [{
            "request": fp.unplaced_url(spec, [r["oid"] for r in unplaced]),
            "body": json.dumps({"data_license": "Creative Commons CC0",
                                "records": unplaced}),
        }]
    return {
        "format": fp.SNAPSHOT_FORMAT,
        "retrieved": "2026-12-09T00:00:00Z",
        "taxon_request": fp.taxon_url(spec),
        "taxon_body": json.dumps({"records": [taxon or taxon_record(spec)]}),
        **extra,
        "lists": {
            continent: {
                "request": fp.occs_url(spec, continent),
                "body": json.dumps({"data_license": "Creative Commons CC0",
                                    "records": by_continent.get(continent, [])}),
            }
            for continent in spec["continents"]
        },
    }


def convert(by_continent, spec=SPEC, taxon=None, **kwargs):
    return fp.convert(spec, snap(by_continent, spec, taxon, **kwargs), REF)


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
    with pytest.raises(fp.DatasetError, match="kept more than once"):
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


# --------------------------------------------- reconstructed coordinates

def test_paleomodel_makes_lat_lng_the_reconstructed_position():
    """The whole point of the paleo path: what card.grid grids is the
    reconstructed position, with the modern one carried beside it.

    card.grid cells on lat/lng and never reads modern_lat/modern_lng, so this
    ordering is the safety rule -- a paleo dataset cannot be gridded on
    modern coordinates by accident."""
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1"], unplaced=[])
    row = doc["occurrences"][0]
    assert (row["lat"], row["lng"]) == (GWS_LAT, GWS_LNG)
    assert (row["modern_lat"], row["modern_lng"]) == (0.0, 20.0)


def test_the_position_comes_from_the_service_not_from_pbdb():
    """PBDB publishes its own `scotese` reconstruction and the stand-in GWS
    here deliberately disagrees with it. The dataset must take the service's
    answer, because that is what the coastlines are drawn from."""
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1"], unplaced=[])
    assert doc["occurrences"][0]["lat"] != PALEO["pla"]
    assert doc["occurrences"][0]["lat"] == GWS_LAT


def test_a_dataset_without_a_paleomodel_writes_no_paleo_fields():
    """The proboscidean dataset must not grow empty columns."""
    doc = convert({"AFR": [occ("occ:1")]})
    assert set(doc["occurrences"][0]) == set(fp.ROW_FIELDS)
    assert "paleomodel" not in doc


def test_a_point_the_service_cannot_place_is_dropped_and_named():
    """GWS answers an unplaceable point with a 999.99 sentinel, not an error.
    Read as a position it would be a plausible spot in the Pacific."""
    doc = convert({"AFR": [occ("occ:1", **PALEO), occ("occ:2", lat="1.0", **PALEO)]},
                  PALEO_SPEC, roster=["occ:1", "occ:2"], unplaced=[],
                  reconstructed={(20.0, 1.0): (999.99, 999.99)})
    assert doc["filtering"]["dropped"] == {"no reconstructed position": 1}
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1"]


def test_a_truncated_reconstruction_response_is_an_error():
    """Positions are read back by position, so a response that lost a point
    would silently shift every later one."""
    snapshot = snap({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                    roster=["occ:1"], unplaced=[])
    snapshot["reconstruction"][0]["body"] = json.dumps(
        {"type": "MultiPoint", "coordinates": []})
    with pytest.raises(fp.DatasetError, match="positions for"):
        fp.convert(PALEO_SPEC, snapshot, REF)


def test_the_continent_box_is_checked_on_the_modern_coordinates():
    """A Devonian occurrence's paleo-position is nowhere near the continent it
    is filed under, so boxing the reconstructed coordinate would throw the
    whole dataset away. The paleo point here is in the Southern Ocean."""
    doc = convert({"NOA": [occ("occ:1", **{**IN_NOA, **PALEO})]},
                  PALEO_SPEC, roster=["occ:1"], unplaced=[])
    assert doc["filtering"]["dropped"] == {}
    assert doc["occurrences"][0]["lat"] == GWS_LAT


def test_the_paleomodel_block_carries_the_services_attribution():
    """EarthByte's data is CC BY 3.0, which permits this redistribution only
    with attribution, so the file has to carry it."""
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1"], unplaced=[])
    block = doc["paleomodel"]
    assert block["model"] == "paleomap"
    assert block["anchor_plate"] == 0
    assert block["service"]["license"] == \
        "Creative Commons Attribution 3.0 Unported"
    assert "earthbyte" in block["service"]["cite"].lower()


def test_the_crosscheck_measures_the_gap_to_pbdbs_own_answer():
    """The reason for taking coordinates from the service is that PBDB's
    answer for the same model name differs; the file records by how much."""
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1"], unplaced=[])
    cross = doc["paleomodel"]["pbdb_crosscheck"]
    assert cross["model"] == "scotese"
    assert cross["compared"] == 1
    # PBDB is one degree of latitude south of the stand-in service here.
    assert cross["median_degrees"] == pytest.approx(1.0, abs=0.01)
    assert "Atlas of Paleogeographic Maps" in cross["description"]


def test_a_crosscheck_against_the_wrong_model_is_an_error():
    """If PBDB ignored the pgm parameter the comparison is meaningless."""
    with pytest.raises(fp.DatasetError, match="cross-check against"):
        convert({"AFR": [occ("occ:1", **{**PALEO, "pm1": "gplates"})]},
                PALEO_SPEC, roster=["occ:1"], unplaced=[])


def test_a_crosscheck_with_no_pbdb_description_in_the_snapshot_is_an_error():
    with pytest.raises(fp.DatasetError, match="no PBDB description"):
        convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                roster=["occ:1"], unplaced=[], pgmodels=[])


@pytest.mark.parametrize("bad, message", [
    ("paleomap", "must be an object"),
    ({"model": "paleomap", "era": 3}, "unknown key"),
    ({"anchor_plate": 0}, "must name a GWS model"),
    ({"model": "paleomap", "anchor_plate": "zero"}, "must be an integer"),
    ({"model": "paleomap", "pbdb_crosscheck": "wegener"}, "must be one of"),
])
def test_a_malformed_paleomodel_is_rejected_by_the_spec(bad, message):
    with pytest.raises(fp.DatasetError, match=message):
        fp.validate_spec("x", {**SPEC, "paleomodel": bad})


def test_every_record_with_a_coordinate_is_sent_for_reconstruction():
    """The point list cannot depend on what survives filtering, or the fetch
    and the build would be circular. A row dropped later is still sent."""
    snapshot = snap({"AFR": [occ("occ:1", **PALEO),
                             occ("occ:2", ids="sp.", lat="5.0", **PALEO)]},
                    PALEO_SPEC, roster=[], unplaced=[])
    sent = {tuple(p) for e in snapshot["reconstruction"] for p in e["points"]}
    assert (20.0, 0.0) in sent and (20.0, 5.0) in sent


def test_the_reconstruction_age_is_the_midpoint_of_the_bracket():
    assert fp.recon_age({"eag": 100.0, "lag": 66.0}) == 83.0


# ------------------------------------------- occurrences under no continent

def test_an_occurrence_no_continent_pass_reached_is_recovered():
    """PBDB files a few occurrences under no continent. They are kept, with a
    null continent, and the roster says how the three sets compare."""
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1", "occ:2"],
                  unplaced=[occ("occ:2", **PALEO)])
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1", "occ:2"]
    assert doc["occurrences"][1]["continent"] is None
    assert doc["filtering"]["roster"] == {
        "occurrences": 2,
        "reached_by_continent": 1,
        "recovered_unplaced": 1,
        "unreachable": [],
    }


def test_an_unplaced_occurrence_is_filtered_by_the_same_rules():
    """The recovery pass must not become a back door around the filters."""
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1", "occ:2"],
                  unplaced=[occ("occ:2", ids="sp.", **PALEO)])
    assert doc["filtering"]["dropped"] == {"not identified to species": 1}
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1"]


def test_an_occurrence_nothing_reached_is_named_not_hidden():
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1", "occ:7"], unplaced=[])
    assert doc["filtering"]["roster"]["unreachable"] == ["occ:7"]


def test_an_unplaced_row_has_no_continent_box_to_fall_outside_of():
    """With no continent there is no box, so a coordinate cannot be judged
    against one -- the check passes rather than dropping the row."""
    doc = convert({}, PALEO_SPEC, roster=["occ:2"],
                  unplaced=[occ("occ:2", lat="47.0", lng="7.1", **PALEO)])
    assert doc["filtering"]["dropped"] == {}
    assert doc["occurrences"][0]["continent"] is None


def _build_from(snapshot, tmp_path, spec=PALEO_SPEC):
    """build() reads a snapshot file, so put one where it expects it."""
    path = tmp_path / "x.snapshot.json.gz"
    fp.write_snapshot(path, snapshot)
    return fp.build(spec, path, REF)


def test_a_spec_asking_for_unplaced_rows_needs_a_roster_in_the_snapshot(tmp_path):
    """A spec that grew `include_unplaced` after its snapshot was taken must
    say so, not quietly build a dataset missing those occurrences."""
    stale = snap({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC)
    assert "roster_body" not in stale
    with pytest.raises(fp.DatasetError, match="has no roster"):
        _build_from(stale, tmp_path)


def test_a_spec_that_grew_a_paleomodel_needs_a_reconstruction(tmp_path):
    fresh = snap({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                 roster=["occ:1"], unplaced=[])
    del fresh["reconstruction"]
    with pytest.raises(fp.DatasetError, match="has no reconstruction"):
        _build_from(fresh, tmp_path)


def test_a_snapshot_reconstructed_with_another_model_is_an_error(tmp_path):
    """Changing the model in the spec must force a re-fetch, not quietly
    relabel coordinates that came from a different rotation."""
    stale = snap({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                 roster=["occ:1"], unplaced=[])
    stale["reconstruction"][0]["model"] = "merdith2021"
    with pytest.raises(fp.DatasetError, match="but the spec now asks for"):
        _build_from(stale, tmp_path)


def test_a_gzipped_dataset_round_trips_through_the_tool_and_card_grid(tmp_path):
    """`compress` is only safe if both halves agree: --check reads the file
    back through read_dataset, and card.grid loads it by suffix."""
    from card.grid import load_occurrences
    doc = convert({"AFR": [occ("occ:1", **PALEO)]}, PALEO_SPEC,
                  roster=["occ:1"], unplaced=[])
    text = fp.render(doc)
    path = tmp_path / "x-occs.json.gz"
    fp.write_dataset(path, text)
    assert fp.read_dataset(path) == text
    dataset = load_occurrences(path)
    assert dataset.paleomodel["model"] == "paleomap"
    assert (dataset.occurrences[0].lat, dataset.occurrences[0].modern_lat) \
        == (GWS_LAT, 0.0)


def test_paths_for_only_gzips_when_the_spec_says_so(tmp_path):
    plain, _, _ = fp.paths_for(tmp_path, "proboscidea", SPEC)
    zipped, _, _ = fp.paths_for(tmp_path, "ammonoidea", PALEO_SPEC | {"compress": True})
    assert plain.name == "proboscidea-occs.json"
    assert zipped.name == "ammonoidea-occs.json.gz"


# -------------------------------- the bundled ammonoid dataset (worldwide)

def ammonoid_doc():
    import gzip
    return json.loads(gzip.decompress(
        (DATA / "ammonoidea-occs.json.gz").read_bytes()).decode("utf-8"))


def test_ammonoid_dataset_funnel():
    """ammonoidea_burial_plan.md section 2.1-2.2, measured rather than
    extrapolated.  The plan estimated ~69,300 kept from an 8% sample; the
    real figure is lower because 5,342 points have no reconstruction."""
    doc = ammonoid_doc()
    assert doc["filtering"]["records"] == 94705
    assert doc["filtering"]["kept"] == 58590
    assert doc["filtering"]["dropped"] == {
        "accepted name not at species rank": 29828,
        "coordinate basis based on political unit": 945,
        "no reconstructed position": 5342,
    }
    assert doc["summary"]["taxa"] == 10890


def test_ammonoid_dataset_is_worldwide_and_provably_complete():
    """Section 8.1: a per-continent fetch cannot see occurrences PaleobioDB
    files under no continent.  The roster pass settles it -- and its real
    value is the last line, not the thirty rows: nothing is unreachable."""
    roster = ammonoid_doc()["filtering"]["roster"]
    assert roster == {
        "occurrences": 94705,
        "reached_by_continent": 94675,
        "recovered_unplaced": 30,
        "unreachable": [],
    }


def test_the_thirty_recovered_occurrences_all_fail_the_filters():
    """Recorded because it would otherwise look like the pass did nothing.
    It recovers thirty raw records and keeps none of them; what it buys is
    the proof above that no occurrence is out of reach."""
    doc = ammonoid_doc()
    assert [row for row in doc["occurrences"] if row["continent"] is None] == []


def test_all_nine_continents_are_present():
    by_continent = ammonoid_doc()["summary"]["by_continent"]
    assert set(by_continent) == {"AFR", "ASI", "ATA", "AUS", "EUR", "IOC",
                                 "NOA", "OCE", "SOA"}
    assert by_continent["EUR"] == 19617
    assert by_continent["NOA"] == 15900


def test_the_arctic_and_the_islands_survive_the_continent_boxes():
    """The boxes were set for a tropical clade and dropped 1,029 ammonoid
    occurrences as "outside their continent": 986 Greenland (North American,
    but at 14W), 692 Svalbard (European, but above 72N), the Chatham Islands
    (across the antimeridian), South Georgia and Cape Verde.  Nothing is
    dropped on that ground now.

    South Georgia and Cape Verde are still absent from the dataset, but on
    other grounds: they are oceanic islands that the reconstruction says did
    not exist at the time, so they have no paleo-position.  See
    `test_the_unplaceable_occurrences_are_a_geographic_bias`."""
    doc = ammonoid_doc()
    assert "coordinates outside their continent" not in doc["filtering"]["dropped"]
    assert doc["review"]["coordinates_outside_continent"] == []
    kept = Counter(row["cc2"] for row in doc["occurrences"])
    assert kept["GL"] == 667        # Greenland, past the old -52 east bound
    assert kept["SJ"] == 364        # Svalbard, above the old 72N bound
    assert kept["NZ"] == 123        # includes the Chathams, across 180
    assert kept["NO"] == 32


def test_the_unplaceable_occurrences_are_a_geographic_bias():
    """5,342 occurrences have no reconstructed position, and they are not
    scattered: 4,064 are European and 1,175 Asian, concentrated 150-250 Ma.

    By country the loss is Hungary 3,159, Indonesia 509, Romania 407, Serbia
    237, Japan 211, Turkey 144 -- the Alpine-Carpathian-Tethyan belt and the
    western Pacific arcs.  These are accreted terranes that PALEOMAP's static
    polygons do not assign to a plate, so the model cannot say where they
    were.  That removes part of the richest Jurassic and Cretaceous ammonoid
    record there is, which is a bias in the map and not a rounding loss, so
    the page says so."""
    doc = ammonoid_doc()
    assert doc["filtering"]["dropped"]["no reconstructed position"] == 5342
    # Hungary is the single largest loss; what survives of it is small.
    kept = Counter(row["cc2"] for row in doc["occurrences"])
    assert kept["HU"] < 400
    assert kept["GS"] == 0 and kept["CV"] == 0


def test_the_two_services_answers_for_one_model_diverge_by_half_a_planet():
    """The measurement that decided where coordinates come from.

    PaleobioDB and the GPlates Web Service both publish PALEOMAP.  Across
    58,551 comparable occurrences the median gap is a third of a degree, but
    the worst is 49 degrees of arc -- about 5,500 km, and twenty-five times
    the 2-degree cell.  Taking points and coastlines from one service makes
    the pairing exact instead of approximate."""
    cross = ammonoid_doc()["paleomodel"]["pbdb_crosscheck"]
    assert cross["model"] == "scotese"
    assert cross["compared"] == 58551
    assert cross["median_degrees"] == 0.332
    assert cross["max_degrees"] == 49.2


def test_the_ammonoid_dataset_declares_the_model_behind_its_coordinates():
    """card.grid refuses a dataset with reconstructed coordinates and no
    paleomodel; this is the other half, that the block says what it must."""
    block = ammonoid_doc()["paleomodel"]
    assert block["model"] == "paleomap"
    assert block["anchor_plate"] == 0
    assert block["reconstruction_age"] == "midpoint of each occurrence's bracket"
    assert block["service"]["license"] == \
        "Creative Commons Attribution 3.0 Unported"


def test_the_ammonoid_dataset_loads_through_card_grid():
    from card.grid import load_occurrences
    dataset = load_occurrences(DATA / "ammonoidea-occs.json.gz")
    assert len(dataset.occurrences) == 58590
    assert dataset.rank == "species"
    assert dataset.cell_degrees == 2
    # Reconstructed positions reach both poles; the modern ones do not.
    assert min(o.lat for o in dataset.occurrences) < -86.0
    assert min(o.modern_lat for o in dataset.occurrences) > -77.0


# ------------------------------------------- environment and the age floor

TERR_SPEC = {**SPEC, "envtype": "terrestrial", "min_age_ma": 66}


def test_envtype_rides_on_the_searches_but_not_on_the_by_id_pass():
    """A clade that lived on land still collects marine-hosted occurrences,
    so the filter belongs on every *search*.  The roster must carry it too or
    its audit would count occurrences the continent passes were never meant
    to reach, and report them unreachable.  The by-id pass is not a search:
    its ids were already chosen by a roster that applied the filter."""
    assert "envtype=terrestrial" in fp.occs_url(TERR_SPEC, "AFR")
    assert "envtype=terrestrial" in fp.roster_url(TERR_SPEC)
    assert "envtype" not in fp.unplaced_url(TERR_SPEC, ["occ:1"])


def test_a_spec_without_an_envtype_asks_for_no_environment():
    assert "envtype" not in fp.occs_url(SPEC, "AFR")
    assert "envtype" not in fp.roster_url(SPEC)


@pytest.mark.parametrize("bad, message", [
    ({"envtype": "swamp"}, "envtype must be one of"),
    ({"min_age_ma": -1}, "min_age_ma must be a number >= 0"),
    ({"min_age_ma": "sixty-six"}, "min_age_ma must be a number >= 0"),
    ({"min_age_ma": True}, "min_age_ma must be a number >= 0"),
])
def test_a_malformed_environment_or_floor_is_rejected(bad, message):
    with pytest.raises(fp.DatasetError, match=message):
        fp.validate_spec("x", {**SPEC, **bad})


def test_the_age_floor_drops_on_the_midpoint_not_the_bracket():
    """The midpoint is what gets mapped, so it is what the floor judges.  A
    bracket that merely reaches past the floor is kept."""
    doc = convert({"AFR": [
        occ("occ:1", eag=80.0, lag=70.0),      # midpoint 75, kept
        occ("occ:2", eag=70.0, lag=50.0),      # midpoint 60, dropped
        occ("occ:3", eag=72.0, lag=60.0),      # midpoint 66, kept exactly
    ]}, TERR_SPEC)
    assert doc["filtering"]["dropped"] == {"midpoint younger than 66 Ma": 1}
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1", "occ:3"]


def test_the_floor_and_the_environment_are_recorded_in_the_file():
    doc = convert({"AFR": [occ("occ:1", eag=80.0, lag=70.0)]}, TERR_SPEC)
    assert doc["filtering"]["envtype"] == "terrestrial"
    assert doc["filtering"]["min_age_ma"] == 66


def test_a_dataset_using_neither_says_neither():
    """So a dataset built before these existed stays byte-identical."""
    doc = convert({"AFR": [occ("occ:1")]})
    assert "envtype" not in doc["filtering"]
    assert "min_age_ma" not in doc["filtering"]


# ----------------------------------------------------------- the rank floor

def test_genus_rank_means_genus_or_finer():
    """A record identified to species is identified to its genus too.
    Reading `rank` as an exact match cut the sauropodomorph dataset from
    1,635 occurrences to the few hundred whose accepted name stops at
    genus."""
    genus_spec = {**SPEC, "rank": "genus"}
    doc = convert({"AFR": [
        occ("occ:1", rnk=3),                       # species-rank name
        occ("occ:2", rnk=5, ids=None),             # genus-rank name
        occ("occ:3", rnk=9, idg=None, ids=None),   # family, no genus
    ]}, genus_spec)
    assert [row["id"] for row in doc["occurrences"]] == ["occ:1", "occ:2"]
    assert doc["filtering"]["dropped"] == {"accepted name not at genus rank": 1}


def test_a_genus_dataset_still_needs_a_genus_identification():
    """The floor is on the accepted name's rank; the identification check is
    what stops '? Genus sp.' slipping through at either rank."""
    doc = convert({"AFR": [occ("occ:1", rnk=3, idg="indet.")]},
                  {**SPEC, "rank": "genus"})
    assert doc["filtering"]["dropped"] == {"not identified to genus": 1}


def sauropodomorph_doc():
    return json.loads((DATA / "sauropodomorpha-occs.json").read_text())


def test_sauropodomorph_dataset_funnel():
    """sauropodomorph_dispersal_plan.md section 2.2, on the real fetch."""
    doc = sauropodomorph_doc()
    assert doc["filtering"]["records"] == 3547
    assert doc["filtering"]["kept"] == 1616
    assert doc["filtering"]["envtype"] == "terrestrial"
    assert doc["filtering"]["min_age_ma"] == 66
    assert doc["filtering"]["dropped"] == {
        "accepted name not at genus rank": 1887,
        "coordinate basis based on political unit": 24,
        "no reconstructed position": 20,
    }
    assert doc["rank"] == "genus"
    assert doc["summary"]["taxa"] == 503


def test_the_age_floor_removes_nothing_from_this_clade():
    """The floor is declared so the file says what it guarantees, not
    because the clade needs it: the youngest midpoint is 69.1 Ma.  The
    dinosaur set is where it would earn its keep -- PBDB returns 648
    species-rank Galliformes dated to the present under Dinosauria^Aves."""
    doc = sauropodomorph_doc()
    assert not any("midpoint younger" in reason
                   for reason in doc["filtering"]["dropped"])
    midpoints = [(row["early"] + row["late"]) / 2 for row in doc["occurrences"]]
    assert min(midpoints) > 66.0


def test_the_terrane_problem_barely_touches_this_clade():
    """The unplaceable Tethyan terranes cost the ammonoid artifact 9% of its
    record and most of southern Europe.  Here it is 20 occurrences."""
    doc = sauropodomorph_doc()
    assert doc["filtering"]["dropped"]["no reconstructed position"] == 20


def test_the_sauropodomorph_dataset_is_the_least_biased_of_the_three():
    """Why this clade was chosen over seven candidates: no continent holds
    more than a third of it.  Ornithischians are 58% North American and the
    eight-clade assemblage 54%."""
    doc = sauropodomorph_doc()
    by_continent = doc["summary"]["by_continent"]
    kept = doc["filtering"]["kept"]
    assert max(by_continent.values()) / kept < 0.31
    assert by_continent["NOA"] == 486
    assert by_continent["ASI"] == 437
    assert by_continent["EUR"] == 270
    assert by_continent["SOA"] == 204
    assert by_continent["AFR"] == 193


def test_the_sauropodomorph_dataset_loads_through_card_grid():
    from card.grid import load_occurrences
    dataset = load_occurrences(DATA / "sauropodomorpha-occs.json")
    assert len(dataset.occurrences) == 1616
    assert dataset.rank == "genus"
    assert dataset.paleomodel["model"] == "paleomap"
