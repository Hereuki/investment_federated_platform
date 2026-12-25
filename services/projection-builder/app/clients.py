"""The services the builder calls (api/projection-builder.md, 11).

Every call to an in-house service carries a fresh service assertion (ifp_common.http). The
embedding server takes no credential (api/embedding.md, 2). A callee that cannot be reached, or
answers 503, raises Unavailable; a refusal of the callee raises Refused with its code. What the
builder does with either is decided in app/worker.py.
"""

from __future__ import annotations

import asyncio
import uuid

import httpx

from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event


class Unavailable(Exception):
    """The callee cannot be reached, timed out, or answered 5xx (it may come back)."""

    def __init__(self, callee: str, status: int | None = None):
        super().__init__(callee)
        self.callee = callee
        self.status = status


class Refused(Exception):
    """The callee answered and said no: a 4xx with a code."""

    def __init__(self, callee: str, status: int, code: str | None):
        super().__init__(f"{callee} {status} {code}")
        self.callee = callee
        self.status = status
        self.code = code


def _code(response: httpx.Response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None


class Service:
    """One in-house callee."""

    def __init__(self, name: str, base_url: str, *, timeout: float = 10.0, client: ServiceClient | None = None):
        self.name = name
        self.client = client or ServiceClient(name, base_url, timeout=timeout)

    async def call(self, method: str, path: str, *, json=None, params=None, bearer: str | None = None,
                   ok=(200, 201)) -> httpx.Response:
        try:
            response = await self.client.request(method, path, json=json, params=params, bearer=bearer)
        except IfpError:
            raise Unavailable(self.name) from None
        if response.status_code in ok:
            return response
        if response.status_code >= 500 or response.status_code < 400:
            raise Unavailable(self.name, response.status_code)
        raise Refused(self.name, response.status_code, _code(response))

    async def aclose(self) -> None:
        await self.client.aclose()


class Registry(Service):
    def __init__(self, base_url: str, **kw):
        super().__init__("registry-api", base_url, **kw)

    async def claim(self) -> dict | None:
        response = await self.call("POST", "/v1/build-requests/claim", json={}, ok=(200, 204))
        return None if response.status_code == 204 else response.json()

    async def refuse(self, request_id: str, code: str, decision_id: str | None) -> dict:
        return (await self.call("POST", f"/v1/build-requests/{request_id}/refuse",
                                json={"refusal_code": code, "decision_id": decision_id})).json()

    async def build(self, build_id: str) -> dict:
        return (await self.call("GET", f"/v1/builds/{build_id}")).json()

    async def builds(self, *, all_pages: bool = True, **params) -> list[dict]:
        items, cursor = [], None
        while True:
            query = {k: v for k, v in params.items() if v is not None}
            if cursor:
                query["cursor"] = cursor
            page = (await self.call("GET", "/v1/builds", params=query)).json()
            items.extend(page.get("items", []))
            cursor = page.get("next_cursor")
            if not cursor or not all_pages:
                return items

    async def slots(self, pool: str = "ontop") -> list[dict]:
        """The slots of one pool (registry-api.md 5.3: without `pool` both pools are listed)."""
        return (await self.call("GET", "/v1/slots", params={"pool": pool})).json().get("items", [])

    async def reserve_slot(self, build_id: str, pool: str = "ontop") -> dict:
        body = {"pool": "neo4j"} if pool == "neo4j" else {}
        return (await self.call("POST", f"/v1/builds/{build_id}/reserve-slot", json=body)).json()

    async def membership(self, build_id: str, entity_ids: list[str], sha256: str) -> dict:
        """5.16 (from branch 44): the build's entity ids, sorted and unique, once."""
        return (await self.call("PUT", f"/v1/builds/{build_id}/membership",
                                json={"entity_ids": entity_ids, "count": len(entity_ids), "sha256": sha256})).json()

    async def publish(self, build_id: str, manifest: dict, sha256: str, rollback: bool = False) -> dict:
        body = {"manifest": manifest, "manifest_sha256": sha256}
        if rollback:
            body["rollback"] = True
        return (await self.call("POST", f"/v1/builds/{build_id}/publish", json=body)).json()

    async def fail(self, build_id: str, code: str, step: str) -> dict:
        return (await self.call("POST", f"/v1/builds/{build_id}/fail",
                                json={"failure_code": code, "step": step})).json()

    async def release(self, slot_no: int, pool: str = "ontop") -> dict:
        params = {"pool": "neo4j"} if pool == "neo4j" else None
        return (await self.call("POST", f"/v1/slots/{int(slot_no)}/release", json={}, params=params)).json()

    async def retire(self, build_id: str) -> dict:
        return (await self.call("POST", f"/v1/builds/{build_id}/retire", json={})).json()

    async def expire(self, build_id: str) -> dict:
        return (await self.call("POST", f"/v1/builds/{build_id}/expire", json={})).json()

    async def due_for_retire(self) -> list[dict]:
        return (await self.call("GET", "/v1/builds/due-for-retire")).json().get("items", [])

    async def request_build(self, body: dict) -> dict:
        return (await self.call("POST", "/v1/build-requests", json=body)).json()

    async def request(self, request_id: str) -> dict:
        return (await self.call("GET", f"/v1/build-requests/{request_id}")).json()


class Catalog(Service):
    def __init__(self, base_url: str, **kw):
        super().__init__("catalog-api", base_url, **kw)

    async def source_stamps(self, products: list[str]) -> list[dict]:
        response = await self.call("GET", "/v1/source-stamps", params={"products": ",".join(products)})
        return response.json().get("items", [])

    async def lineage(self, cell: str, event_type: str, event_time: str, build_id: str, projection: str,
                      wall_scope: str, walls: list, inputs: list[str]) -> None:
        body = {
            "eventType": event_type,
            "eventTime": event_time,
            "run": {"runId": str(uuid.UUID(hex=build_id[2:])), "facets": {"ifp_walls": {"walls": sorted(walls)}}},
            "job": {"namespace": f"ifp.{cell}", "name": f"build.{projection}.{wall_scope}"},
            "inputs": [{"namespace": f"ifp.{cell}", "name": f"product:{p}"} for p in sorted(inputs)],
            "outputs": [{"namespace": f"ifp.{cell}", "name": f"build:{projection}/{wall_scope}"}],
            "producer": "https://ifp.example/services/projection-builder",
            "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent",
        }
        await self.call("POST", "/v1/lineage", json=body)


class Opa(Service):
    """The policy engine: one decision per build, 2 seconds at most (api/opa-policy.md, 4)."""

    def __init__(self, base_url: str, **kw):
        kw.setdefault("timeout", 2.0)
        super().__init__("opa", base_url, **kw)

    async def build_decision(self, policy_input: dict) -> tuple[bool, list[str], str]:
        """(allow, deny, decision id). A "no" is anything but `allow` exactly true."""
        try:
            response = await self.client.request("POST", "/v1/data/ifp/build", json={"input": policy_input})
        except IfpError:
            raise Unavailable("opa") from None
        decision_id = None
        allow, deny = False, []
        if response.status_code == 200:
            try:
                body = response.json()
                decision_id = body.get("decision_id")
                result = body.get("result") or {}
                allow = result.get("allow") is True
                deny = [d for d in result.get("deny", []) if isinstance(d, str)]
            except Exception:
                allow = False
        # Any other status is a "no" (api/opa-policy.md, 4); only no answer is "unavailable".
        if not decision_id:
            decision_id = str(uuid.uuid4())
            log_event("decision_id_made", ids={"decision_id": decision_id})
        return allow, deny, decision_id


class Sessions(Service):
    def __init__(self, base_url: str, **kw):
        super().__init__("session-service", base_url, **kw)

    async def build_test(self, projection: str, wall_scope: str, time_pair: dict) -> tuple[str, str]:
        body = (await self.call("POST", "/v1/build-test-sessions",
                                json={"projection": projection, "wall_scope": wall_scope,
                                      "time_pair": time_pair})).json()
        return body["session_token"], body["session"]["sid"]

    async def close(self, sid: str) -> None:
        await self.call("POST", f"/v1/sessions/{sid}/close", json={"reason": "work_done"})


class Slots:
    """The Ontop slots of the cell: GET /v1/status (assertion only) and POST /v1/sparql
    (assertion + build-test session)."""

    def __init__(self, url_template: str, *, timeout: float = 30.0):
        self.template = url_template
        self.timeout = timeout
        self._clients: dict[int, ServiceClient] = {}

    def _client(self, slot_no: int) -> ServiceClient:
        if slot_no not in self._clients:
            nn = f"{int(slot_no):02d}"
            self._clients[slot_no] = ServiceClient(f"ontop-slot-{nn}", self.template.replace("{nn}", nn),
                                                   timeout=self.timeout)
        return self._clients[slot_no]

    async def status(self, slot_no: int) -> dict:
        try:
            response = await self._client(slot_no).request("GET", "/v1/status")
        except IfpError:
            raise Unavailable(f"ontop-slot-{int(slot_no):02d}") from None
        if response.status_code != 200:
            raise Unavailable(f"ontop-slot-{int(slot_no):02d}", response.status_code)
        return response.json()

    async def sparql(self, slot_no: int, token: str, build_id: str, query: str) -> httpx.Response:
        try:
            return await self._client(slot_no).request(
                "POST", "/v1/sparql", json={"query": query, "build_id": build_id}, bearer=token)
        except IfpError:
            raise Unavailable(f"ontop-slot-{int(slot_no):02d}") from None

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()


T_BUILD_NODE = "_platform/build_node"


class GraphSlots:
    """The Neo4j slots of the cell (drawing 07; api/neo4j-supervisor.md, slot mode; allowed call
    106): GET /v1/status (assertion only) and POST /v1/run (assertion + build-test session).
    A slot loads when it sees a new generation in its assignment file; there is no load route.
    A cell without a Neo4j pool has no URL template: every call is Unavailable."""

    def __init__(self, url_template: str, *, timeout: float = 30.0):
        self.template = url_template
        self.timeout = timeout
        self._clients: dict[int, ServiceClient] = {}

    @staticmethod
    def name(slot_no: int) -> str:
        return f"neo4j-slot-{int(slot_no):02d}"

    def _client(self, slot_no: int) -> ServiceClient:
        if not self.template:
            raise Unavailable(self.name(slot_no))
        if slot_no not in self._clients:
            nn = f"{int(slot_no):02d}"
            self._clients[slot_no] = ServiceClient(self.name(slot_no), self.template.replace("{nn}", nn),
                                                   timeout=self.timeout)
        return self._clients[slot_no]

    async def _request(self, slot_no: int, method: str, path: str, **kw) -> httpx.Response:
        try:
            return await self._client(slot_no).request(method, path, **kw)
        except IfpError:
            raise Unavailable(self.name(slot_no)) from None

    async def status(self, slot_no: int) -> dict:
        response = await self._request(slot_no, "GET", "/v1/status")
        if response.status_code != 200:
            raise Unavailable(self.name(slot_no), response.status_code)
        return response.json()

    async def run(self, slot_no: int, token: str, template_id: str, parameters: dict, build_id: str,
                  timeout: int) -> httpx.Response:
        return await self._request(slot_no, "POST", "/v1/run", bearer=token, json={
            "template_id": template_id, "build_id": build_id, "parameters": parameters,
            "timeout_seconds": int(timeout)})

    async def send_text(self, slot_no: int, token: str, build_id: str, text: str) -> httpx.Response:
        """A body carrying query text instead of a template id: every slot must refuse it."""
        return await self._request(slot_no, "POST", "/v1/run", bearer=token, json={
            "template_id": T_BUILD_NODE, "build_id": build_id, "parameters": {}, "cypher": text,
            "timeout_seconds": 5})

    async def aclose(self) -> None:
        for client in self._clients.values():
            await client.aclose()


class EmbeddingCallerError(Exception):
    """The embedding server refused the request as a caller error (a 4xx other than 429)."""

    def __init__(self, status: int):
        super().__init__(status)
        self.status = status


class Embedding:
    """POST /embed of the embedding server (api/embedding.md, 4.1). No credential."""

    BUSY_RETRIES = 3

    def __init__(self, base_url: str, *, timeout: float = 60.0, transport=None):
        self.client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout, trust_env=False,
                                        follow_redirects=False, transport=transport)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        body = {"inputs": texts, "normalize": True, "truncate": True}
        for attempt in range(self.BUSY_RETRIES + 1):
            try:
                response = await self.client.post("/embed", json=body)
            except httpx.HTTPError:
                raise Unavailable("embedding") from None
            if response.status_code == 429 and attempt < self.BUSY_RETRIES:
                await asyncio.sleep(1)
                continue
            if response.status_code == 200:
                try:
                    vectors = response.json()
                except ValueError:
                    raise Unavailable("embedding", 200) from None
                if not isinstance(vectors, list) or len(vectors) != len(texts):
                    raise Unavailable("embedding", 200)
                return vectors
            if 400 <= response.status_code < 500 and response.status_code != 429:
                log_event("embedding_caller_error", "error", status=response.status_code, texts=len(texts))
                raise EmbeddingCallerError(response.status_code)
            raise Unavailable("embedding", response.status_code)
        raise Unavailable("embedding", 429)

    async def ready(self) -> bool:
        try:
            return (await self.client.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False

    async def info(self) -> dict | None:
        try:
            response = await self.client.get("/info")
            return response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def aclose(self) -> None:
        await self.client.aclose()
