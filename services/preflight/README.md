# preflight

The image `ifp/preflight`. A job: it runs once at the start and exits.
Contract: `docs/contracts/api/jobs.md`, section 1.

## What it does

It reads three numbers and prints them:

- **Memory.** The line `MemTotal` of `/proc/meminfo`. Inside a container this is the memory
  Docker has. On Docker Desktop it is the memory given to Docker. It is not the small limit
  of this one container.
- **Free disk.** The free space of the container's root file system. That is the disk Docker
  keeps images, containers and volumes on.
- **Processors.** The number the container sees.

Below a minimum it prints a plain warning that says what was found, what is needed and what
to do. Then the start goes on. **It always exits with code 0.** A small machine gets a
warning, not a refused start.

A good machine (the form of the line from branch 55, with the default minimums; the figures
of Docker are an example, not a measurement):

```
preflight: Docker has 80.0 GB of memory, 923.6 GB of free disk, 12 processors. The platform needs 73 GB of memory, 30 GB of free disk and 5 processors. OK.
```

A machine below the minimums (the same machine, with the minimums set to 200 and 5000; the
wording of branch 55, not measured again):

```
WARNING: Docker has only 62.7 GB of memory. The platform is sized for 200 GB and needs at least 200 GB.
         Containers may be stopped by the system and answers will be slow.
         Give Docker more memory, then start again. How: docs/runbook.md, section 5.
WARNING: Docker has only 923.6 GB of free disk. At least 5000 GB are needed for images, models and data.
         Free some space or give Docker more disk. How: docs/runbook.md, section 5.
preflight: Docker has 62.7 GB of memory, 923.6 GB of free disk, 12 processors. The platform needs 200 GB of memory, 5000 GB of free disk and 5 processors. Starting anyway.
```

The last line always names the minimums in use (by default the host figure: 73 GB, 30 GB,
5 processors). Every line that says what to do names `docs/runbook.md`, section 5, where the
steps are written.

A number that cannot be read gives `preflight: could not read the memory size; continuing.`
(or the same line for the disk).

It prints plain text only, no JSON log line.

One GB is 2^30 bytes here. A machine set to "32 GB" reports a little less than 32 x 2^30
bytes, because the kernel keeps some for itself. So a machine set to exactly 32 GB gets the
memory warning. See "contract gaps" in the hand-over notes of this branch.

## Settings

| Variable | Kind | Meaning | Value in the topology |
|---|---|---|---|
| `PREFLIGHT_MIN_MEMORY_GB` | whole number, optional | The least memory, in GB. Default 32. | `32` |
| `PREFLIGHT_MIN_DISK_GB` | whole number, optional | The least free disk space, in GB. Default 30. | `30` |

A value that is not a whole number above 0 is not used: the default is taken and the job
goes on. The job reads no other setting.

## How it runs

Started with `python -m app`. User 10001, read-only root file system, no network, no volume.
It only reads and prints.

## Build and test

From the repository root. Only Docker is needed. The base image must exist first
(`docker compose build` does that; by hand see `deploy/images/python-base/README.md`).

```
docker build -f services/preflight/Dockerfile -t ifp/preflight .
docker build -f services/preflight/Dockerfile --target test .
```

The second command runs the unit tests of `tests/`. The cases are in `TESTPLAN.md`.

## Measured

- Test stage: 24 tests pass (16 test functions, some with several inputs).
- In the full start on the build machine the job printed the OK line above and exited 0.
- A hardened container (read-only, no network) printed the warning block above and exited 0.
- What Docker reports on macOS and on Linux without a virtual machine may differ in detail*.
  Only one machine (Windows 11, Docker Desktop) was tried.

\* Not measured.
