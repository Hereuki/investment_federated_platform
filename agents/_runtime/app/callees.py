"""The two services a run calls: the LLM gateway and the query API (api/agent-runtime.md, 7).

Every request carries a fresh service assertion signed with the container's own key (its
identity is the session token's `holder`), the session token, and the request id of the run's
start. A callee whose connection cannot be made is tried again for CONNECT_RETRY_SECONDS
(services start in any order); a request that was sent is never sent twice.

    gateway = Gateway(base_url, signer, token, request_id)
    answer = await gateway.step(run_id)                       # POST /v1/runs/{run_id}/steps {}
    await gateway.hand_back(run_id, items)                    # POST .../tool-results {"results": items}

    query = QueryApi(base_url, contract, surface, signer, token, request_id)
    outcome = await query.call("factor_exposure_changes", {"portfolio": "PRT-EU-M001"})
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import httpx

from ifp_common.assertion import HEADER as ASSERTION_HEADER
from ifp_common.assertion import AssertionSigner
from ifp_common.request_id import HEADER as REQUEST_ID_HEADER

from app.events import CODE
from app.team import OTHER_REGION

CONNECT_RETRY_SECONDS = 5.0
# The local model may take LOCAL_TIMEOUT_SECONDS (300) for one step: the gateway's llama route
# bounds the whole step by it, its one repair attempt included (branch 28). 30 s more for the
# gateway's own work (routing, two audit events). tests/test_local_route.py keeps the order.
STEP_TIMEOUT_SECONDS = 330.0
QUERY_TIMEOUT_SECONDS = 60.0  # the query API's own limit is 20 s, plus its retries
MCP_PROTOCOL = "2026-07-28"  # api/query-api.md, 5.2


class CalleeError(Exception):
    """A callee refused or could not be reached. `code` is its error code (or ours)."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass
class Outcome:
    """What one operation call gave: a signed envelope, or the query API's error code."""

    envelope: dict | None
    error_code: str | None
    error_reason: str | None = None   # plan_invalid only: the check's word (branch 56b)

    @property
    def fact_count(self) -> int | None:
        if self.envelope is None:
            return None
        return len(self.envelope["body"].get("facts") or [])

    @property
    def envelope_id(self) -> str | None:
        return None if self.envelope is None else self.envelope["body"].get("envelope_id")


def error_code_of(response: httpx.Response, fallback: str) -> str:
    """The `error.code` of a platform error body, if it is a plain code word."""
    try:
        code = response.json()["error"]["code"]
    except Exception:  # noqa: BLE001 - a body that is not the standard error body
        return fallback
    return code if isinstance(code, str) and CODE.fullmatch(code) else fallback


def reason_of(error: object) -> str | None:
    """`error.detail.reason` of a plan_invalid refusal, if it is a plain code word (branch 56b)."""
    try:
        reason = error["detail"]["reason"]
    except Exception:  # noqa: BLE001
        return None
    return reason if isinstance(reason, str) and CODE.fullmatch(reason) else None


def is_envelope(value: object) -> bool:
    return (isinstance(value, dict) and set(value) == {"body", "sig"} and isinstance(value["body"], dict)
            and isinstance(value["body"].get("envelope_id"), str) and isinstance(value["sig"], dict))


class _Http:
    def __init__(self, audience: str, base_url: str, signer: AssertionSigner, token: str, request_id: str,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.audience = audience
        self.signer = signer
        self.token = token
        self.request_id = request_id
        self.unavailable = audience.replace("-", "_") + "_unavailable"
        self.client = httpx.AsyncClient(base_url=base_url.rstrip("/"), transport=transport, trust_env=False,
                                        follow_redirects=False)

    async def post(self, path: str, body: dict, timeout: float) -> httpx.Response:
        deadline = time.monotonic() + CONNECT_RETRY_SECONDS
        while True:
            request = self.client.build_request("POST", path, json=body, timeout=timeout)
            wire_path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
            request.headers[ASSERTION_HEADER] = self.signer.make(self.audience, "POST", wire_path)
            request.headers["Authorization"] = "Bearer " + self.token
            request.headers[REQUEST_ID_HEADER] = self.request_id
            try:
                return await self.client.send(request)
            except httpx.ConnectError:
                # Nothing was sent: the callee is not up yet. Try again for a few seconds.
                if time.monotonic() >= deadline:
                    raise CalleeError(503, self.unavailable) from None
                await asyncio.sleep(0.5)
            except (httpx.TransportError, httpx.InvalidURL):
                raise CalleeError(503, self.unavailable) from None

    async def aclose(self) -> None:
        await self.client.aclose()


class Gateway(_Http):
    """The two calls an agent makes at the gateway. Their bodies carry nothing else."""

    def __init__(self, base_url: str, signer: AssertionSigner, token: str, request_id: str,
                 transport: httpx.AsyncBaseTransport | None = None):
        super().__init__("llm-gateway", base_url, signer, token, request_id, transport)

    async def step(self, run_id: str) -> dict:
        response = await self.post(f"/v1/runs/{run_id}/steps", {}, STEP_TIMEOUT_SECONDS)
        if response.status_code != 200:
            raise CalleeError(response.status_code, error_code_of(response, "agent_error"))
        try:
            answer = response.json()
        except ValueError:
            raise CalleeError(502, "agent_error") from None
        if not isinstance(answer, dict) or answer.get("kind") not in ("tool_requests", "final", "refused"):
            raise CalleeError(502, "agent_error")
        requests = answer.get("tool_requests") or []
        if not isinstance(requests, list) or not all(
                isinstance(item, dict) and isinstance(item.get("request_id"), str)
                and isinstance(item.get("operation"), str) and isinstance(item.get("parameters"), dict)
                for item in requests):
            raise CalleeError(502, "agent_error")
        return answer

    async def hand_back(self, run_id: str, items: list[dict]) -> None:
        response = await self.post(f"/v1/runs/{run_id}/tool-results", {"results": items}, QUERY_TIMEOUT_SECONDS)
        if response.status_code != 200:
            raise CalleeError(response.status_code, error_code_of(response, "agent_error"))


class QueryApi(_Http):
    """The operations of the token's contract, over the container's surface."""

    def __init__(self, base_url: str, contract: str, surface: str, signer: AssertionSigner, token: str,
                 request_id: str, transport: httpx.AsyncBaseTransport | None = None, mcp_http=None):
        super().__init__("query-api", base_url, signer, token, request_id, transport)
        self.base_url = base_url.rstrip("/")
        self.contract = contract
        self.surface = surface
        self.mcp_http = mcp_http  # tests: an httpx2 transport for the MCP client

    async def call(self, tool: str, parameters: dict) -> Outcome:
        if self.surface == "mcp":
            return await self._mcp(tool, parameters)
        return await self._rest(tool, parameters)

    async def _rest(self, tool: str, parameters: dict) -> Outcome:
        if tool.endswith(OTHER_REGION):
            path = f"/v1/{self.contract}/{tool[:-len(OTHER_REGION)]}/other-region"  # api/query-api.md, 9.1
        else:
            path = f"/v1/{self.contract}/{tool}"
        try:
            response = await self.post(path, parameters, QUERY_TIMEOUT_SECONDS)
        except CalleeError as error:
            return Outcome(None, error.code)
        if response.status_code != 200:
            code = error_code_of(response, "operation_failed")
            reason = None
            if code == "plan_invalid":
                try:
                    reason = reason_of(response.json()["error"])
                except Exception:  # noqa: BLE001
                    reason = None
            return Outcome(None, code, reason)
        try:
            envelope = response.json()
        except ValueError:
            return Outcome(None, "operation_failed")
        return Outcome(envelope, None) if is_envelope(envelope) else Outcome(None, "operation_failed")

    async def _mcp(self, tool: str, parameters: dict) -> Outcome:
        """`tools/call` with the official MCP Python SDK's client, stateless, revision 2026-07-28:
        one POST, no handshake. Each POST gets its own assertion through an httpx2 Auth."""
        import httpx2
        from mcp import Client

        signer, token, request_id = self.signer, self.token, self.request_id

        class PlatformAuth(httpx2.Auth):
            def auth_flow(self, request):
                path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
                request.headers[ASSERTION_HEADER] = signer.make("query-api", request.method, path)
                request.headers["Authorization"] = "Bearer " + token
                request.headers[REQUEST_ID_HEADER] = request_id
                yield request

        refused: dict = {}

        async def keep_refusal(response) -> None:
            # Steps 1 to 4 refuse at the HTTP level with the platform's error body; the SDK turns
            # any such answer into a bare JSON-RPC error, so the code is read here first.
            if response.status_code >= 400 and "code" not in refused:
                try:
                    await response.aread()
                    code = response.json()["error"]["code"]
                    if isinstance(code, str) and CODE.fullmatch(code):
                        refused["code"] = code
                except Exception:  # noqa: BLE001 - not the platform's error body
                    pass

        from mcp.client.streamable_http import streamable_http_client

        url = f"{self.base_url}/mcp/{self.contract}"
        http = httpx2.AsyncClient(auth=PlatformAuth(), trust_env=False, transport=self.mcp_http,
                                  timeout=httpx2.Timeout(QUERY_TIMEOUT_SECONDS),
                                  event_hooks={"response": [keep_refusal]})
        try:
            async with http, Client(streamable_http_client(url, http_client=http, terminate_on_close=False),
                                    mode=MCP_PROTOCOL, validate_tool_results=False, cache=None,
                                    read_timeout_seconds=QUERY_TIMEOUT_SECONDS) as client:
                result = await client.call_tool(tool, parameters)
        except BaseException as exc:  # noqa: BLE001 - mapped to a code; nothing of it is passed on
            if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                raise
            return Outcome(None, refused.get("code") or _mcp_failure(exc))
        structured = getattr(result, "structured_content", None)
        if structured is None:
            structured = getattr(result, "structuredContent", None)
        is_error = getattr(result, "is_error", None)
        if is_error is None:
            is_error = getattr(result, "isError", False)
        if is_error:
            try:
                code = structured["error"]["code"]
            except Exception:  # noqa: BLE001
                return Outcome(None, "operation_failed")
            if not (isinstance(code, str) and CODE.fullmatch(code)):
                return Outcome(None, "operation_failed")
            return Outcome(None, code, reason_of(structured["error"]) if code == "plan_invalid" else None)
        return Outcome(structured, None) if is_envelope(structured) else Outcome(None, "operation_failed")


def _causes(exc: BaseException):
    seen, todo = set(), [exc]
    while todo:
        item = todo.pop()
        if item is None or id(item) in seen:
            continue
        seen.add(id(item))
        yield item
        todo.extend(getattr(item, "exceptions", ()) or ())
        todo.append(item.__cause__)
        todo.append(item.__context__)


def _mcp_failure(exc: BaseException) -> str:
    """The code for an MCP call that gave no tool result: the platform's error body of an HTTP
    refusal (steps 1 to 4 answer as on REST), or query_api_unavailable."""
    import httpx2

    for item in _causes(exc):
        response = getattr(item, "response", None)
        if response is not None:
            try:
                code = response.json()["error"]["code"]
                if isinstance(code, str) and CODE.fullmatch(code):
                    return code
            except Exception:  # noqa: BLE001
                pass
        if isinstance(item, (httpx2.ConnectError, httpx2.TimeoutException, httpx2.NetworkError)):
            return "query_api_unavailable"
    return "operation_failed"
