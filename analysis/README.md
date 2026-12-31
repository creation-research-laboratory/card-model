# analysis/

Static analyses built on the `card` package. Nothing here is part of the
CARDulator front end in `web/`, and nothing here is installed by pip.

The plan this tree implements is `proboscidea_migration_plan.md` at the
repository root. Read its §7 before quoting any number out of this directory.

## Layout

```
analysis/
  tools/
    fetch_pbdb_occurrences.py      PBDB occurrences -> card.occurrences/1
    pbdb-occurrence-datasets.json  the spec: one entry per dataset file
  data/
    proboscidea-occs.json          the dataset, committed
    pbdb/*.snapshot.json.gz        the raw PBDB responses it is built from
```

## Occurrence datasets

```bash
python analysis/tools/fetch_pbdb_occurrences.py --check
```

That is the one command CI needs: offline, deterministic, and a failure
whenever a dataset file no longer matches what the tool builds from its
snapshot. `tests/test_fetch_pbdb_occurrences.py` runs it on every OS and
Python in the matrix.

To change a filter — the continents, the coordinate-basis exclusions — edit
`pbdb-occurrence-datasets.json` and rebuild from the same snapshot, so the
data's vintage does not change at the same time as the question:

```bash
python analysis/tools/fetch_pbdb_occurrences.py --rebuild
```

To ask whether PBDB has moved since the snapshot was taken, which is a
different question and writes nothing:

```bash
python analysis/tools/fetch_pbdb_occurrences.py --drift
```

Re-fetching is deliberate, because it invalidates every measurement in the
plan's §2 and the counts pinned in `tests/test_fetch_pbdb_occurrences.py`:

```bash
python analysis/tools/fetch_pbdb_occurrences.py proboscidea
```

A variant that is not checked in — a narrower scope, or every coordinate
basis kept — goes to `--out` with its own snapshot beside it:

```bash
python analysis/tools/fetch_pbdb_occurrences.py proboscidea --basis-excluded '' --out /tmp/proboscidea-all-basis.json
```

## Two things to know before using the data

**Query by taxon id, never by name.** PBDB holds three "Proboscidea": the
mammal order `txn:43230`, a hemipteran insect genus `txn:328308` with *more*
occurrences, and an empty bat homonym. A `base_name=` query returns the
insects. The spec therefore takes an id, and the tool checks that the id
resolves to the name and class the spec claims.

**The dataset is filtered, and the filter is recorded, not implied.** Of 4,370
occurrences on the five continents, 2,538 are kept. The rest are dropped for
reasons the file lists in `filtering.dropped`. The two choices worth arguing
about are in the spec where you can see them: `basis_excluded: ["P"]` drops
coordinates derived from a political unit but keeps the 653 rows where PBDB
recorded no basis at all, because 533 of those are African and dropping them
would cut Africa from 671 occurrences to 138. (Europe states a basis for all
but 53 of its 716 species-rank rows and South America for all but 16, so this
choice is really a choice about whether the oldest part of the record is
admissible.) `review` names what needs a
person, including the one occurrence whose coordinates fell outside its own
continent.

`source.reviewed` is `false` on every dataset here and no test in this
repository can make it true: nothing automated can catch a coordinate that is
merely wrong rather than impossible.
