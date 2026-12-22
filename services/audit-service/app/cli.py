"""The command line of audit-service (docs/contracts/api/audit-service.md, section 8).

    docker compose exec audit-service-<cell> python -m app.cli verify [--from-seq N] [--to-seq N] [--deep]
    docker compose exec audit-service-<cell> python -m app.cli head [--ask-anchor]

verify  recomputes every hash of the range; checks that seq has no gap; compares aud.anchor
        with the events and with the lines audit-anchor returns; lists opened events without
        a closed event; checks that every payload_refs entry has its row. --deep also
        decrypts every readable payload and compares its keyed hash.
        Output: one JSON object per finding, then the summary line. The summary carries
        "result": "intact" when there is no finding, "broken" otherwise.
        Exit code: 0 no finding; 1 findings; 2 could not run.
head    prints the newest seq, its hash and the newest anchor as one JSON object.
        --ask-anchor adds the last line audit-anchor keeps ("anchor_log") and whether the
        chain holds exactly that hash at that position ("anchor_log_in_chain").
        Exit code: 0; 2 could not run.

It reads the same settings and key files as the service and signs in as audit_writer. It
never writes. Log lines go to stderr, so stdout holds only the result.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from ifp_common.errors import IfpError

from app.anchoring import Keeper
from app.config import load_settings
from app.servicekeys import load_service_keys
from app.store import PostgresStore
from app.trail import Trail

EXIT_OK, EXIT_FINDINGS, EXIT_COULD_NOT_RUN = 0, 1, 2


def _keeper_lines(url: str, from_seq: int) -> list[dict] | None:
    """The lines audit-anchor keeps from from_seq on; None when it cannot be asked."""

    async def ask() -> list[dict]:
        keeper = Keeper(url)
        try:
            return await keeper.lines(from_seq)
        finally:
            await keeper.aclose()

    try:
        return asyncio.run(ask())
    except IfpError:
        return None


def run_verify(trail: Trail, keeper, args, out) -> int:
    """`keeper`: the lines of audit-anchor, None, or a function that fetches them."""
    findings, summary = trail.verify_all(from_seq=args.from_seq, to_seq=args.to_seq, deep=args.deep, keeper=keeper)
    for finding in findings:
        out.write(json.dumps(finding, sort_keys=False) + "\n")
    out.write(json.dumps(summary) + "\n")
    out.flush()
    return EXIT_OK if not findings else EXIT_FINDINGS


def run_head(trail: Trail, keeper: list[dict] | None, asked: bool, out) -> int:
    head = trail.head()
    if asked:
        line = keeper[-1] if keeper else None
        head["anchor_log_reachable"] = keeper is not None
        head["anchor_log"] = line
        head["anchor_log_in_chain"] = None if line is None else trail.hash_at(line.get("seq")) == line.get("hash")
    out.write(json.dumps(head) + "\n")
    out.flush()
    return EXIT_OK


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("a position in the chain is 1 or more")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Check the audit trail of this cell.")
    commands = parser.add_subparsers(dest="command", required=True)
    verify = commands.add_parser("verify", help="check the chain, the anchors, the pairs and the payload rows")
    verify.add_argument("--from-seq", type=_positive, default=None)
    verify.add_argument("--to-seq", type=_positive, default=None)
    verify.add_argument("--deep", action="store_true", help="also decrypt every readable payload")
    head = commands.add_parser("head", help="print the newest seq, its hash and the newest anchor")
    head.add_argument("--ask-anchor", action="store_true", help="also print the last line audit-anchor keeps")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return EXIT_OK if stop.code == 0 else EXIT_COULD_NOT_RUN

    out = sys.stdout
    sys.stdout = sys.stderr  # log lines of the library go to stderr
    store = None
    try:
        settings = load_settings()
        keys = load_service_keys(settings.ifp_keys_dir)
        store = PostgresStore(host=settings.audit_db_host, port=settings.audit_db_port,
                              dbname=settings.audit_db_name,
                              password=settings.ifp_pw_audit_writer.get_secret_value())
        trail = Trail(store, keys, settings)
        if args.command == "verify":
            return run_verify(trail, lambda: _keeper_lines(settings.anchor_url, args.from_seq or 1), args, out)
        keeper = None
        if args.ask_anchor:
            # Only the last line is wanted: ask from the newest anchor on, and from the start
            # only if audit-anchor keeps nothing that new.
            last = trail.head()["anchor"]
            keeper = _keeper_lines(settings.anchor_url, last["seq"] if last else 1)
            if keeper == [] and last:
                keeper = _keeper_lines(settings.anchor_url, 1)
        return run_head(trail, keeper, args.ask_anchor, out)
    except SystemExit as stop:  # a missing setting or key file: the plain message, then code 2
        sys.stderr.write(f"{stop.code}\n")
        return EXIT_COULD_NOT_RUN
    except IfpError as error:
        sys.stderr.write(f"The check could not run: {error.code}.\n")
        return EXIT_COULD_NOT_RUN
    finally:
        sys.stdout = out
        if store is not None:
            store.close()


if __name__ == "__main__":
    sys.exit(main())
