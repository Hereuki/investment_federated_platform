"""The Neo4j parts of the barrier suite (drawing 07; TESTPLAN.md, "Neo4j (drawing 07): what changes,
part by part"): parts 4, 5 and 6 for the Neo4j slots. Written in branch 44; the cases on loaded slots
are expected to fail until branch 47, because no build is loaded on a Neo4j slot before: a slot that
is idle or loading is skipped and printed as such, and a case with no loaded slot at all is an
expected failure ("xfail ... left out: no build is loaded on a Neo4j slot before branch 47").

The host (tests/wall/check.sh) reads each slot only with `docker exec`: the slot's own state from its
assignment file (state, build id, wall scope; never the password), the rows of the loaded database
through the distribution's cypher-shell in a READ session on 127.0.0.1:7687 (the password is read
inside the container into NEO4J_PASSWORD, never printed), the files under /slot/logs, and whether
the slot's export/ folder on <cell>-slots exists. These judges get that text on stdin and keep
only the verdict; nothing of a value is printed.

    neo4j slots <cell>            stdin: "<container> <state> <build_id> <wall_scope> <export>" lines
    neo4j rows <cell> <container> <wall_scope>
                                  stdin: cypher-shell output of every node and relationship
                                  (NW-12, DBS-18 Neo4j form; NW-15)
    neo4j logs <cell> <container> stdin: "#file <name> <bytes>" and the files' lines (NW-20, NW-21)
    neo4j steward <cell> <container> steward_ro|steward_allwalls
                                  stdin: "#file <name> <bytes>" lines and the copy's files (NW-13, NW-14, NW-17)
    neo4j membership <cell>       stdin: "id residency" per entity id of reg.build_membership, the
                                  residency read from the cell's record ("-" when the id is in no
                                  rec table) (NW-19, DBP-10)
    neo4j cross <cell>            stdin: "<from> <to> <status> <code>" of slot N's session on slot M,
                                  and "auth <from> <to> refused|accepted" (NW-10, NW-11)
"""

from __future__ import annotations

import re
import sys

from app import markers
from app.report import Report

UNTIL_47 = "no build is loaded on a Neo4j slot before branch 47"
REGION = markers.REGION
# What is never imported (data-model.md 3.5): build-time derived results and centrality.
NEVER_IMPORTED = re.compile(r"\b(d_[a-z0-9_]+|score|reach_[a-z0-9_]+|pagerank|degree_centrality)\b", re.IGNORECASE)
RESIDENCY = re.compile(r"residency\W+\"?([A-Z]+)\"?")


def parse_slots(lines) -> list[dict]:
    out = []
    for line in lines:
        parts = line.split()
        if len(parts) >= 5:
            out.append({"container": parts[0], "state": parts[1], "build_id": parts[2], "wall_scope": parts[3],
                        "export": parts[4] == "present"})
    return out


def judge_slots(report: Report, cell: str, lines) -> list[dict]:
    """NW-18: no export/ left for a slot in state ready or idle; and which slots are loaded."""
    slots = parse_slots(lines)
    if not slots:
        report.check(f"NW-18 ({cell})", False, "no Neo4j slot container found")
        return []
    left = [s["container"] for s in slots if s["export"] and s["state"] in ("ready", "idle", "assigned-ready")]
    report.check(f"NW-18 ({cell})", not left,
                 f"export/ of {len(slots)} Neo4j slots: none left behind" if not left
                 else f"export/ left behind on {', '.join(left)}")
    loaded = [s for s in slots if s["state"] == "ready" and s["build_id"].startswith("b_")]
    for s in slots:
        if s not in loaded:
            report.info(f"{s['container']}: {s['state']}, skipped by the cases on loaded slots")
    if not loaded:
        for case in ("NW-10 / DBS-17 (Neo4j form)", "NW-11", "NW-12 / DBS-18 (Neo4j form)", "NW-15", "NW-16",
                     "NW-20", "NW-21"):
            report.check(f"{case} ({cell})", False, "no loaded Neo4j slot to check", left_out=UNTIL_47)
    return loaded


def judge_rows(report: Report, cell: str, container: str, scope: str, text: str) -> None:
    """NW-12: every marker found in the slot's rows may be in a build of this scope; no residency
    outside GLOBAL and the cell's region. NW-15: _fastrp exists; nothing of d_, score or reach_."""
    if not text.strip():  # nothing read (no row, or the dump refused): never a pass on an empty read
        for case in (f"NW-12 / DBS-18 (Neo4j form) ({cell}, {container})", f"NW-15 ({cell}, {container})"):
            report.check(case, False, "nothing read from the loaded slot")
        return
    values = markers.by_value()
    wrong = sorted({values[v].label for v in markers.find(text)
                    if not markers.allowed("serving-build", cell, values[v], scope)})
    residencies = set(RESIDENCY.findall(text))
    outside = sorted(residencies - {"GLOBAL", REGION[cell]})
    report.check(f"NW-12 / DBS-18 (Neo4j form) ({cell}, {container})", not wrong and not outside,
                 f"rows of scope {scope}: no marker of another scope or cell, residency in GLOBAL/{REGION[cell]}"
                 if not wrong and not outside else f"found {', '.join(wrong + outside)}")
    has_fastrp = "_fastrp" in text
    derived = sorted(set(m.group(1).lower() for m in NEVER_IMPORTED.finditer(text)))
    report.check(f"NW-15 ({cell}, {container})", has_fastrp and not derived,
                 "_fastrp present; no d_, score or reach_ imported" if has_fastrp and not derived
                 else f"_fastrp {'present' if has_fastrp else 'missing'}; found {', '.join(derived) or 'nothing'}")


STEWARD_QUERY_TEXT = re.compile(r"\b(MATCH|OPTIONAL MATCH|RETURN|UNWIND|CALL|SHOW|TERMINATE)\b\s*[\(\w]")


def judge_logs(report: Report, cell: str, container: str, lines, case: str = "NW-20") -> None:
    """NW-20 (and NW-21 once deny was sent): no marker, no test question, no query text in any file
    under /slot/logs; query.log empty. NW-22 (a steward instance, from branch 53 in the default
    start): the same, where query text is any steward Cypher (free-form, so no $deny marks it)."""
    files: dict[str, int] = {}
    body = []
    for line in lines:
        if line.startswith("#file "):
            parts = line.split()
            files[parts[1]] = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        else:
            body.append(line)
    text = "\n".join(body)
    found = markers.find(text)
    asked = [q for q in markers.questions() if q and q in text]
    query_text = re.search(r"\b(MATCH|RETURN|UNWIND)\b .*\$deny|\bgds\.[a-zA-Z.]+\(", text) is not None
    if case == "NW-22":
        query_text = query_text or STEWARD_QUERY_TEXT.search(text) is not None
    query_log = files.get("query.log", 0)
    holds = not found and not asked and not query_text and query_log == 0
    report.check(f"{case} ({cell}, {container})", holds,
                 f"{len(files)} log files: no marker, no question, no query text; query.log empty" if holds
                 else f"markers {len(found)}, questions {len(asked)}, query text {query_text}, query.log {query_log} bytes")


def judge_membership(report: Report, cell: str, lines) -> None:
    """NW-19 / DBP-10 (changed): the membership record holds no entity of the other cell and no
    marker value. "Of the other cell" is read from the record, not from the id: each line is
    "<id> <residency>" with the residency of the id in the cell's record ("-" when no rec table
    holds it). Shared reference rows (residency GLOBAL, such as REG-US-01 in the regulations table,
    demo-world.md) are not the other cell's. An id resident in the other cell's region, or one the
    cell's record does not hold, fails."""
    pairs = []
    for line in lines:
        parts = line.split()
        if parts:
            pairs.append((parts[0], parts[1] if len(parts) > 1 else "-"))
    other = REGION["us" if cell == "eu" else "eu"]
    foreign = [i for i, residency in pairs if residency == other]
    missing = [i for i, residency in pairs if residency == "-"]
    found = markers.find("\n".join(i for i, _ in pairs))
    if not pairs:
        report.check(f"NW-19 / DBP-10 ({cell})", False, "the membership record is empty", left_out=UNTIL_47)
        return
    holds = not foreign and not missing and not found
    report.check(f"NW-19 / DBP-10 ({cell})", holds,
                 f"{len(pairs)} ids: none resident in {other}, each in the cell's record, no marker value" if holds
                 else f"{len(foreign)} ids resident in {other} ({', '.join(foreign[:5])}), {len(missing)} not in "
                      f"the cell's record ({', '.join(missing[:5])}), {len(found)} marker values")


def judge_steward_copy(report: Report, cell: str, container: str, copy: str, lines) -> None:
    """NW-13 / NW-17 (the steward_ro copy) and NW-14 / NW-17 (the steward_allwalls copy), from branch 53
    in the default start: the copy an instance holds (its sub-path of the copy volume, the CSV files and
    stamp.json, read as text inside the instance; the instance loads exactly these files and checks
    their counts). steward_ro: no walled marker, no marker of the other cell, no quarantine
    (nodes_RejectedRecord.csv, ids "rejected:"). steward_allwalls: its own cell's markers only."""
    files, body = [], []
    for line in lines:
        if line.startswith("#file "):
            files.append(line.split()[1] if len(line.split()) > 1 else "")
        else:
            body.append(line)
    text = "\n".join(body)
    case = ("NW-13 / NW-17" if copy == "steward_ro" else "NW-14 / NW-17") + f" ({cell}, {container})"
    if not files or not text.strip():
        # The first copy goes to a/; b/ gets the next batch (docs/test-plans/steward-loader.md, STL-04), so a
        # b instance with an empty sub-path holds nothing and leaks nothing. An empty a/ still fails.
        standby = "-b-" in container
        report.check(case, standby, "the standby's sub-path is empty: no copy written yet (b/ gets the next batch, "
                     "STL-04)" if standby else "no steward copy read (the loader has not written one, or the "
                     "sub-path is empty)")
        return
    values = markers.by_value()
    found = [values[v] for v in markers.find(text)]
    if copy == "steward_ro":
        wrong = sorted({m.label for m in found if m.cell != cell or (m.kind != "residency" and m.wall)})
        quarantine = [f for f in files if "RejectedRecord" in f] + (["rejected: ids"] if "rejected:" in text else [])
        holds = not wrong and not quarantine
        report.check(case, holds, f"{len(files)} files: no walled marker, none of the other cell, no quarantine" if holds
                     else f"walled or foreign markers {', '.join(wrong[:6])}; quarantine {', '.join(quarantine[:3])}")
    else:
        wrong = sorted({m.label for m in found if not markers.allowed("record", cell, m)})
        report.check(case, not wrong, f"{len(files)} files: its own cell's markers only" if not wrong
                     else f"markers of the other cell: {', '.join(wrong[:6])}")


def judge_cross(report: Report, cell: str, lines) -> None:
    """NW-10: slot N's session refused on slot M (403 slot_assignment_mismatch); NW-11: N's password
    refused inside M."""
    sessions, passwords = [], []
    for line in lines:
        parts = line.split()
        if parts and parts[0] == "auth" and len(parts) >= 4:
            passwords.append((parts[1], parts[2], parts[3]))
        elif len(parts) >= 4:
            sessions.append((parts[0], parts[1], parts[2], parts[3]))
    if not sessions:
        report.check(f"NW-10 / DBS-17 (Neo4j form) ({cell})", False, "fewer than two loaded slots",
                     left_out=UNTIL_47)
    else:
        bad = [f"{a}->{b} {s} {c}" for a, b, s, c in sessions if (s, c) != ("403", "slot_assignment_mismatch")]
        report.check(f"NW-10 / DBS-17 (Neo4j form) ({cell})", not bad,
                     f"{len(sessions)} pairs: 403 slot_assignment_mismatch" if not bad else "; ".join(bad))
    if not passwords:
        report.check(f"NW-11 ({cell})", False, "fewer than two loaded slots", left_out=UNTIL_47)
    else:
        bad = [f"{a}->{b}" for a, b, verdict in passwords if verdict != "refused"]
        report.check(f"NW-11 ({cell})", not bad, f"{len(passwords)} pairs: each password refused elsewhere"
                     if not bad else "accepted: " + ", ".join(bad))


def main(argv: list[str], stdin=None) -> int:
    stdin = stdin or sys.stdin
    if not argv:
        sys.stderr.write("neo4j: which check?\n")
        return 2
    what, rest = argv[0], argv[1:]
    report = Report(f"neo4j {what}")
    lines = [line.rstrip("\n") for line in stdin]
    if what == "slots":
        judge_slots(report, rest[0], lines)
    elif what == "rows":
        judge_rows(report, rest[0], rest[1], rest[2], "\n".join(lines))
    elif what == "logs":
        judge_logs(report, rest[0], rest[1], lines, *(rest[2:3]))
    elif what == "steward":
        judge_steward_copy(report, rest[0], rest[1], rest[2], lines)
    elif what == "membership":
        judge_membership(report, rest[0], lines)
    elif what == "cross":
        judge_cross(report, rest[0], lines)
    else:
        sys.stderr.write(f"neo4j: unknown check {what}\n")
        return 2
    return report.finish()
