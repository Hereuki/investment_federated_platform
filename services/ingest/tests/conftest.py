"""Shared fixtures of the unit tests (L1): the environment Compose gives, the generated files
of the image, an in-memory record store for the row pipeline.

The values are those of docs/contracts/topology.yaml (ingest-batch-<cell>, cell eu).
"""

import datetime
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "ingest-batch",
    "RECORD_DB_HOST": "record-db-eu",
    "RECORD_DB_NAME": "record",
    "IFP_PW_RECORD_OWNER": "demo-eu-record-owner",
    "IFP_PW_INGEST_WRITER": "demo-eu-ingest-writer",
    "CATALOG_URL": "http://catalog-api-eu:8000",
    "AUDIT_URL": "http://audit-service-eu:8000",
    "LANDING_DIRS": "/landing/global:/landing/cell",
}
GENERATED = os.environ.get("INGEST_GENERATED", "/app/generated")
NOW = datetime.datetime(2026, 12, 21, 8, 0, 0, tzinfo=datetime.timezone.utc)

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_", "CATALOG_FIXTURES")


@pytest.fixture
def env(monkeypatch):
    """Exactly the environment above, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return dict(ENV)


_TYPES = {"text": "text", "text[]": "ARRAY", "date": "date", "timestamptz": "timestamp with time zone",
          "bigint": "bigint", "boolean": "boolean", "integer": "integer", "numeric": "numeric",
          "numeric(20,8)": "numeric"}


def columns_of_migrations(folder: str = os.path.join(GENERATED, "db", "record")) -> dict:
    """table -> {column: information_schema type}, read from the CREATE TABLE statements, as
    information_schema.columns gives them to ingest_writer."""
    out: dict[str, dict] = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".sql"):
            continue
        text = open(os.path.join(folder, name), encoding="utf-8").read()
        for match in re.finditer(r"^CREATE TABLE ((?:rec|ts)\.[a-z0-9_]+) \($(.*?)^\)", text, re.M | re.S):
            table = out.setdefault(match.group(1), {})
            for line in match.group(2).splitlines():
                parts = line.split()
                if len(parts) < 2 or parts[0] in ("UNIQUE", "PRIMARY", "CHECK"):
                    continue
                table[parts[0]] = _TYPES[parts[1].rstrip(",")]
    return out


class MemoryStore:
    """The Lookup of app.rows over rows kept in memory (what record-db would hold)."""

    def __init__(self):
        self.rows: dict[str, list] = {}

    def add(self, write) -> None:
        self.rows.setdefault(write.table, []).append(dict(write.values))

    def known_ids(self, table, ids):
        return {row["id"] for row in self.rows.get(table, []) if row["id"] in ids and not row.get("retracted")}

    def existing(self, table, key_columns, content_columns, keys):
        wanted = set(keys)
        out = {}
        for row in self.rows.get(table, []):
            key = tuple(row[c] for c in key_columns)
            if key in wanted:
                out[key] = {c: row.get(c) for c in content_columns}
        return out


@pytest.fixture(scope="session")
def files():
    from app import generated

    return generated.load(GENERATED, cell="eu")


@pytest.fixture(scope="session")
def columns():
    return columns_of_migrations()
