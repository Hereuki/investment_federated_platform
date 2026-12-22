"""The command line of ingest-batch (docs/contracts/api/ingest.md, A12).

    python -m app.cli run                  the whole run (the container's command)
    python -m app.cli run --product <id>   the same for one product (its inputs loaded already)
    python -m app.cli status               one line per product: batches, rows read, accepted,
                                           rejected, last load
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from ifp_common.logging import setup_logging
from ifp_common.migrate import MigrationError

from app.config import load_settings
from app.run import EXIT_UNREACHABLE, Options, Run


def _status(settings) -> int:
    from app.store import Writer

    try:
        writer = Writer.connect(host=settings.record_db_host, port=settings.record_db_port,
                                dbname=settings.record_db_name,
                                password=settings.ifp_pw_ingest_writer.get_secret_value(), wait_seconds=5)
    except MigrationError:
        print("ingest-batch: the record database cannot be read.", file=sys.stderr)
        return EXIT_UNREACHABLE
    try:
        rows = writer.status()
    except Exception:
        print("ingest-batch: the record database cannot be read (were the migrations applied?).", file=sys.stderr)
        return EXIT_UNREACHABLE
    finally:
        writer.close()
    print(f"{'product':34} {'batches':>7} {'failed':>6} {'read':>7} {'accepted':>8} {'rejected':>8}  last load")
    for product, batches, read, accepted, rejected, last, failed in rows:
        when = last.strftime("%Y-%m-%dT%H:%M:%SZ") if last else "-"
        print(f"{product:34} {batches:>7} {failed:>6} {read:>7} {accepted:>8} {rejected:>8}  {when}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="ingest-batch: EP1, batch ingestion")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="apply the migrations, register the products, load the landing files")
    run.add_argument("--product", help="load only this data product")
    commands.add_parser("status", help="one line per product")
    args = parser.parse_args(argv)
    settings = load_settings()
    setup_logging()
    if args.command == "status":
        return _status(settings)
    return asyncio.run(Run(Options.from_settings(settings, product=args.product)).main())


if __name__ == "__main__":
    sys.exit(main())
