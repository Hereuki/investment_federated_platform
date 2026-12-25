"""The command line of registry-api (api/registry-api.md, section 8).

    docker compose exec registry-api-<cell> python -m app.cli builds [--status S]
    docker compose exec registry-api-<cell> python -m app.cli slots
    docker compose exec registry-api-<cell> python -m app.cli queue

It reads the tables as registry_app, inside one read-only transaction, and prints them.
It changes nothing: there is no command that changes a restriction, a build or a slot.

Exit codes: 0 printed; 1 the database cannot be read (one plain sentence on stderr, nothing
on stdout: the log line the service would write is not printed here); 2 a wrong command line.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import sys

from ifp_common.errors import IfpError

from app import db, repo, views
from app.config import load_settings
from app.models import BUILD_STATUSES
from app.startup import APP_ROLE


def table(headers: tuple[str, ...], rows: list[tuple]) -> str:
    """Rows as aligned text columns; an empty value is shown as "-"."""
    cells = [headers] + [tuple("-" if value is None else str(value) for value in row) for row in rows]
    widths = [max(len(row[index]) for row in cells) for index in range(len(headers))]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in cells]
    return "\n".join(lines)


def builds_table(rows: list[dict], status: str | None) -> str:
    chosen = [row for row in rows if status is None or row["status"] == status]
    return table(
        ("BUILD", "PROJECTION", "SCOPE", "KIND", "STATUS", "SLOT", "GRAPH_SLOT", "PUBLISHED", "LIVE"),
        [(row["build_id"], row["projection"], row["wall_scope"], row["kind"], row["status"], row["slot_no"],
          row.get("graph_slot_no"), views.ts(row["published_at"]), views.ts(row["live_at"])) for row in chosen],
    )


def slots_table(rows: list[dict]) -> str:
    return table(
        ("POOL", "SLOT", "IDENTITY", "STATE", "BUILD", "GENERATION", "UPDATED"),
        [(row.get("pool", "ontop"), row["slot_no"], views.slot_identity(row["slot_no"], row.get("pool", "ontop")),
          row["state"], row["build_id"], row["generation"], views.ts(row["updated_at"])) for row in rows],
    )


def queue_table(rows: list[dict]) -> str:
    return table(
        ("REQUEST", "PROJECTION", "SCOPE", "KIND", "STATUS", "REASON", "REQUESTED", "BUILD"),
        [(row["request_id"], row["projection"], row["wall_scope"], row["kind"], row["status"], row["reason"],
          views.ts(row["requested_at"]), row["build_id"]) for row in rows],
    )


async def read_tables(database: db.Database) -> dict:
    try:
        async with database.transaction(read_only=True) as conn:
            return await repo.tables(conn)
    finally:
        await database.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Print the state of the registry.")
    commands = parser.add_subparsers(dest="command", required=True)
    builds = commands.add_parser("builds", help="the build table: ids, projection, scope, status, slot")
    builds.add_argument("--status", choices=BUILD_STATUSES, help="only builds with this status")
    commands.add_parser("slots", help="the slot table, both pools (drawing 07)")
    commands.add_parser("queue", help="the unfinished build requests")
    args = parser.parse_args(argv)

    settings = load_settings()
    database = db.Database(db.connector(
        host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
        user=APP_ROLE, password=settings.ifp_pw_registry_app.get_secret_value(),
    ), max_connections=1)
    try:
        # stdout is for the table only: log lines of the read (they go to stdout) are dropped.
        with contextlib.redirect_stdout(io.StringIO()):
            tables = asyncio.run(read_tables(database))
    except IfpError:
        print("registry-api: the registry database cannot be read at the moment.", file=sys.stderr)
        return 1
    if args.command == "builds":
        print(builds_table(tables["builds"], args.status))
    elif args.command == "slots":
        print(slots_table(tables["slots"]))
    else:
        print(queue_table(tables["queue"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
