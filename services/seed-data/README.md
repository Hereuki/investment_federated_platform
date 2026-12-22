# seed-data

The image `ifp/seed-data`. A job: it runs once and exits. The same image runs under two
names:

- `ref-publish` (once): the synthetic GLOBAL data products, into the volume `global-ref`.
- `seed-data-<cell>` (once per cell): that cell's synthetic regional data products, into the
  volume `<cell>-landing`.

## What it does

It runs the generator of each batch data product of its scope, in product-id order
(`docs/contracts/api/ingest.md`, part B). The generators and their helper package `seedlib`
are copied into the image from `data-products/`.

- Scope `global` (`ref-publish`): the 13 products with residency rule `global`.
- Scope `cell` (`seed-data-<cell>`): the 7 products with rule `cell` or `column`.
- `market.ticks` is a stream product: no landing file.

Each product gets its own folder with its `.jsonl` files and a `_manifest.json`, written last
for that product (`docs/contracts/generated-layout.md`, section 3.6):

```
<landing root>/<product id>/<object>.jsonl
<landing root>/<product id>/_manifest.json
<landing root>/_seed.json                    this job's marker, written last of all
```

The reader (`ingest-batch`) looks at product folders and ignores a folder without
`_manifest.json`. A file in the root, such as `_seed.json`, is not a product folder.

The same seed gives the same bytes.

Around the data:

- It checks its settings and its output folder first.
- It writes the completion marker `_seed.json` last of all.
- When the marker of the same scope, cell, seed and list of data products is already there, it skips.
- It refuses to write into a folder that another run filled, or that an older version of
  this job filled with another list of products (for example the skeleton, which made none).

The marker (`rows` is the sum of the rows in the products' manifests):

```json
{
  "version": 1,
  "scope": "cell",
  "cell": "eu",
  "seed": 20261221,
  "products": ["derived.factor_exposures", "internal.clients", "internal.deal_events",
               "internal.engagements", "internal.holdings", "internal.mandates",
               "reference.regional_funds"],
  "rows": 121,
  "complete": true
}
```

For scope `global` the cell is `null`.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | `global` for scope `global`; `eu` or `us` for scope `cell`. | `global` / `<cell>` |
| `IFP_REGION` | text | Must match `IFP_CELL`. Passed to the generators for scope `cell`. | `GLOBAL` / `<CELL>` |
| `IFP_SERVICE` | text | This image accepts `seed-data` and `ref-publish`. | `ref-publish` / `seed-data` |
| `SEED_SCOPE` | text | `global` or `cell`. | `global` / `cell` |
| `SEED_OUT_DIR` | text | The landing root to write into: a full path, not `/`. | `/landing` |
| `SEED_VALUE` | whole number | The fixed seed, 0 or more. | `20261221` |
| `SEED_PRODUCTS_DIR` | text, optional | The data-products folder. Default `/app/data-products` (in the image). | not set |
| `IFP_LOG_LEVEL` | text, optional | Default `info`. | `info` |

## How it runs

Started with `python -m app`. User 10001, read-only root file system, no network. Volume: the
landing volume at `SEED_OUT_DIR`, writable, prepared by `volumes-init`.

## Exit codes

| Code | When |
|---|---|
| 0 | Done (`seed_data.done`), or already complete (`seed_data.already_complete`). |
| 1 | A setting is missing or wrong (nothing was written), or a generator failed: its folder has no manifest, so ingestion ignores it, and no marker is written, so the next run tries again. The traceback is on stderr. |
| 2 | The output folder is missing or not writable, its marker cannot be read or is not complete, or it was filled by a run with another scope, cell, seed or list of data products. A plain message on stderr says which. |

Data of two runs is never mixed. To make the data again, reset the volumes
(`docker compose down -v`).

## Build and test

From the repository root. Only Docker is needed. The base image must exist first.

```
docker build -f services/seed-data/Dockerfile -t ifp/seed-data .
docker build -f services/seed-data/Dockerfile --target test .
```

The second command runs the unit tests of `tests/`. The cases are in `TESTPLAN.md`.

## Measured

- Test stage: 28 tests pass.
- By hand on a throw-away volume (owned by uid 10001), cell `eu`, read-only root, no network:
  the first run wrote the 7 product folders and the marker (121 rows), the second run skipped,
  a run with another seed stopped with code 2 and left the marker as it was. Measured once.
- Time and memory of a full platform start: not measured.
