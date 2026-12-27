# Test plan - the Compose files

| | |
|---|---|
| Element | The files that start everything: `compose.yaml` at the repository root, `deploy/compose/global.yaml`, the cell template and the two rendered cell files, and the renderer `tools/render_compose.py` |
| Folder | repository root, `deploy/compose/`, `tools/` |
| Design | sections 7.1 to 7.9 and 14; build brief shapes 1 to 10; fixes A1, C3, C4, C5, H2 to H5 |
| Enforcement | the networks are trust boundaries: who can even try to call whom is decided here |

Most of these tests read the files; they need no running container. They are the cheapest barrier tests of
the build, so they run on every change.

## What it must do

1. Start everything with one command, `docker compose up --build`, from the repository root: one project
   named `ifp`, with no other tool on the host, no file to create, no `.env` file and no profile to name.
2. Declare every container up front: per cell 10 Neo4j slots and the 4 Neo4j steward instances (14 containers
   from the image `ifp/neo4j-slot`), 8 agent containers and the four query API instances. Nothing mounts the Docker control socket.
3. Render the two cell files from one template; every cell service carries the cell suffix, every cell network
   and volume the cell prefix. The rendered files are committed and current.
4. Publish only five host ports, all on `127.0.0.1`: 8080, 8081, 8082 (`edge`), 8090, 8091 (`api-door`).
5. Draw the networks of design 7.2: every network internal except the listed ones; every service on exactly
   its listed networks; an explicit address range per network.
6. Give every service: a memory limit, log rotation, a health check (standing services), a restart rule, a
   non-root user where the image allows it; in-house services a read-only file system.
7. Order the start with `depends_on` conditions; each service waits only for what it needs to boot; only
   `welcome` waits for the first builds.
8. Keep data in named volumes; never mount a folder of the host in the default path.
9. Give demo secrets built-in defaults marked DEMO; pass `ANTHROPIC_API_KEY` to the two gateways only.
10. Keep optional things behind profiles: `test` and `dev`. Cross-region totals are part of the default start;
    later loads run with `docker compose run --rm <job>`.

## What it must refuse

- Two services, networks or volumes with the same name; a cell resource without its cell name.
- Any network, volume or key shared by the two cells, except the listed shared ones (the front door's
  networks, Keycloak's per-cell networks, the read-only models volume and the reference pack).
- A published port other than the five; a port bound to all addresses.
- A bind mount of a host folder, or the Docker socket, in the default path.
- A committed `.env` file or a secret that is not a marked demo default.
- A rendered file that differs from what the renderer produces.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| CPS-01 | L1 | `docker compose config` on the root file, in a clean checkout with an empty environment | Valid; project name `ifp`; no warning about an unset variable | shape 1, 4 |
| CPS-02 | L1 | Render the cell files in a container and compare with the committed ones | Identical | shape 2 |
| CPS-03 | L1 | From the resolved configuration: list every name | No duplicates; every cell service ends in `-eu` or `-us`; every cell network and volume starts with `eu-` or `us-` | shape 2 |
| CPS-04 | L1 | Count per cell: Neo4j slots, Neo4j steward instances, agent containers, query API instances, database servers | 10; 4 (so 14 containers from `ifp/neo4j-slot`); 8; 4 (`query-api`, `steward-query`, `systems-query`, `xregion-query`); 6 | shape 7, fix A1, C4, C3 |
| CPS-05 | L1 | List published ports | Exactly 8080, 8081, 8082, 8090, 8091, each on `127.0.0.1` | shape 3 |
| CPS-06 | L1 | Search for the Docker socket and for bind mounts of host folders in the default profile; for every image that declares volume paths itself (`declared_volumes` in `docs/contracts/topology.yaml`), look at the mounts of each service that runs it | None; every declared path is covered by a named volume or a memory file system, so no volume without a name is made (on the running stack: the skeleton check "all healthy") | owner's rule, conventions |
| CPS-07 | L1 | Every network: internal flag and address range | Internal except `public`, `fetch-egress`, and per cell `<cell>-systems-door` and `<cell>-egress`; every network has an explicit range; ranges do not overlap | design 7.2 |
| CPS-08 | L1 | Compare each service's networks with the network table of `docs/contracts/topology.yaml` (the data file the test reads; design 7.2 follows it) | Equal for every service | design 7.2 |
| CPS-09 | L1 | Derive "who shares a network with whom" and compare with the call matrix of the contract (the same data file; design 14 follows it) | Every allowed call has a shared network; every pair listed as blocked has none (the blocked pairs: design 14 and the test plans' "no route" cases, `tests/wall/app/cases.py`; branch 39) | design 14 |
| CPS-10 | L1 | Each agent container's network | Exactly four members: the agent container, `ask-service`, `query-api`, `llm-gateway`; no two agent containers share a network | fix A1 |
| CPS-11 | L1 | Members of the record, audit, steward, live and identity networks | As in design 7.2: no `query-api` or slot on record; only `audit-service` and `audit-db` on audit; `steward-query` but not `query-api` on steward; no `tick-ingest` on serving networks; portal and session service on different identity networks | fix C3, C4, C5 |
| CPS-12 | L1 | Networks, volumes and keys used by both cells | Only the listed shared ones | decision Q2 |
| CPS-13 | L1 | Every service | Has a memory limit and log rotation; the limits of the default start add up to exactly 74,752 MiB (73.0 GiB, from branch 54; topology.md 7.1 and 9.9), the figure of `memory_budget` in `docs/contracts/topology.yaml` (the sum is printed) | fix H5 |
| CPS-14 | L1 | Every standing service has a health check of the kind listed for its image | Yes | fix H3 |
| CPS-15 | L1 | The dependency graph | No cycle; every service that mounts a shared volume depends on `volumes-init`, directly or through a service it waits for (owner, 27 Dec 2026: Compose starts a service only after its dependencies); only `welcome` depends on `first-builds`; every one-shot job has a dependant | fix H2, H4 |
| CPS-16 | L1 | Services that would start with `docker compose up portal-eu ask-service-eu` | A short list - not the whole cell, no builder, no first builds | fix H2 |
| CPS-17 | L1 | In-house services | Run as user 10001 with a read-only file system, all extra rights dropped and no new privileges; every other container carries the hardening its image entry in `docs/contracts/topology.yaml` names | design 5.4 |
| CPS-18 | L1 | Search the repository for `.env` files and for secrets outside the marked DEMO defaults | None | owner's rule |
| CPS-19 | L1 | Which services receive `ANTHROPIC_API_KEY` | The two gateways only; default empty | shape 5 |
| CPS-20 | L1 | Profiles | The default start has no profile; there are exactly two profiles, `test` and `dev`, and they hold only what design 7.1 lists | shape 6 |
| CPS-21 | L1 | Image references | Third-party images are pinned to the checked tags (the llama.cpp server by fingerprint); in-house images are built from the repository | conventions |
| CPS-22 | L1 | Line endings of the Compose files and scripts | LF | conventions |
| CPS-23 | L4 | `docker compose up --build -d` on a machine with only Docker; then `docker compose wait welcome` | Exit code 0; the logins are printed | owner's hand-over rule |
| CPS-24 | L4 | From inside each container, resolve the names of services it must not reach (the list derived in CPS-09) | None resolves | design 14 |
| CPS-25 | L4 | From every standing container except the doors, `llm-egress` and a running `model-fetch`: connect to an internet host | No route | design 7.2 |
| CPS-26 | L4 | From an EU container: resolve any `-us` service; and the reverse | None resolves, except through the shared global services | decision Q2 |
| CPS-27 | L4 | `docker compose down` then up; `docker compose down -v` then up | First: data, keys and builds are kept. Second: everything is generated again and works | design 7.4 |
| CPS-28 | L4 | Start with port 8080 taken | A plain error naming the port; the runbook says what to do | hand-over |
| CPS-29 | L4 | Count the running containers after a clean start and compare with design section 2 | Equal; the design's counts are corrected if the files are right and the page is wrong | shape 8 |
| CPS-30 | L4 | Measure: total memory in use, disk used by images and volumes, cold and warm start time | Recorded in `docs/runbook.md` | shape 8 |
| CPS-31 | L1 | Read every `FROM` and `COPY --from` of every Dockerfile, every `image:` of every Compose file of the repository, and `images` of `topology.yaml` (branch 39) | Every third-party image is named `<tag>@<digest>`, with the digest the contract gives for that tag (`images.third_party` with `pin: digest`, `images.base_images`) | left-out.md 6, item 19 |

## Test data

- One data file, `docs/contracts/topology.yaml`, holding the services, the network table and the call
  matrix, so that the contract, the test and the Compose files cannot drift apart silently. The renderer
  holds no table of its own (a test checks this).

## How to run

```
docker compose config --quiet
docker build -f tools/render.Dockerfile --target test .
```

The `test` stage of `tools/render.Dockerfile` renders the Compose files inside the container (the repository
is copied in at build time), compares them with the committed ones and runs the tests of `tests/compose/`
(CPS-01 to CPS-22, CPS-31). CPS-23 to CPS-30 run in `wall-tests`
and in the final clean-state run.
