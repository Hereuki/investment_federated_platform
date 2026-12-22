"""The command line of catalog-api (api/catalog-api.md, section 8).

    docker compose exec catalog-api-<cell> python -m app.cli products

Prints one line per product: id, walls, newest score, target, last load. It reads the tables
as catalog_app, in one read-only transaction, and changes nothing.

Exit codes: 0 printed; 1 the database cannot be read (one plain sentence on stderr, nothing on
stdout); 2 a wrong command line.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import sys

from ifp_common.errors import IfpError

from app import db, rules
from app.config import load_settings
from app.startup import APP_ROLE
from app.store import PgStore


def table(headers: tuple[str, ...], rows: list[tuple]) -> str:
    """Rows as aligned text columns; an empty value is shown as "-"."""
    cells = [headers] + [tuple("-" if value is None else str(value) for value in row) for row in rows]
    widths = [max(len(row[index]) for row in cells) for index in range(len(headers))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in cells)


def products_table(products: dict[str, dict]) -> str:
    rows = []
    for pid, product in sorted(products.items()):
        quality = product["newest_quality"]
        rows.append((
            pid, ",".join(product["walls"]) or "{}",
            None if quality is None else rules.score_text(quality["score"]),
            None if quality is None else rules.score_text(quality["target"]),
            rules.ts(product["last_loaded_at"]),
        ))
    return table(("PRODUCT", "WALLS", "SCORE", "TARGET", "LAST_LOAD"), rows)


async def read_products(store: PgStore) -> dict[str, dict]:
    try:
        return await store.products()
    finally:
        await store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Print the catalog of this cell.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("products", help="one line per product: id, walls, newest score, target, last load")
    parser.parse_args(argv)

    settings = load_settings()
    store = PgStore(db.Database(db.connector(
        host=settings.platform_db_host, port=settings.platform_db_port, dbname=settings.db_name,
        user=APP_ROLE, password=settings.ifp_pw_catalog_app.get_secret_value(),
    ), max_connections=1))
    try:
        # stdout is for the table only: log lines of the read (they go to stdout) are dropped.
        with contextlib.redirect_stdout(io.StringIO()):
            products = asyncio.run(read_products(store))
    except IfpError:
        print("catalog-api: the catalog database cannot be read at the moment.", file=sys.stderr)
        return 1
    print(products_table(products))
    return 0


if __name__ == "__main__":
    sys.exit(main())
