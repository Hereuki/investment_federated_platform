"""catalog-api and audit-service not ready yet (api/ingest.md A12: exit 3 only when a dependency
is not reachable within INGEST_WAIT_SECONDS). A 503, a refused connection or a timeout is tried
again until then; a 4xx is final."""

import asyncio

import httpx
import pytest

from app import run as run_module
from app.audit import Audit
from app.catalog import Catalog
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from test_run import FakeAudit, landing, make  # noqa: F401 - landing is a fixture


class Signer:
    def make(self, audience, method, path, cell=None):
        return "test-assertion"


def client(audience, handler):
    return ServiceClient(audience, "http://stub:8000", signer=Signer(), transport=httpx.MockTransport(handler))


class Stub:
    """Answers 503 (or drops the connection) the first `bad` times, then like catalog-api."""

    def __init__(self, bad, *, refuse_connection=False, status=503):
        self.bad = bad
        self.refuse_connection = refuse_connection
        self.status = status
        self.calls = []

    def __call__(self, request):
        self.calls.append((request.method, request.url.path))
        if len(self.calls) <= self.bad:
            if self.refuse_connection:
                raise httpx.ConnectError("refused", request=request)
            return httpx.Response(self.status, json={"error": {"code": "catalog_api_unavailable", "message": "x",
                                                                "audit_ref": None}})
        status = 201 if request.method == "POST" or "/v1/products/" in request.url.path and request.method == "PUT" else 200
        return httpx.Response(status, json={})


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def nothing(self):
        return None
    monkeypatch.setattr(run_module.Run, "_wait_for_services", nothing)


@pytest.mark.parametrize("refuse_connection", [False, True])
def test_catalog_503_twice_then_ready_gives_exit_0(landing, refuse_connection):
    stub = Stub(2, refuse_connection=refuse_connection)
    catalog = Catalog("http://stub:8000", wait_seconds=30, client=client("catalog-api", stub))
    run = make(landing, catalog=catalog)
    assert asyncio.run(run.main()) == 0
    assert stub.calls[:3] == [("PUT", "/v1/owners")] * 3
    assert "load_file" in run.fake_writer.calls


def test_catalog_503_past_the_deadline_gives_exit_3(landing):
    stub = Stub(10 ** 6)
    catalog = Catalog("http://stub:8000", wait_seconds=1.5, client=client("catalog-api", stub))
    run = make(landing, catalog=catalog)
    assert asyncio.run(run.main()) == 3
    assert 2 <= len(stub.calls) <= 5 and set(stub.calls) == {("PUT", "/v1/owners")}
    assert "open_batch" not in run.fake_writer.calls


def test_every_catalog_call_is_retried_not_only_the_first(landing):
    """503 on the lineage START of the batch (the 24th call): retried, the run ends with 0."""
    class Later(Stub):
        def __call__(self, request):
            self.calls.append((request.method, request.url.path))
            if request.url.path == "/v1/lineage" and sum(1 for c in self.calls if c[1] == "/v1/lineage") <= 2:
                return httpx.Response(503, json={})
            return httpx.Response(201 if request.method == "POST" else 200, json={})
    stub = Later(0)
    run = make(landing, catalog=Catalog("http://stub:8000", wait_seconds=30, client=client("catalog-api", stub)))
    assert asyncio.run(run.main()) == 0
    assert [c for c in stub.calls if c[1] == "/v1/lineage"] == [("POST", "/v1/lineage")] * 4  # START x3, COMPLETE


def test_a_catalog_4xx_is_final(landing):
    stub = Stub(10 ** 6, status=422)
    run = make(landing, catalog=Catalog("http://stub:8000", wait_seconds=30, client=client("catalog-api", stub)))
    assert asyncio.run(run.main()) == 1  # the owners are refused: nothing loaded
    assert len(stub.calls) == 1


def test_audit_503_twice_then_stored_with_the_same_idempotency_key():
    bodies = []

    def handler(request):
        import json
        bodies.append(json.loads(request.content))
        if len(bodies) <= 2:
            return httpx.Response(503, json={})
        return httpx.Response(201, json={"event_id": "evt_" + "1" * 32, "seq": 1, "event_time": "2026-12-22T00:00:00Z",
                                         "payload_refs": []})

    audit = Audit("http://stub:8000", wait_seconds=30, client=client("audit-service", handler))
    assert asyncio.run(audit.release_loaded({"release": "sha256:" + "0" * 64, "ontology_version": "1.0.0",
                                             "compiler_version": "1.0.0", "parts": {}, "contract_versions": {}})) \
        == "evt_" + "1" * 32
    assert len(bodies) == 3 and len({b["idempotency_key"] for b in bodies}) == 1


@pytest.mark.parametrize("status, calls", [(422, 1), (503, None)])
def test_audit_4xx_is_final_and_5xx_past_the_deadline_refuses(status, calls):
    seen = []

    def handler(request):
        seen.append(1)
        return httpx.Response(status, json={})

    audit = Audit("http://stub:8000", wait_seconds=1.5, client=client("audit-service", handler))
    with pytest.raises(IfpError) as refused:
        asyncio.run(audit.opened("ingest.batch.opened", fields={"batch_id": "bat_" + "0" * 32}))
    assert refused.value.code == "audit_unavailable"
    assert len(seen) == 1 if calls == 1 else len(seen) >= 2


def test_audit_down_past_the_deadline_gives_exit_3(landing):
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    run = make(landing, audit=Audit("http://stub:8000", wait_seconds=1.5, client=client("audit-service", handler)))
    assert asyncio.run(run.main()) == 3
    assert run.owner_calls == [] and run.fake_writer.calls == []
