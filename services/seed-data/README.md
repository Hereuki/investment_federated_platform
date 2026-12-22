# seed-data

The image `ifp/seed-data`. A job: it runs once and exits. The same image runs under two
names:

- `ref-publish` (once): the synthetic GLOBAL data products, into the volume `global-ref`.
- `seed-data-<cell>` (once per cell): that cell's synthetic regional data products, into the
  volume `<cell>-landing`.

## Skeleton: what it does now

No data product exists yet, so **no data is written**. Everything around the data is real:

- It checks its settings and its output folder.
- It writes a completion marker, `_seed.json`, last.
- When the marker of the same scope, cell, seed and list of data products is already there, it skips.
- It refuses to write into a folder that another run filled.

The marker:

```json
{
  "version": 1,
  "scope": "cell",
  "cell": "eu",
  "seed": 20261221,
  "products": [],
  "rows": 0,
  "complete": true
}
```

For scope `global` the cell is `null`.

## Later

The job will call the generator of each data product
(`docs/contracts/generated-layout.md`, sections 3.5 and 3.6). Each product gets its own folder
with its `.jsonl` files and a `_manifest.json`, written last for that product:

```
<landing root>/<product id>/<object>.jsonl
<landing root>/<product id>/_manifest.json
<landing root>/_seed.json                    this job's marker, written last of all
```

The reader (`ingest-batch`) looks at product folders and ignores a folder without
`_manifest.json`. A file in the root, such as `_seed.json`, is not a product folder.

The same seed gives the same bytes.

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
| 1 | A setting is missing or wrong. Nothing was written. |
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

- Test stage: 27 tests pass.
- On a landing volume prepared by `volumes-init`: the first run wrote the marker, the second
  run skipped, a run with another seed stopped with code 2 and left the marker as it was. The
  same for `ref-publish` on the global volume (first run). Measured once.
- Time and memory with real data: not measured*. There is no data yet.
