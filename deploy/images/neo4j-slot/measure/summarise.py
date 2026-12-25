"""Summarise the results of run.sh: every figure over the three runs, the slowest (largest) kept.

    python summarise.py <results folder>

Standard library only. Reads slot-<n>-*, steward-<n>-*, facts-*, timeout-*, idle.txt, cpu.txt.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

MIB = 1024 * 1024


def load(path: pathlib.Path):
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text) if text.strip() else None
    except (OSError, json.JSONDecodeError):
        return None


def cgroup(path: pathlib.Path) -> dict:
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(memory\.peak|memory\.max|anon|file|oom_kill) (\d+)", line)
        if m:
            out[m.group(1)] = int(m.group(2))
        m = re.match(r"^(\d+)\s+/slot/(data/databases/neo4j|data/transactions/neo4j|logs|import)$", line)
        if m:
            out["du_" + m.group(2)] = int(m.group(1)) * 1024
        m = re.match(r"^rss \d+ VmRSS:\s+(\d+) kB (\S+)", line)
        if m:
            out["rss_" + m.group(2)] = int(m.group(1)) * 1024
        m = re.match(r"^-\s+(.+?) \(reserved=\d+KB, committed=(\d+)KB", line)
        if m:
            out["nmt_" + m.group(1).strip()] = int(m.group(2)) * 1024
        m = re.match(r"^Total: reserved=\d+KB, committed=(\d+)KB", line)
        if m:
            out["nmt_Total"] = int(m.group(1)) * 1024
    return out


def phase_peaks(path: pathlib.Path) -> dict:
    peaks: dict[str, int] = {}
    if not path.exists():
        return peaks
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 5:
            peaks[parts[1]] = max(peaks.get(parts[1], 0), int(parts[2]))
    return peaks


def main(folder: str) -> None:
    out = pathlib.Path(folder)
    tag = sys.argv[2] if len(sys.argv) > 2 else ""
    figures: dict[str, list[float]] = {}

    def add(name, value):
        if value is not None:
            figures.setdefault(name, []).append(value)

    digests = {"fastrp": set(), "louvain": set(), "leiden": set(), "wcc": set()}
    for kind in ("slot", "steward"):
        for i in (1, 2, 3):
            pre = out / f"{kind}{tag}-{i}"
            ld = load(pathlib.Path(f"{pre}-load.json"))
            if not ld:
                continue
            for k in ("import_s", "first_start_s", "indexes_s", "fastrp_total_s", "stop_s", "readonly_restart_s", "load_total_s"):
                add(f"{kind}.{k}", ld.get(k))
            heap = max((p.get("heap_used_max", 0) for p in ld.get("heap", {}).values() if isinstance(p, dict)), default=0)
            cg = cgroup(pathlib.Path(f"{pre}-cgroup.txt"))
            add(f"{kind}.memory_peak_MiB", cg.get("memory.peak", 0) / MIB)
            add(f"{kind}.store_MiB", cg.get("du_data/databases/neo4j", 0) / MIB)
            add(f"{kind}.txlogs_MiB", cg.get("du_data/transactions/neo4j", 0) / MIB)
            for key in ("rss_CommunityEntryPoint", "rss_Dapp.name=neo4j", "nmt_Total", "nmt_Java Heap", "nmt_Metaspace", "nmt_Symbol",
                        "nmt_Class", "nmt_Code", "nmt_GC", "nmt_Other", "nmt_Thread"):
                if key in cg:
                    add(f"{kind}.{key}_MiB", cg[key] / MIB)
            for ph, v in phase_peaks(pathlib.Path(f"{pre}-memory.samples")).items():
                add(f"{kind}.cgroup_by_phase.{ph}_MiB", v / MIB)
            alg = load(pathlib.Path(f"{pre}-algorithms.json"))
            if alg:
                heap = max(heap, max((p.get("heap_used_max", 0) for p in alg.get("heap", {}).values() if isinstance(p, dict)), default=0))
                add("slot.projection_s", alg["projection"]["seconds"])
                add("slot.projection_memory_MiB", alg["projection_memory"]["sizeInBytes"] / MIB)
                for name, e in alg["algorithms"].items():
                    add(f"slot.algorithm.{name}_s", e["seconds"])
                    if isinstance(e.get("estimate"), dict):
                        add(f"slot.estimate.{name}_MiB", e["estimate"]["bytesMax"] / MIB)
                    if "partition_sha256" in e:
                        digests[name].add(e["partition_sha256"])
                digests["fastrp"].add(alg["fastrp_digest"]["sha256"])
            if ld.get("fastrp_projection_memory") and isinstance(ld["fastrp_projection_memory"], dict):
                add("slot.fastrp_projection_memory_MiB", ld["fastrp_projection_memory"]["sizeInBytes"] / MIB)
            add(f"{kind}.heap_used_sampled_max_MiB", heap / MIB if heap else None)
            st = load(pathlib.Path(f"{pre}-steward.json"))
            if st:
                for name, e in st["queries"].items():
                    add(f"steward.query.{name}_s", max(e["seconds"]))
    print(f"{'figure':58} {'runs':>5} {'kept (max)':>12}   all runs")
    for name in sorted(figures):
        vals = figures[name]
        print(f"{name:58} {len(vals):>5} {max(vals):>12.3f}   {', '.join(f'{v:.3f}' for v in vals)}")
    print()
    for k, v in digests.items():
        if v:
            print(f"fact 5: {k}: {len(v)} distinct digest(s) over the runs -> {'EQUAL' if len(v) == 1 else 'NOT EQUAL'}")


if __name__ == "__main__":
    main(sys.argv[1])
