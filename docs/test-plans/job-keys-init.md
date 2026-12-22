# Test plan - one-shot job `keys-init`

| | |
|---|---|
| Element | `keys-init-<cell>`: makes the cell's key pairs on first start |
| Folder | `services/keys-init/` |
| Design | sections 2.6, 7.3, 7.4; build brief shape 4 |
| Enforcement | none itself; every signature check in the cell depends on these keys |

A **key pair** has a private half (used to sign; kept by one service) and a public half (used to check; given
to everyone who must verify).

## What it must do

1. On first start, generate for its cell: one pair per in-house service (for service assertions); the
   session-token signing pair (session service); the envelope-signing pair (query API).
2. Write each private half into the folder only its owner mounts; write every public half into the shared
   read-only folder for verifiers.
3. Write files under a temporary name, then rename them, so that no reader sees half a key.
4. On a later start, find the keys present and do nothing: keys are never regenerated over existing ones.
5. Use different keys in the two cells.

## What it must refuse

- Overwriting an existing key.
- Writing a private half anywhere a second service can read it.
- Printing key material in logs.
- Any committed or built-in private key: none exists in the repository or in an image.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| JKI-01 | L1 | Run into an empty folder (unit, temporary folder) | One pair per service, the session pair, the envelope pair; each private file owner-only | shape 4 |
| JKI-02 | L1 | Run again | No file changes (compare checksums) | design 7.4 |
| JKI-03 | L1 | Sign with each private half and verify with its public half; verify with another service's public half | Passes; fails | design 7.2 |
| JKI-04 | L1 | Stop the job half-way (kill during writing) and run again | No half-written key is left under a final name; the missing ones are created | review 1 finding 1.8 |
| JKI-05 | L1 | Search the job's output and logs for key material | None | conventions: logs |
| JKI-06 | L4 | Compare EU and US public keys | All different | design 7.3 |
| JKI-07 | L4 | A session token of the EU cell checked with the US public key | Fails | design 7.8 |
| JKI-08 | L4 | In the Compose files: which service mounts which private folder | Each private folder is mounted by exactly one service; the public folder is mounted read-only | design 7.3 |
| JKI-09 | L4 | Search the repository and every built image layer list for private-key files | None | owner's rule: never commit keys |
| JKI-10 | L4 | `docker compose down` (no `-v`) and up | The same keys; tokens checked after the restart with keys from before still verify until they expire | design 7.4 |
| JKI-11 | L4 | `docker compose down -v` and up | New keys; everything works | supported reset |
| JKI-12 | L4 | A registered system's key (the sample system) | Present for the systems door; the token issued to the system is bound to it | fix G1 |

## Test data

- None beyond temporary folders.

## How to run

```
docker compose build python-base
docker build --target test services/keys-init
docker compose --profile test run --rm wall-tests -k keys
```
