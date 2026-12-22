"""Single steps for checks/l2.sh: the cases that stop, kill or restart a container cannot run
inside one pytest run, so the script on the host does the stopping and calls these steps in
the test runner container in between.

    python /app/tests/l2_steps.py write        writes one event; prints seq=<n> and event_id=
    python /app/tests/l2_steps.py count        prints events=<n> and head=<hash>
    python /app/tests/l2_steps.py ready        prints status=<HTTP status> and anchor=<true|false> of /readyz
    python /app/tests/l2_steps.py not-ready    waits until /readyz says anchor false; prints the same
    python /app/tests/l2_steps.py anchored     waits until the newest event has its anchor; prints seq=
    python /app/tests/l2_steps.py orphan       makes the state "audit-anchor holds a line, the
                                               database has no row for it" and keeps it until both
                                               instances of audit-service are gone (see orphan())

Exit code 0 when the step did what it says, 1 otherwise (one sentence on stderr).
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from harness import L2Harness  # noqa: E402

LOCK = 7801
WINDOW = {"window_id": "w-l2", "ticks_read": 3}
URLS = (os.environ.get("AUDIT_TEST_URL", "http://audit-service:8000"),
        os.environ.get("AUDIT_TEST_URL_B", "http://audit-service-b:8000"))


class Failed(Exception):
    pass


def say(**values) -> None:
    for name, value in values.items():
        sys.stdout.write(f"{name}={value}\n")
    sys.stdout.flush()


def write(h: L2Harness) -> dict:
    stored = h.stored("tick-ingest", "tick.window", fields=WINDOW)
    say(seq=stored["seq"], event_id=stored["event_id"])
    return stored


def count(h: L2Harness) -> None:
    events, head = h.sql("SELECT count(*), (SELECT encode(hash, 'hex') FROM aud.event ORDER BY seq DESC LIMIT 1) "
                         "FROM aud.event")[0]
    say(events=events, head=head)


def _ready(h: L2Harness) -> tuple[int, bool]:
    response = h.request("GET", "/readyz")
    return response.status_code, response.json()["checks"]["anchor"]


def ready(h: L2Harness) -> None:
    status, anchor = _ready(h)
    say(status=status, anchor=str(anchor).lower())


def not_ready(h: L2Harness) -> None:
    started = time.monotonic()
    while time.monotonic() - started < 40:
        status, anchor = _ready(h)
        if status == 503 and anchor is False:
            say(status=status, anchor="false", waited=int(time.monotonic() - started))
            return
        time.sleep(0.5)
    raise Failed("/readyz did not report anchor false within 40 seconds.")


def anchored(h: L2Harness) -> None:
    started = time.monotonic()
    h.anchor(timeout=90.0)
    seq = h.sql("SELECT max(seq) FROM aud.anchor")[0][0]
    say(seq=seq, waited=int(time.monotonic() - started))


def _last_line_seq(path: str) -> int:
    try:
        with open(path, "rb") as handle:
            lines = handle.read().decode("ascii").splitlines()
    except OSError:
        return 0
    return int(lines[-1].split(" ")[0]) if lines else 0


def _alive(url: str) -> bool:
    import httpx

    try:
        return httpx.get(url + "/healthz", timeout=2.0, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def orphan(h: L2Harness) -> None:
    """A crash between "audit-anchor acknowledged the line" and "the row is committed".

    One event is written. Then the superuser takes the chain lock, so the transaction that
    would write the row in aud.anchor and the event anchor.written has to wait, while the
    call to audit-anchor before it goes through. As soon as the anchor file holds the line,
    this step prints orphan_seq=<n>; the script on the host then kills both instances. The
    lock is held until both are gone, so neither can commit the row.
    """
    su = h.superuser()
    path = os.environ["AUDIT_TEST_ANCHOR_FILE"]
    for _ in range(10):
        stored = write(h)
        su.execute("SELECT pg_advisory_lock(%s)", (LOCK,))
        rows = su.execute("SELECT coalesce(max(seq), 0) FROM aud.anchor").fetchone()[0]
        if rows < stored["seq"]:
            break
        # The anchor round was faster than this step: the row is there already. Once more.
        su.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))
        h.anchor()
    else:
        raise Failed("Ten times the anchor row was committed before the chain lock was taken.")
    try:
        started = time.monotonic()
        while _last_line_seq(path) < stored["seq"]:
            if time.monotonic() - started > 40:
                raise Failed("audit-anchor did not receive the line within 40 seconds.")
            time.sleep(0.1)
        rows = su.execute("SELECT coalesce(max(seq), 0) FROM aud.anchor").fetchone()[0]
        if rows >= stored["seq"]:
            raise Failed("The row in aud.anchor was committed although the chain lock was held.")
        say(orphan_seq=_last_line_seq(path), anchor_rows_up_to=rows)
        started = time.monotonic()
        while any(_alive(url) for url in URLS):
            if time.monotonic() - started > 90:
                raise Failed("The instances of audit-service were not stopped within 90 seconds.")
            time.sleep(0.2)
        say(instances="gone")
    finally:
        su.execute("SELECT pg_advisory_unlock(%s)", (LOCK,))


STEPS = {"write": write, "count": count, "ready": ready, "not-ready": not_ready, "anchored": anchored,
         "orphan": orphan}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in STEPS:
        sys.stderr.write("One step is named: " + ", ".join(STEPS) + ".\n")
        return 1
    h = L2Harness()
    try:
        STEPS[argv[1]](h)
    except (Failed, AssertionError) as failed:
        sys.stderr.write(f"{failed}\n")
        return 1
    finally:
        h.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
