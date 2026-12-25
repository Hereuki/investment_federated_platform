"""wall-tests. Run with: python -m app [mode ...]

Without a mode it is the job `wall-tests-<cell>` of profile test (app/incluster.py): the
unregistered caller on <cell>-control and <cell>-front. It reads its settings first; a missing or
wrong setting stops the start with a plain message.

The other modes are the parts tests/wall/check.sh runs from the host, each in the network view
it needs (README.md, "The whole barrier suite"):

    plan <project> | probe | judge         the network barriers (app/netcheck.py)
    http <check>                           refusals by the callee (app/httpchecks.py)
    dbs <cell>                             DBS-17, DBS-18 (app/stores.py)
    store-sql | judge-store <location> <cell> <database>
    log-patterns | judge-logs <project>    the marker search (app/stores.py)
    hostile-drive | judge-hostile          the hostile agent's run (app/hostile.py)
    alg-drive | judge-alg                  part 7's algorithm loop (app/algorithms.py, branch 48)
    neo4j <check> ...                      the Neo4j slots' parts 4 to 6 (app/neo4j.py, from branch 44)

Exit code 0 when every check holds.
"""

import sys


def main(argv: list[str]) -> int:
    if not argv:
        from app.config import load_settings
        from app.incluster import run

        return run(load_settings())
    mode, rest = argv[0], argv[1:]
    if mode in ("plan", "probe", "judge"):
        from app import netcheck

        return netcheck.main(mode, rest)
    if mode == "http":
        from app import httpchecks

        return httpchecks.main(rest)
    if mode in ("dbs", "store-sql", "judge-store", "log-patterns", "judge-logs"):
        from app import stores

        return stores.main(mode, rest)
    if mode == "neo4j":
        from app import neo4j

        return neo4j.main(rest)
    if mode == "hostile-drive":
        from app import hostile

        return hostile.drive()
    if mode == "judge-hostile":
        from app import hostile

        return hostile.main(rest)
    if mode == "alg-drive":
        from app import algorithms

        return algorithms.drive()
    if mode == "judge-alg":
        from app import algorithms

        return algorithms.main(rest)
    sys.stderr.write(f"unknown mode {mode}\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
