"""The steps of checks/l2.sh that need an action on the containers between two tests.

    2  audit_down, audit_back     the audit stand-in stopped while catalog-api-twin-eu restarts
    3  db_prepare, db_down, db_back   the database stopped and started again (DBP-02, contract 21)
    4  restart_prepare, restart_check   catalog-api-eu restarted on its database (CAT-14)
"""

import time

import httpx
import pytest

import cat
import demo
from conftest import load, save

pytestmark = pytest.mark.phase

ROUTES = [
    ("query-api", "GET", "/v1/products", None),
    ("query-api", "GET", "/v1/glossary", None),
    ("oversight-service", "GET", "/v1/owners", None),
    ("ingest-batch", "PUT", "/v1/owners", {"owners": []}),
    ("projection-builder", "GET", "/v1/source-stamps", None),
]


def every_route(base: str) -> list[tuple[int, str | None]]:
    out = []
    for identity, method, path, body in ROUTES:
        kind = "steward" if identity == "oversight-service" else "agent"
        token = cat.session("eu-public", kind=kind) if method == "GET" and identity != "projection-builder" else None
        params = {"products": "reference.issuers"} if path == "/v1/source-stamps" else None
        answer = cat.call(identity, method, path, json=body, token=token, params=params, base=base)
        out.append((answer.status_code, cat.code(answer)))
    return out


def wait_ready(base: str, seconds: float = 60) -> dict:
    deadline = time.monotonic() + seconds
    while True:
        answer = httpx.get(base + "/readyz", timeout=10)
        if answer.status_code == 200 or time.monotonic() > deadline:
            return answer.json()
        time.sleep(0.5)


# ------------------------------------------------------------------ 2: the audit service down


@pytest.mark.audit_down
def test_contract_22_started_without_the_audit_service_healthy_not_ready_and_503():
    twin = cat.http(cat.TWIN)
    assert twin.get("/healthz").status_code == 200
    ready = twin.get("/readyz")
    assert ready.status_code == 503 and ready.json()["checks"] == {"platform_db": True, "release_recorded": False}
    assert set(every_route(cat.TWIN)) == {(503, "catalog_api_unavailable")}
    # the instance that recorded its release.loaded before goes on (section 7)
    assert cat.http(cat.CATALOG).get("/readyz").status_code == 200
    assert cat.read("/v1/glossary", "eu-public").status_code == 200


@pytest.mark.audit_back
def test_contract_22_the_waiting_instance_serves_once_release_loaded_is_written():
    assert wait_ready(cat.TWIN) == {"status": "ready", "checks": {"platform_db": True, "release_recorded": True}}
    assert cat.read("/v1/glossary", "eu-public", base=cat.TWIN).status_code == 200
    assert cat.audit_events("release.loaded"), "the twin wrote release.loaded once the stand-in was back"


# ------------------------------------------------------------------ 3: the database down


@pytest.mark.db_prepare
def test_a_catalog_to_find_again():
    cat.reset()
    cat.register_demo()
    save("db", {"products": cat.sql("SELECT product_id, walls, synthetic FROM cat.data_product ORDER BY 1")})


@pytest.mark.db_down
def test_contract_21_the_database_down_gives_503_on_every_route():
    for base in (cat.CATALOG, cat.TWIN):
        assert set(every_route(base)) == {(503, "catalog_api_unavailable")}, base
        assert httpx.get(base + "/healthz", timeout=10).status_code == 200
        ready = httpx.get(base + "/readyz", timeout=10)
        assert ready.status_code == 503 and ready.json()["checks"]["platform_db"] is False


@pytest.mark.db_back
def test_dbp_02_after_the_database_restart_the_data_is_intact_and_the_service_goes_on_by_itself():
    assert cat.sql("SELECT product_id, walls, synthetic FROM cat.data_product ORDER BY 1") == load("db")["products"]
    for base in (cat.CATALOG, cat.TWIN):
        assert wait_ready(base)["status"] == "ready"
        items = cat.read("/v1/products", "eu-public", params={"limit": "200"}, base=base).json()["items"]
        assert len(items) == 15
    stamps = cat.call("projection-builder", "GET", "/v1/source-stamps",
                      params={"products": ",".join(demo.RISK_SOURCES)})
    assert stamps.status_code == 200 and all(item["synthetic"] for item in stamps.json()["items"])


# ------------------------------------------------------------------ 4: a restart on the same database


@pytest.mark.restart_prepare
def test_the_state_before_the_restart():
    save("restart", {"migrations": cat.sql("SELECT version, checksum FROM cat.schema_migration ORDER BY 1"),
                     "loaded": len(cat.audit_events("release.loaded")),
                     "products": cat.sql("SELECT count(*) AS n FROM cat.data_product")[0]["n"]})


@pytest.mark.restart_check
def test_cat_14_a_restart_applies_no_migration_and_writes_release_loaded_again():
    before = load("restart")
    assert wait_ready(cat.CATALOG)["status"] == "ready"
    assert cat.sql("SELECT version, checksum FROM cat.schema_migration ORDER BY 1") == before["migrations"]
    assert len(cat.audit_events("release.loaded")) == before["loaded"] + 1
    assert cat.sql("SELECT count(*) AS n FROM cat.data_product")[0]["n"] == before["products"]
