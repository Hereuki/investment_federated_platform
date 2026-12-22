# Test plan: seed-data

Unit tests in `tests/test_seed_data.py`. They run while the stage `test` is built:

```
docker build -f services/seed-data/Dockerfile --target test .
```

Each test starts the job as a process, with a temporary folder as landing root. The number of
a case is the number in its test name.

## What it must do

| # | Case |
|---|---|
| 01 | A cell run (eu) writes the 7 cell product folders, each with its `_manifest.json`, and the marker `_seed.json` with those products in id order and `rows` = the sum of the manifests' rows; the log line says scope, seed, 7 products and the rows. |
| 02 | A global run under the name `ref-publish` writes the 13 global products (none of the cell's, no `market.ticks`) and the marker with cell `null`. |
| 03 | The marker is plain JSON with LF line ends, mode 644, and no temporary file is left. |
| 04 | A second run skips and changes nothing. |
| 05 | The same seed gives the same bytes in another folder, for every file. |
| 06 | Each product folder holds exactly the files of its manifest, with the row counts it names. |
| 07 | Other files in the folder are left alone. |

## What it must refuse

| # | Case |
|---|---|
| 20 | A folder filled by another run (another seed, another cell, or another scope): exit 2, and the marker is kept as it was. |
| 20b | A folder marked complete with another list of data products (for example a volume kept from the skeleton): exit 2, and the marker is kept as it was. |
| 21 | A missing output folder: exit 2. |
| 22 | A marker that cannot be read: exit 2, the file is kept. |
| 23 | A marker that is not complete: exit 2. |
| 24 | A link in the place of the marker: exit 2, the link is not followed. |
| 25 | A folder that is not writable: exit 2, with a message that points to `volumes-init`. |
| 26 | Wrong settings stop the job with exit 1 before it writes: no scope, an unknown scope, no seed, a word or a negative number as seed, no output folder, a relative folder, `/` as folder, another service name, scope `global` in a cell, scope `cell` with `IFP_CELL=global`. |
| 27 | A generator that raises (a copy of the data products with one broken generator, via `SEED_PRODUCTS_DIR`): exit 1, the traceback on stderr, no manifest in its folder, the other products complete, no marker. |

## Checked by hand (real volumes)

| # | Case | How |
|---|---|---|
| 30 | On a landing volume prepared by `volumes-init`, as user 10001 with a read-only root, no network and no capabilities: the first run writes the 7 product folders and the marker, the second skips. | `docker run --rm --user 10001:10001 --read-only --tmpfs /tmp --cap-drop ALL --network none -v <landing>:/landing -e IFP_CELL=eu -e IFP_REGION=EU -e IFP_SERVICE=seed-data -e SEED_SCOPE=cell -e SEED_OUT_DIR=/landing -e SEED_VALUE=20261221 ifp/seed-data` |
| 31 | The same volume with `SEED_VALUE=5`: exit 2 and the plain message. | as above |

## Not tested

- The planted cases of `demo-world.md` in the landing files: they are tested with the data
  products (`data-products/TESTPLAN.md`).
- `ingest-batch` reading the landing root: tested with `ingest-batch`.
