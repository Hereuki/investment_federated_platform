"""What preflight measures and what it says about it (docs/contracts/api/jobs.md, section 1).

Memory: the line "MemTotal" of /proc/meminfo. Inside a container this is the memory Docker
has (under Docker Desktop: the memory of Docker's virtual machine), not the limit of this one
container and not the memory of the Windows host.

Disk: the free space of this container's root file system, which lies on Docker's disk.

GB means 2^30 bytes here, printed with one decimal.
"""

from __future__ import annotations

import os
import shutil

GB = 2**30

# The host figure the owner accepted on 2026-12-25 (topology.md 7.1; api/jobs.md 1): 73 GiB for
# Docker from branch 54 (81 GiB during the Neo4j migration, branches 44 to 53).
HOST_FIGURE_GB = 73
DEFAULT_MIN_MEMORY_GB = HOST_FIGURE_GB
DEFAULT_MIN_DISK_GB = 30
# Below this many processors the Neo4j slots and local-llm share processors (no disjoint sets).
DEFAULT_MIN_CPUS = 5

# Where a person reads what to do about a warning (job-preflight.md, JPF-05): the runbook's
# troubleshooting table. Every line that says how to fix something names it.
RUNBOOK = "docs/runbook.md, section 5"

COULD_NOT_READ_MEMORY = "preflight: could not read the memory size; continuing."
COULD_NOT_READ_DISK = "preflight: could not read the free disk size; continuing."


def read_memory_bytes(path: str = "/proc/meminfo") -> int | None:
    """Total memory in bytes, or None if it cannot be read."""
    try:
        with open(path, encoding="ascii", errors="replace") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    fields = line.split()
                    if len(fields) >= 2 and fields[1].isdigit():
                        return int(fields[1]) * 1024  # the kernel writes kB of 1024 bytes
                    return None
    except OSError:
        return None
    return None


def read_free_disk_bytes(path: str = "/") -> int | None:
    """Free disk space in bytes, or None if it cannot be read."""
    try:
        return int(shutil.disk_usage(path).free)
    except OSError:
        return None


def read_processors() -> int | None:
    return os.cpu_count()


def parse_minimum(raw: str | None, default: int) -> int:
    """The minimum in GB. A missing or wrong value gives the default: preflight never stops
    a start."""
    if raw is None or not raw.strip().isdigit() or int(raw.strip()) <= 0:
        return default
    return int(raw.strip())


def _gb(value: int) -> str:
    return f"{value / GB:.1f}"


def sized_for(min_memory_gb: int) -> str:
    """The figure the memory warning names: it follows the minimum (api/jobs.md 1)."""
    return f"The platform is sized for {min_memory_gb} GB and needs at least {min_memory_gb} GB."


def needs(min_memory_gb: int, min_disk_gb: int, min_cpus: int) -> str:
    """The sentence of the last line that names the minimums (by default the host figure)."""
    return (f"The platform needs {min_memory_gb} GB of memory, {min_disk_gb} GB of free disk "
            f"and {min_cpus} processors.")


def report(memory: int | None, disk: int | None, processors: int | None,
           min_memory_gb: int = DEFAULT_MIN_MEMORY_GB, min_disk_gb: int = DEFAULT_MIN_DISK_GB,
           min_cpus: int = DEFAULT_MIN_CPUS) -> list[str]:
    """The lines preflight prints, in order."""
    lines: list[str] = []
    problem = False
    if memory is None:
        lines.append(COULD_NOT_READ_MEMORY)
    elif memory < min_memory_gb * GB:
        problem = True
        lines += (f"WARNING: Docker has only {_gb(memory)} GB of memory. " + sized_for(min_memory_gb)).split("\n")
        lines += [
            "         Containers may be stopped by the system and answers will be slow.",
            f"         Give Docker more memory, then start again. How: {RUNBOOK}.",
        ]
    if disk is None:
        lines.append(COULD_NOT_READ_DISK)
    elif disk < min_disk_gb * GB:
        problem = True
        lines += [
            f"WARNING: Docker has only {_gb(disk)} GB of free disk. At least {min_disk_gb} GB "
            "are needed for images, models and data.",
            f"         Free some space or give Docker more disk. How: {RUNBOOK}.",
        ]
    if processors and processors < min_cpus:
        problem = True
        lines += [
            f"WARNING: Docker has only {processors} processors. The Neo4j slots and the local model will share them,",
            "         so answers that run a graph algorithm will be slower.",
            f"         Give Docker more processors if you can. How: {RUNBOOK}.",
        ]
    if memory is None and disk is None:
        return lines  # nothing was measured: there is no summary to give
    memory_text = "an unknown amount" if memory is None else f"{_gb(memory)} GB"
    disk_text = "an unknown amount" if disk is None else f"{_gb(disk)} GB"
    processors_text = "an unknown number of" if not processors else str(processors)
    # The last line also names what the platform needs (the definition of done, item 15: the
    # host figure is printed on every start, not only in the warning). The figures are the
    # minimums in use, so they follow the settings like the warnings do.
    lines.append(
        f"preflight: Docker has {memory_text} of memory, {disk_text} of free disk, "
        f"{processors_text} processors. {needs(min_memory_gb, min_disk_gb, min_cpus)} "
        f"{'Starting anyway.' if problem else 'OK.'}"
    )
    return lines
