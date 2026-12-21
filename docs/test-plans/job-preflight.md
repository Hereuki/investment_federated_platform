# Test plan - one-shot job `preflight`

| | |
|---|---|
| Element | `preflight`: the first job of the one command. It reads what Docker really has and warns before a long start |
| Folder | `services/preflight/` |
| Design | sections 2.1, 7.4, 7.9; fix H5 |
| Enforcement | none |

A **one-shot job** is a container that does one task and exits. Others wait for it to end with success.

## What it must do

1. Read the memory available to Docker and the free disk space where Docker keeps its data.
2. Compare with the stated minimum: 32 GB of memory, 30 GB of disk.
3. Print a plain, short message: the two figures found, the two minimums, and - below a minimum - a warning in
   words a newcomer understands, saying what will likely go wrong (slow start, containers stopped for lack of
   memory, a full disk).
4. Exit with success in both cases: it warns, it does not block the start.
5. Need no network and no volume; finish within a few seconds.

## What it must refuse

- Guessing: when a figure cannot be read it says "could not read", it does not print a made-up number.
- Mounting the Docker control socket to find things out.
- Printing anything that looks like a secret or a host path.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| JPF-01 | L1 | Unit: figures above both minimums (readings faked) | The message states both figures and "enough"; exit code 0 | fix H5 |
| JPF-02 | L1 | Memory below 32 GB | A warning naming the memory figure and the minimum; exit code 0 | fix H5 |
| JPF-03 | L1 | Disk below 30 GB | A warning naming the disk figure and the minimum; exit code 0 | fix H5 |
| JPF-04 | L1 | A reading that fails | "Could not read ..." for that figure; exit code 0 | honesty rule |
| JPF-05 | L1 | The message text | Short sentences; no jargon; no host path; names `docs/runbook.md` for what to do | hand-over |
| JPF-06 | L4 | Run the job in the stack with the container's memory view limited (a test override) | The warning appears in the console of the one command, before the long steps | fix H5 |
| JPF-07 | L4 | Inspect the job's definition in the Compose files | No network, no volume, no Docker socket, a memory limit, log rotation | owner's hand-over rule |
| JPF-08 | L4 | Run it twice | The same result; nothing left behind | design 7.4 |
| JPF-09 | L4 | Start order | It runs first; a warning does not stop the services that follow | design 7.4 |
| JPF-10 | L4 | In the final clean-state run, the person running it compares the printed figures with what `docker info` reports on the host | Equal within rounding; the comparison is noted in `docs/runbook.md` | measured, not assumed |

## Test data

- Faked readings for the unit tests.

## How to run

```
docker compose build python-base
docker build --target test services/preflight
docker compose run --rm preflight
```
