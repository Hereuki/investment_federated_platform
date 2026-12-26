# volumes-init

The image `ifp/volumes-init`. A job: it runs once at the start and exits. It runs three
times in a start: once for the volumes that exist once (`volumes-init`), and once per cell
(`volumes-init-eu`, `volumes-init-us`).

## What it does

It makes the folders the other containers expect inside the shared volumes, and gives them to
the service user (uid and gid 10001).

Why it is needed: Compose mounts sub-paths of these volumes into the services, for example
`keys/private/portal` or `slots/neo4j-slot-03`. A sub-path must exist before a container that
mounts it can start. And a new volume belongs to root, while the services run as 10001.

### Scope `global`

| Folder under `/vol` | Mode | For |
|---|---|---|
| `models/` | 755 | the model files (written by model-fetch) |
| `models/llm/`, `models/embedding/` | 755 | |
| `global-ref/` | 755 | the global landing files (written by ref-publish) |

### Scope `cell`

| Folder under `/vol` | Mode | For |
|---|---|---|
| `keys/` | 755 | |
| `keys/private/` | 700 | |
| `keys/private/<identity>/` | 700 | one per identity that has a key: 8 agents, 17 platform services, `sys-sample-dashboard`, `wall-tests` |
| `keys/public/`, `keys/public/assertion/`, `session/`, `envelope/` | 755 | public keys |
| `slots/`, `slots/neo4j-slot-01/` ... `neo4j-slot-NN/` | 750 | one per Neo4j slot; `NN` is `VOLUMES_INIT_GRAPH_SLOTS` (10). The Ontop folders `slot-NN/` and `VOLUMES_INIT_SLOTS` went in branch 54 |
| `build-creds/` | 750 | database passwords of the live builds |
| `landing/` | 755 | the cell's landing files |
| `audit-anchor/` | 700 | the anchor log |
| `status/` | 755 | the outcome of first-builds |

The identities are those of `docs/contracts/tokens.md`, section 1.3. The list is one
generated file, `deploy/compose/identities.json`, written by `tools/render_compose.py` from
the topology. The Dockerfile copies it to `/app/identities.json`. `keys-init` gets the same
file, so both jobs name the same identities. Contract: `docs/contracts/api/jobs.md`,
section 2.

### Rules

- Only folders of the layout are touched. No file is created, changed or deleted.
- A folder that exists is kept. Its owner and mode are set again if they differ.
- Running twice gives the same result as running once. A slot count that got smaller removes
  nothing.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `IFP_CELL` | text | `global` for scope `global`; `eu` or `us` for scope `cell`. | `global` / `<cell>` |
| `IFP_REGION` | text | Must match `IFP_CELL`. | `GLOBAL` / `<CELL>` |
| `IFP_SERVICE` | text | This image accepts only `volumes-init`. | `volumes-init` |
| `VOLUMES_INIT_SCOPE` | text | `global` or `cell`. | `global` / `cell` |
| `VOLUMES_INIT_SLOTS` | whole number | How many slot folders, 1 to 99. Needed for scope `cell`. | `10` |
| `IFP_LOG_LEVEL` | text, optional | Default `info`. | `info` |

## How it runs

Started with `python -m app`. **This is the one in-house image that runs as root** (user
`0:0`), because only root may give a folder to another user. It needs exactly three
capabilities: `CHOWN`, `DAC_OVERRIDE`, `FOWNER`. Everything else can be dropped. Read-only
root file system, no network.

Volumes: scope `global` needs `/vol/models` and `/vol/global-ref`. Scope `cell` needs
`/vol/keys`, `/vol/slots`, `/vol/build-creds`, `/vol/landing`, `/vol/audit-anchor`,
`/vol/status`.

## Exit codes

| Code | When |
|---|---|
| 0 | Done, also when everything was already there. The log line `volumes_init.done` counts created, changed and kept folders. |
| 1 | A setting is missing or wrong. Nothing was touched. |
| 2 | The folders could not be prepared. A plain message on stderr says why. |

It refuses with code 2 when: it does not run as root or lacks the capabilities; a volume is
not mounted, or the mount point is a plain folder of the container; a name of the layout
exists as a file or as a link. It never follows a link.

## Build and test

From the repository root. Only Docker is needed. The base image must exist first.

```
docker build -f services/volumes-init/Dockerfile -t ifp/volumes-init .
docker build -f services/volumes-init/Dockerfile --target test .
```

The second command runs the unit tests of `tests/`, as root, so that giving folders to uid
10001 is really tried. The cases are in `TESTPLAN.md`.

## Measured

- Test stage: 29 tests pass.
- On new named volumes, scope `cell` with 10 slots: 48 folders, 42 created and 6 mount points
  changed, all owned by 10001. A second run: 0 created, 0 changed, 48 kept. Scope `global`:
  4 folders. Measured in the full start.
- With all capabilities dropped the job stopped with code 2 and the message that names the
  three capabilities.
