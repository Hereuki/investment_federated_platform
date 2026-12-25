"""The call caps of traversals and algorithms (api/query-api.md 4.3, step 1; api/opa-policy.md 6.1).

    caps.graph_calls_per_session              traversals and algorithms of one session (proposed 4)
    caps.algorithm_calls_per_person_per_hour  algorithms of one person (`sub`) in the last hour (proposed 30)

Counted in memory per instance, per `sid` and per `sub`, like caps.xregion_queries_per_session.
The counts (this call not counted) go into the policy input of step 11
(request.graph_calls_in_session, request.algorithm_calls_by_person_last_hour), and a count that
reached its cap is refused again at step 12a with 429 graph_call_cap_reached. A restart forgets
the counts (a stated limit).
"""

from __future__ import annotations

import time
from collections import deque

SESSION_KEEP_SECONDS = 1200   # a session lives at most 900 s (build tests); its count is dropped after
HOUR_SECONDS = 3600


class CallCounter:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.sessions: dict[str, tuple[int, float]] = {}
        self.algorithms: dict[str, deque] = {}

    def _prune(self, now: float) -> None:
        for key, (_, seen) in list(self.sessions.items()):
            if now - seen > SESSION_KEEP_SECONDS:
                del self.sessions[key]
        for key, times in list(self.algorithms.items()):
            while times and now - times[0] >= HOUR_SECONDS:
                times.popleft()
            if not times:
                del self.algorithms[key]

    def counts(self, sid: str, person: str, kind: str) -> dict:
        """The policy input's counts (api/opa-policy.md 6.1): 0 for what does not apply."""
        self._prune(self.clock())
        return {"graph_calls_in_session": self.sessions.get(sid, (0, 0.0))[0],
                "algorithm_calls_by_person_last_hour": len(self.algorithms.get(person, ())) if kind == "algorithm"
                else 0}

    def reached(self, counts: dict, kind: str, caps: dict) -> bool:
        return counts["graph_calls_in_session"] >= caps["graph_calls_per_session"] or (
            kind == "algorithm" and counts["algorithm_calls_by_person_last_hour"]
            >= caps["algorithm_calls_per_person_per_hour"])

    def add(self, sid: str, person: str, kind: str) -> None:
        now = self.clock()
        self.sessions[sid] = (self.sessions.get(sid, (0, 0.0))[0] + 1, now)
        if kind == "algorithm":
            self.algorithms.setdefault(person, deque()).append(now)
        self._prune(now)
