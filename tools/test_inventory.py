"""The test inventory of the definition of done, item 8 (docs/plan/delivery-plan.md, section 7):
every element has a test plan and test code, and every test in the plans either passes or is
listed, with its reason, as belonging to something left out on purpose.

Reads the repository only (no Docker, no network); writes a report on standard output.

    git archive HEAD | docker run --rm -i python:3.13-slim sh -c \
        'mkdir /r && cd /r && tar -x && python tools/test_inventory.py'
    python tools/test_inventory.py [--all]        (a developer's host, Python 3.12 or newer)

What it does:

1. Every case id of the plans: each table row of docs/test-plans/*.md that starts with an id such
   as `ARK-09` (two to four capitals, a hyphen, two digits).
2. For each id: is it named in test code (a file under a tests/, checks/, l2/ or suite/ folder, or
   any *.sh, *.py, *.ts, *.tsx, *.rego file outside docs/), as `ARK-09`, `ark09` or `ark_09`;
   and what the elements' TESTPLAN.md files (and tests/*/TESTPLAN.md) say of it. A TESTPLAN line
   that names the id, or a range that holds it ("ACL-01 to ACL-06", "ACL-01..06"), is read for
   its state: FAIL, left out (branch 34, cross-region, left-out.md), expected failure, pass,
   not run, or only named. A case left out on purpose is recorded on a line of its element's
   TESTPLAN.md that says "left out" and names `docs/design/left-out.md` (the item that lists it).
3. Every expected failure and skip in the test code (pytest xfail / skip / skipif, `it.skip`,
   `test.skip`, and the "xfail" lines a check script prints), with its reason, classified: left
   out on purpose (branch 34 / cross-region / left-out.md / EU-only scope), run at another level
   (the reason points to the L2/L3/L4 check or branch where it runs), or other.

The report ends with the lists a person must look at: ids named in no test code, ids whose
state is neither pass nor left out, and markers whose reason is "other". Exit code 0 always: the
report is read, not gated.
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ID = re.compile(r"\b([A-Z]{2,4})-(\d{2})([a-z]?)\b")
ROW = re.compile(r"^\|\s*([A-Z]{2,4}-\d{2}[a-z]?)\s*\|")
RANGE = re.compile(r"\b([A-Z]{2,4})-(\d{2})\s*(?:to|-|\.\.|–)\s*(?:\1-)?(\d{2})\b")
CODE_EXT = (".py", ".sh", ".ts", ".tsx", ".rego", ".mjs")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".claude", "generated", "architecture"}
LEFT_OUT = re.compile(r"branch 34|cross-region|xregion|left[- ]out|left_out|EU-only|EU only|not built in this build",
                      re.IGNORECASE)
ELSEWHERE = re.compile(r"\bL[1-4]\b|stack_check|checks/|on the (running )?(platform|stack)|branch \d{2}|runs (in|at|on)|"
                       r"compose|gate|integration|hosted_stack_check|not run in this image|throw-away", re.IGNORECASE)
MARKER = re.compile(r"(pytest\.mark\.xfail|pytest\.mark\.skip(?:if)?|pytest\.skip|pytest\.xfail|\bit\.skip|\btest\.skip|"
                    r"describe\.skip|echo \"xfail|echo 'xfail|^\s*xfail\b)")


def walk():
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            yield os.path.join(base, name)


def rel(path: str) -> str:
    return os.path.relpath(path, ROOT).replace("\\", "/")


def read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (UnicodeDecodeError, OSError):
        return ""


def plan_ids() -> dict[str, str]:
    out = {}
    folder = os.path.join(ROOT, "docs", "test-plans")
    for name in sorted(os.listdir(folder)):
        if name.endswith(".md"):
            for line in read(os.path.join(folder, name)).splitlines():
                found = ROW.match(line)
                if found:
                    out.setdefault(found.group(1), name)
    return out


def code_files() -> list[str]:
    return [p for p in walk() if p.endswith(CODE_EXT) and not rel(p).startswith("docs/")]


def ids_in(text: str) -> set[str]:
    """The ids a text names, ranges expanded."""
    found = {f"{a}-{n}{s}" for a, n, s in ID.findall(text)}
    for prefix, first, last in RANGE.findall(text):
        if int(first) < int(last) <= int(first) + 40:
            found |= {f"{prefix}-{n:02d}" for n in range(int(first), int(last) + 1)}
    return found


def state_of(line: str) -> str:
    low = line.lower()
    if re.search(r"(?<!x)\bfail\b", line) and "no fail" not in low and "fail closed" not in low:
        if not re.search(r"\b(pass|passes|passed)\b", low):
            return "FAIL"
    if LEFT_OUT.search(line) and ("xfail" in low or "expected failure" in low or "left out" in low or "34" in line):
        return "left out"
    if "xfail" in low or "expected failure" in low:
        return "expected failure"
    if re.search(r"\b(pass|passes|passed|ok)\b", low):
        return "pass"
    if "not run" in low or "placeholder" in low:
        return "not run"
    return "named"


RANK = {"pass": 0, "left out": 1, "expected failure": 2, "not run": 3, "named": 4, "FAIL": 5}


def main(argv: list[str]) -> int:
    show_all = "--all" in argv
    plans = plan_ids()
    code_text = {rel(p): read(p) for p in code_files()}
    joined = "\n".join(code_text.values())
    lower = joined.lower()

    states: dict[str, list[tuple[str, str]]] = defaultdict(list)
    testplans = [p for p in walk() if os.path.basename(p) == "TESTPLAN.md"]
    for path in testplans:
        for line in read(path).splitlines():
            for case in ids_in(line) & plans.keys():
                states[case].append((rel(path), state_of(line)))

    # The folders of an element: those whose TESTPLAN.md names the prefix. A test there named by
    # its number only (test_03_..., the jobs' style) counts for that element's case. A line that
    # leaves a case out on purpose does not make its folder hold that element's tests (branch 55:
    # the jobs' TESTPLANs list their left-out cases, and the jobs number their tests on their own).
    folders: dict[str, set[str]] = defaultdict(set)
    for path in testplans:
        for line in read(path).splitlines():
            if state_of(line) == "left out":
                continue
            for prefix in {case.split("-")[0] for case in ids_in(line) & plans.keys()}:
                folders[prefix].add(rel(os.path.dirname(path)) + "/")
    rows = []
    for case, plan in sorted(plans.items()):
        prefix, number = case.split("-")
        forms = (case, f"{prefix.lower()}{number}", f"{prefix.lower()}_{number}")
        in_code = case in joined or any(form in lower for form in forms[1:]) or any(
            re.search(rf"def test_0?{int(number[:2])}_", text)
            for path, text in code_text.items() if any(path.startswith(f) for f in folders.get(prefix, ())))
        best = min((s for _, s in states.get(case, [])), key=RANK.get, default="not in any TESTPLAN.md")
        rows.append((case, plan, in_code, best))

    print("# Test inventory (definition of done, item 8)\n")
    print(f"{len(plans)} case ids in docs/test-plans/*.md, {len(testplans)} TESTPLAN.md files, "
          f"{len(code_text)} test code files read.\n")
    by_state = Counter(best for *_, best in rows)
    print("| State in the TESTPLAN files (best line) | Cases |\n|---|---|")
    for state, count in sorted(by_state.items(), key=lambda item: RANK.get(item[0], 9)):
        print(f"| {state} | {count} |")
    print(f"\nNamed in test code: {sum(1 for r in rows if r[2])} of {len(rows)}; named in test code or recorded as "
          f"passing in a TESTPLAN.md: {sum(1 for r in rows if r[2] or r[3] == 'pass')} of {len(rows)}.\n")

    markers = []
    for path, text in code_text.items():
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            if MARKER.search(line):
                reason = " ".join(l.strip() for l in lines[number - 1:number + 2])[:260]
                kind = "left out" if LEFT_OUT.search(reason) else "elsewhere" if ELSEWHERE.search(reason) else "other"
                markers.append((path, number, kind, reason))
    print("| Expected failures and skips in test code | Count |\n|---|---|")
    for kind, count in Counter(k for _, _, k, _ in markers).most_common():
        print(f"| {kind} | {count} |")

    print("\n## To look at\n")
    print("### Case ids named in no test code and not recorded as passing\n")
    for case, plan, in_code, best in rows:
        if not in_code and best != "pass":
            print(f"- {case} ({plan}): {best}")
    print("\n### Case ids whose best state is neither pass nor left out\n")
    for case, plan, in_code, best in rows:
        if best not in ("pass", "left out"):
            where = sorted({p for p, _ in states.get(case, [])})
            print(f"- {case} ({plan}): {best}{' - ' + ', '.join(where) if where else ''}")
    print("\n### Markers whose reason is not 'left out' or 'runs elsewhere'\n")
    for path, number, kind, reason in markers:
        if kind == "other" or show_all:
            print(f"- {path}:{number} [{kind}] {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
