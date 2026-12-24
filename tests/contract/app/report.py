"""One line per check, as every check of the repository prints them:

    ok    <case>: <what holds>
    FAIL  <case>: <what does not hold>
    xfail <case>: <what does not hold> (left out: <reason>)
    XPASS <case>: <what holds although it is listed as left out> (<reason>)

The summary line is the last line; the exit code is 0 only when no line is FAIL or XPASS.
Nothing of a fact, a token or a question is ever printed: details are status codes, error codes,
names and counts.
"""

from __future__ import annotations

import sys


class Report:
    def __init__(self, title: str, out=None):
        self.title = title
        self.out = out or sys.stdout
        self.counts = {"ok": 0, "FAIL": 0, "xfail": 0, "XPASS": 0}

    def line(self, kind: str, case: str, detail: str) -> None:
        self.counts[kind] += 1
        self.out.write(f"{kind:<5} {case}: {detail}\n")
        self.out.flush()

    def check(self, case: str, holds: bool, detail: str, *, left_out: str | None = None) -> bool:
        if left_out:
            self.line("XPASS" if holds else "xfail", case, f"{detail} (left out: {left_out})")
        else:
            self.line("ok" if holds else "FAIL", case, detail)
        return holds

    def info(self, text: str) -> None:
        self.out.write(f"      | {text}\n")
        self.out.flush()

    @property
    def failed(self) -> int:
        return self.counts["FAIL"] + self.counts["XPASS"]

    def finish(self) -> int:
        c = self.counts
        verdict = "all hold" if self.failed == 0 else f"{self.failed} FAILED"
        self.out.write(f"{self.title}: {verdict} (ok {c['ok']}, FAIL {c['FAIL']}, xfail {c['xfail']}, "
                       f"XPASS {c['XPASS']})\n")
        self.out.flush()
        return 0 if self.failed == 0 else 1
