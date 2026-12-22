"""What the database tests of ingest-batch share: the record servers under each role, the
catalog's database as catalog_owner, the audit stand-in, signed calls to catalog-api, and the
runner of a scenario (ingestion run in this process against the scratch server with fixture
files)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import tempfile

import httpx
import psycopg
from cryptography.hazmat.primitives import serialization
from psycopg.rows import dict_row

from ifp_common.assertion import AssertionSigner

CELL = "eu"
MAIN = os.environ.get("RECORD_DB_HOST", "record-db-eu")
SCRATCH = os.environ.get("SCRATCH_DB_HOST", "record-db-scratch-eu")
PLATFORM = os.environ.get("PLATFORM_DB_HOST", "platform-db-eu")
CATALOG = os.environ.get("CATALOG_URL", "http://catalog-api-eu:8000")
AUDIT = os.environ.get("AUDIT_URL", "http://audit-service-eu:8000")
KEYS = os.environ.get("TEST_KEYS_DIR", "/keys")
GENERATED = "/app/generated"
LANDING = ("/landing/global", "/landing/cell")
SCHEMAS = ("ctl", "rec", "ts", "quarantine", "stw")
CATALOG_TABLES = ("cat.lineage_event", "cat.quality_score", "cat.freshness", "cat.data_product", "cat.glossary_term",
                  "cat.owner")


def password(role: str) -> str:
    return os.environ["IFP_PW_" + role.upper()]


def connect(role: str = "record_owner", host: str = MAIN, *, dbname: str = "record", pw: str | None = None,
            **more) -> psycopg.Connection:
    return psycopg.connect(host=host, port=5432, dbname=dbname, user=role, password=password(role) if pw is None else pw,
                           autocommit=True, row_factory=dict_row, connect_timeout=5, options="-c timezone=UTC", **more)


def sql(query: str, params=(), *, role: str = "record_owner", host: str = MAIN, dbname: str = "record"):
    with connect(role, host, dbname=dbname) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else []


def one(query: str, params=(), **kw):
    rows = sql(query, params, **kw)
    return next(iter(rows[0].values())) if rows else None


def catalog_sql(query: str, params=()):
    return sql(query, params, role="catalog_owner", host=PLATFORM, dbname="catalog")


def rec_tables(host: str = MAIN) -> list[str]:
    return [row["t"] for row in sql("SELECT 'rec.' || tablename AS t FROM pg_tables WHERE schemaname = 'rec'"
                                    " ORDER BY tablename", host=host)]


# ------------------------------------------------------------------ the audit stand-in


def audit_events(event_type: str | None = None, service: str | None = "ingest-batch") -> list[dict]:
    items = httpx.get(AUDIT + "/_test/events", timeout=10).json()["items"]
    return [item for item in items if (event_type is None or item["event_type"] == event_type)
            and (service is None or item["service"] == service)]


def audit_reset() -> None:
    """Forget every event; mode ok."""
    assert httpx.post(AUDIT + "/_test/reset", timeout=10).status_code == 200


def audit_mode(mode: str) -> None:
    assert httpx.post(AUDIT + "/_test/mode", json={"mode": mode}, timeout=10).status_code == 200


# ------------------------------------------------------------------ catalog-api


def _private_key(identity: str, name: str = "assertion.key"):
    with open(os.path.join(KEYS, "private", identity, name), "rb") as handle:
        return serialization.load_pem_private_key(handle.read(), password=None)


def catalog_get(identity: str, path: str, params=None) -> httpx.Response:
    signer = AssertionSigner(identity, CELL, _private_key(identity))
    return httpx.get(CATALOG + path, params=params, timeout=30,
                     headers={"X-IFP-Assertion": signer.make("catalog-api", "GET", path)})


# ------------------------------------------------------------------ scenarios on the scratch server


def reset_scratch() -> None:
    """An empty record database on the scratch server: the schemas of the first start, nothing in them."""
    with connect("record_owner", SCRATCH) as connection:
        for schema in SCHEMAS:
            connection.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            connection.execute(f"CREATE SCHEMA {schema} AUTHORIZATION record_owner")


def reset_catalog() -> None:
    catalog_sql("TRUNCATE " + ", ".join(CATALOG_TABLES))


def copy_generated(change=None) -> str:
    """A copy of the image's generated files; change(root) may edit it."""
    root = tempfile.mkdtemp(prefix="generated-", dir="/tmp")
    shutil.rmtree(root)
    shutil.copytree(GENERATED, root)
    if change is not None:
        change(root)
    return root


def edit_json(path: str, change) -> None:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    change(data)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)


def landing_file(product: str, name: str) -> list[dict]:
    for root in LANDING:
        path = os.path.join(root, product, name)
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as handle:
                return [json.loads(line) for line in handle if line.strip()]
    raise FileNotFoundError(f"{product}/{name}")


def manifest(product: str) -> dict:
    for root in LANDING:
        path = os.path.join(root, product, "_manifest.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
    raise FileNotFoundError(product)


def make_landing(products: list[str], files: dict | None = None, *, root: str | None = None) -> str:
    """A landing root with copies of the demo folders of `products`; files = {(product, name):
    [rows or raw lines]} replaces or adds files (the manifest is written again)."""
    root = root or tempfile.mkdtemp(prefix="landing-", dir="/tmp")
    files = dict(files or {})
    wanted = list(dict.fromkeys(list(products) + [product for product, _ in files]))
    for product in wanted:
        target = os.path.join(root, product)
        os.makedirs(target, exist_ok=True)
        try:
            source = manifest(product)
        except FileNotFoundError:
            source = {"product": product, "contract_version": "1.0.0", "cell": CELL, "seed": 1, "files": [],
                      "complete": True}
        entries = []
        names = [f["name"] for f in source["files"]] if product in products else []
        names += [name for p, name in files if p == product and name not in names]
        for name in names:
            if (product, name) in files:
                rows = files[(product, name)]
                data = "".join((row if isinstance(row, str) else json.dumps(row, separators=(",", ":"))) + "\n"
                               for row in rows).encode()
            else:
                for base in LANDING:
                    path = os.path.join(base, product, name)
                    if os.path.isfile(path):
                        with open(path, "rb") as handle:
                            data = handle.read()
                        break
            with open(os.path.join(target, name), "wb") as handle:
                handle.write(data)
            entries.append({"name": name, "rows": data.count(b"\n"), "sha256": hashlib.sha256(data).hexdigest()})
        meta = dict(source, files=entries, complete=True)
        with open(os.path.join(target, "_manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(meta, handle)
    return root


def options(landing: str, *, generated: str = GENERATED, host: str = SCRATCH, **more):
    from app.run import Options

    values = dict(cell=CELL, region="EU", db_host=host, db_port=5432, db_name="record",
                  owner_password=password("record_owner"), writer_password=password("ingest_writer"),
                  catalog_url=CATALOG, audit_url=AUDIT, landing_dirs=[landing], wait_seconds=20,
                  insert_rows=1000, generated_dir=generated)
    values.update(more)
    return Options(**values)


def ingest(landing: str, **more) -> int:
    """One run of ingestion in this process (the image's code, the scratch server by default)."""
    from app.run import Run

    return asyncio.run(Run(options(landing, **more)).main())


BASE = ["reference.issuers", "reference.security_master", "reference.funds", "reference.regional_funds",
        "internal.clients", "internal.mandates"]
