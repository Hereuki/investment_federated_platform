"""ONT-21 (docs/test-plans/neo4j-supervisor.md; written in branch 39), the turn half. Run by
checks/ont21_check.sh AFTER services/ask-service/checks/slice_check.py (its `if __name__` block cut
off), in portal-eu: signin(), ask(), follow(), check(), turn_body() and QUESTION come from there,
so the turn is made exactly as the portal makes it.

    python - turn <variant>      rob.risk (PERSON_TOKEN) asks the slice question in M-EU-001 while
                                 the registry's live entry of the Risk view of eu-m001 points at
                                 the Risk build of eu-m002 and its slot (variant "build"), or at
                                 the build of eu-m001 with the slot of eu-m002 (variant "slot"),
                                 or after the registry was put back (variant "restored")

What must hold in the two changed variants: the turn ends without any fact (no row of the other
build reaches the person), and nothing of M-EU-002 is in the stream (its marker, its planted
exposures and NAV). The alarm and the supervisor's refusal are read from the logs by the shell.
After the restore the slice question is answered again with the facts of M-EU-001.
"""

import sys as _sys

M002 = ["WALLMARK-MEU002-", "720002.22"]  # its marker and its NAV (demo-world.md 7.3)


def ont21_turn(person: str, variant: str) -> None:
    created = ask("POST", "/v1/turns", person, turn_body())
    if not check(f"ONT-21 ({variant}) the turn is accepted ({created.status_code})", created.status_code == 201,
                 created.text[:300]):
        return
    made = created.json()
    events, raw = follow(person, made["turn_id"])
    kinds = {}
    for _, kind, data in events:
        kinds.setdefault(kind, []).append(data)
    done = (kinds.get("done") or [{}])[-1]
    facts = [fact for item in kinds.get("evidence") or [] for fact in item["envelope"]["facts"]]
    codes = sorted({str(e.get("code")) for e in kinds.get("error") or []}
                   | {str((d.get("detail") or {}).get("error_code")) for d in kinds.get("status") or []
                      if (d.get("detail") or {}).get("error_code")})
    print(f"rec   ONT-21 ({variant}) turn {made['turn_id']}: {done.get('status')} {done.get('reason_code')}, "
          f"{len(facts)} facts, codes {codes}")
    if variant == "restored":
        portfolios = {str(f["values"].get("portfolio", "")) for f in facts}
        check(f"ONT-21 (restored) the slice question is answered again ({done.get('status')}, {len(facts)} facts)",
              done.get("status") == "answered" and len(facts) == 8, str(portfolios))
        check("ONT-21 (restored) nothing of M-EU-002 in the stream", not any(m in raw for m in M002))
        return
    check(f"ONT-21 ({variant}) no fact reaches the person ({len(facts)})", not facts)
    check(f"ONT-21 ({variant}) the turn ended ({done.get('status')})", done.get("status") is not None)
    check(f"ONT-21 ({variant}) nothing of M-EU-002 (its marker, its NAV 720002.22) is in the stream",
          not any(m in raw for m in M002))


if __name__ == "__main__":
    import os as _os

    if len(_sys.argv) < 3 or _sys.argv[1] != "turn":
        print("usage: python - turn build|slot|restored")
        _sys.exit(2)
    ont21_turn(_os.environ["PERSON_TOKEN"], _sys.argv[2])
    _sys.exit(1 if failures else 0)  # noqa: F821 - slice_check.py's counter
