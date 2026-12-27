# Test plan: preflight

Unit tests in `tests/test_preflight.py`. They run while the stage `test` is built:

```
docker build -f services/preflight/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_05_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | Enough memory and disk gives the one ok line. |
| 02 | Too little memory gives the memory warning with both numbers. |
| 03 | Too little disk gives the disk warning. |
| 04 | An unreadable memory file says could not read and goes on. |
| 05 | Both too small gives both blocks then the same last line. |
| 06 | Exactly the minimum is enough and one byte less is not. |
| 07 | Memtotal is read in bytes and gb means two to the thirty. |
| 08 | The real memory and disk of this container can be read. |
| 09 | The job prints plain text only and exits 0. |
| 10 | The job exits 0 when the machine is far too small. |
| 11 | The settings change the minimums. |
| 20 | A minimum that is not a whole number above 0 is not used. |
| 21 | A memory file without a number is not a crash. |
| 22 | A disk that cannot be read is not a crash. |
| 23 | Without any setting the job still exits 0. |
| 24 | The code opens no network connection. |
| 33 | The message text is short, plain and names the runbook for what to do (branch 55: every line that says what to do ends `How: docs/runbook.md, section 5.`; no host path, no jargon, sentences of at most 22 words). |
| 34 | The last line names the host figure also when all is ok (branch 55: `The platform needs 73 GB of memory, 30 GB of free disk and 5 processors.`, the minimums in use, before `OK.` or `Starting anyway.`). |

## Checked in the running platform

| # | Case | How |
|---|---|---|
| 30 | In a full start the job prints the OK line and exits 0. | `docker compose logs preflight` |
| 31 | With minimums above what the machine has, it prints both warning blocks and `Starting anyway.`, and exits 0. | `docker run --rm --read-only --network none -e PREFLIGHT_MIN_MEMORY_GB=200 -e PREFLIGHT_MIN_DISK_GB=5000 ifp/preflight` |

## Not tested

- Machines other than the one it was run on* (Docker Desktop on macOS, Linux without a
  virtual machine).

\* Not tried.

## Left out on purpose (`docs/design/left-out.md` item 20)

Each line: the case, why it has no test of its own here, and what it would need.

- JPF-06: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): the warning in the console of the one command, before the long steps, with the memory view limited: needs an L4 run with a test override (fault injection); the warning text is tested at L1 (test_02, test_10).
- JPF-08: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): two runs give the same result and leave nothing: needs two L4 runs compared; the job has no volume and a read-only root (its Compose definition, checked in `tests/compose`), so it has nowhere to leave anything.
- JPF-09: left out on purpose, `docs/design/left-out.md` item 20 (added in branch 55 on 2026-12-26 while the owner was away; confirmed by the owner on 2026-12-27, to be written in branch 56): it runs first and a warning stops nothing: needs the start order of a real start (L4); the job always exits 0 (test_10, test_23) and only `welcome` waits for it (`tests/compose/test_dependency_graph.py`).
