# Test plan - one-shot job `volumes-init`

| | |
|---|---|
| Element | `volumes-init`: a first job that prepares the shared volumes |
| Folder | declared in `deploy/compose/global.yaml` (a few lines of shell) |
| Design | sections 2.1, 7.3, 7.4; fix H4 |
| Enforcement | none directly; it is what lets non-root, read-only containers read their keys and hand-off files |

A **volume** is storage Docker keeps for containers. A new volume belongs to whichever container mounts it
first, so without this job the start order would decide who can read what.

## What it must do

1. Create the folder layout of every shared volume: the keys volume of each cell (one sub-folder per owner,
   one for public halves), the slots volume, the build-credentials volume, the landing volumes, the global
   reference pack, the models volume, the audit anchor volume.
2. Hand each to user id 10001 and group id 10001, which every in-house image runs as; and give the Neo4j
   slot image's user read access to its slot folder.
3. Set permissions so that a private-key folder is readable by its owner only.
4. Be safe to run again: a second run changes nothing and deletes nothing.
5. Finish before any service that mounts one of these volumes starts.

## What it must refuse

- Deleting or emptying an existing volume's content.
- Leaving a private-key folder readable by "others".
- Needing the network or the Docker socket.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| JVI-01 | L2 | Run on empty volumes; list owners and modes | Every shared folder belongs to 10001:10001; private-key folders are owner-only | fix H4 |
| JVI-02 | L2 | Put a file in a volume; run again | The file is still there, with the same content | design 7.4 |
| JVI-03 | L2 | As user 10001 in another container: write to its own folder; read a public-key folder mounted read-only; write to it | Works; works; refused | design 7.3 |
| JVI-04 | L2 | As the Neo4j slot image's user (10001): read its slot folder `neo4j-slot-<nn>/` | Works | fix H4 |
| JVI-05 | L4 | In the Compose files: every service that mounts a shared volume | Depends on `volumes-init` having completed successfully | fix H4 |
| JVI-06 | L4 | In the Compose files: the job itself | No network, no Docker socket, log rotation, a memory limit | hand-over |
| JVI-07 | L4 | Fresh start of the whole stack | No service fails with "permission denied" on a volume (search every container's log) | fix H4 |
| JVI-08 | L4 | A service's private-key sub-folder mounted into another service (attempt in a test override) | The other service's user cannot read it; and in the real files no service mounts another's private folder | design 7.3 |
| JVI-09 | L4 | After `docker compose down` (no `-v`) and up | The job runs again and changes nothing; keys and data are intact | design 7.4 |

## Test data

- Empty volumes; one pre-filled volume.

## How to run

```
docker compose run --rm volumes-init
docker compose --profile test run --rm wall-tests -k volumes
```
