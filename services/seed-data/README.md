# seed-data

The image `ifp/seed-data`. A job: it runs once and exits. The same image runs under two
names:

- `ref-publish` (once): the synthetic GLOBAL data products, into the volume `global-ref`.
- `seed-data-<cell>` (once per cell): that cell's synthetic regional data products, into the
  volume `<cell>-landing`.

## What it does

It runs the generators of `data-products/` (copied into the image at `/app/data-products`)
through seedlib's runner (`data-products/README.md`, section 3): every batch product of its
scope, one folder per product with its `.jsonl` files and `_manifest.json` written last.
Then it writes its own marker, `_seed.json`, last of all:

```json
{"version": 1, "scope": "cell", "cell": "eu", "seed": 20261221,
 "products": ["derived.factor_exposures", "..."], "rows": <lines of all its files>, "complete": true}
```

When the marker of the same scope, cell, seed and list of products is there, it skips. It
refuses to write into a folder that another run (or the skeleton, with no products) filled.
For scope `global` the cell is `null`. The same seed gives the same bytes.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | `global` for scope `global`; `eu` or `us` for scope `cell`. | `global` / `<cell>` |
| `IFP_REGION` | text | Must match `IFP_CELL`. | `GLOBAL` / `<CELL>` |
| `IFP_SERVICE` | text | This image accepts `seed-data` and `ref-publish`. | `ref-publish` / `seed-data` |
| `SEED_SCOPE` | text | `global` or `cell`. | `global` / `cell` |
| `SEED_OUT_DIR` | text | The landing root to write into: a full path, not `/`. | `/landing` |
| `SEED_VALUE` | whole number | The fixed seed, 0 or more. | `20261221` |
| `IFP_LOG_LEVEL` | text, optional | Default `info`. | `info` |

## How it runs

Started with `python -m app`. User 10001, read-only root file system, no network. Volume: the
landing volume at `SEED_OUT_DIR`, writable, prepared by `volumes-init`.

## Exit codes

| Code | When |
|---|---|
| 0 | Done (`seed_data.done`), or already complete (`seed_data.already_complete`). |
| 1 | A setting is missing or wrong (nothing was written), or a generator failed (its folder has no manifest; the seedlib lines are on stderr). |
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

- Test stage: 27 tests pass (about 20 s; each case runs the generators).
- In `services/ingest/compose.test.yaml`: ref-publish and seed-data-eu fill fresh volumes that
  ingest-batch loads (1,567 graph rows and 3,036 series points in cell eu). Measured once.
