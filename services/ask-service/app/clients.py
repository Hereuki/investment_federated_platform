"""The services ask-service calls (api/ask-service.md, section 8), one small wrapper each.

Every call carries a fresh service assertion (ifp_common.http.ServiceClient). Services start in
any order: a callee that cannot be reached, or answers 503, is asked again until `wait`
seconds have passed (a short wait inside a request of the portal, a longer one in the
background work of a turn). An answer of 4xx is final and is never asked again.

Nothing here decides anything about access; each wrapper returns what the callee answered.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections.abc import AsyncIterator

import httpx

from ifp_common import request_id as request_id_module
from ifp_common.assertion import HEADER as ASSERTION_HEADER
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event

REQUEST_WAIT_SECONDS = 5.0  # inside a call of the portal
BACKGROUND_WAIT_SECONDS = 30.0  # in the background work of a turn
FIRST_PAUSE_SECONDS = 0.25
MAX_PAUSE_SECONDS = 2.0
EMBED_TIMEOUT_SECONDS = 10.0  # api/embedding.md, section 5
EMBED_DIMENSIONS = 384
READYZ_EVERY_SECONDS = 15.0
BROKER_EVERY_SECONDS = 60.0
AGENT_STREAM_TIMEOUT = httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0)


class Callee(ServiceClient):
    """A ServiceClient that asks again while the callee is starting, and can open an event
    stream (the agent containers)."""

    default_wait = REQUEST_WAIT_SECONDS

    async def call(self, method: str, path: str, *, wait: float | None = None, final_codes: tuple = (),
                   **kw) -> httpx.Response:
        """`final_codes`: codes of a 503 that are an answer, not a callee that is starting (the
        registry's no_free_slot, passed on by query-api's request_build); never asked again."""
        deadline = time.monotonic() + (self.default_wait if wait is None else wait)
        pause = FIRST_PAUSE_SECONDS
        while True:
            try:
                response = await self.request(method, path, **kw)
            except IfpError:
                if time.monotonic() + pause >= deadline:
                    raise
            else:
                if response.status_code != 503 or time.monotonic() + pause >= deadline:
                    return response
                if final_codes and error_code_of(response) in final_codes:
                    return response
            await asyncio.sleep(pause)
            pause = min(pause * 2, MAX_PAUSE_SECONDS)

    @contextlib.asynccontextmanager
    async def stream(self, method: str, path: str, *, json: dict, bearer: str) -> AsyncIterator[httpx.Response]:
        """One request whose answer is read as it arrives. Raises IfpError(503) when the
        callee cannot be reached."""
        request = self._client.build_request(method.upper(), path, json=json, timeout=AGENT_STREAM_TIMEOUT)
        wire_path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
        request.headers[ASSERTION_HEADER] = self._assertion(method, wire_path)
        request.headers[request_id_module.HEADER] = request_id_module.accept_or_new(
            request_id_module.current_request_id())
        request.headers["Authorization"] = "Bearer " + bearer
        try:
            response = await self._client.send(request, stream=True)
        except (httpx.TransportError, httpx.InvalidURL):
            raise self.unavailable() from None
        try:
            yield response
        finally:
            await response.aclose()


def error_code_of(response: httpx.Response) -> str | None:
    """The `error.code` of an error answer, or None."""
    try:
        code = response.json()["error"]["code"]
    except Exception:
        return None
    return code if isinstance(code, str) and code.replace("_", "").isalnum() and code.islower() else None


def json_of(response: httpx.Response) -> dict | None:
    try:
        body = response.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


class Neighbours:
    """Every callee of one cell. Made once at start and kept."""

    def __init__(self, settings, *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self._transport = transport
        self.request_wait = REQUEST_WAIT_SECONDS
        self.background_wait = BACKGROUND_WAIT_SECONDS
        self.agent_start_wait = 10.0
        self.answer_grace = 3.0

        def make(audience: str, url: str, timeout: float = 10.0, cell: str | None = None) -> Callee:
            return Callee(audience, url, timeout=timeout, transport=transport, cell=cell)

        self.session = make("session-service", settings.session_url)
        self.registry = make("registry-api", settings.registry_url)
        self.gateway = make("llm-gateway", settings.llm_gateway_url, timeout=30.0)
        self.query = make("query-api", settings.query_url, timeout=30.0)
        self.audit = make("audit-service", settings.audit_url, timeout=30.0)
        self.oversight = make("oversight-service", settings.oversight_url, timeout=float(settings.relay_timeout_seconds))
        self._agents: dict[str, Callee] = {}
        self._plain = httpx.AsyncClient(timeout=3.0, follow_redirects=False, trust_env=False, transport=transport)
        self._embed = httpx.AsyncClient(timeout=EMBED_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False,
                                        transport=transport)
        self._local_model: tuple[float, bool] = (-math.inf, False)
        self._broker: tuple[float, bool] = (-math.inf, False)

    def set_waits(self, *, request: float, background: float, agent_start: float, answer_grace: float) -> None:
        """How long a starting callee is waited for (the tests make these short)."""
        self.request_wait, self.background_wait = request, background
        self.agent_start_wait, self.answer_grace = agent_start, answer_grace
        for client in (self.session, self.registry, self.gateway, self.query, self.audit, self.oversight,
                       *self._agents.values()):
            client.default_wait = request

    def agent(self, agent: str, scope_slug: str) -> Callee:
        """The container agent-<agent>-<scope>-<cell>; its identity (the assertion's audience)
        is agent-<agent>-<scope>, whatever its address."""
        identity = f"agent-{agent}-{scope_slug}"
        client = self._agents.get(identity)
        if client is None:
            url = self.settings.agent_url_template.replace("{agent}", agent).replace("{scope}", scope_slug)
            client = Callee(identity, url, timeout=60.0, transport=self._transport)
            client.default_wait = self.request_wait
            self._agents[identity] = client
        return client

    async def healthz(self, url: str) -> bool:
        try:
            return (await self._plain.get(url + "/healthz")).status_code == 200
        except httpx.HTTPError:
            return False

    async def local_model(self) -> bool:
        """`local_route` of the gateway's last /readyz, asked at most every 15 seconds; false
        when the gateway gave no answer (api/ask-service.md, 5.8)."""
        asked_at, value = self._local_model
        if time.monotonic() - asked_at < READYZ_EVERY_SECONDS:
            return value
        try:
            response = await self._plain.get(self.settings.llm_gateway_url + "/readyz")
            value = ((response.json() or {}).get("checks") or {}).get("local_route") is True
        except Exception:
            value = False
        self._local_model = (time.monotonic(), value)
        return value

    async def broker_answers(self) -> bool:
        """The cross-region broker's /healthz, asked at most once a minute (section 3)."""
        asked_at, value = self._broker
        if time.monotonic() - asked_at < BROKER_EVERY_SECONDS:
            return value
        value = await self.healthz(self.settings.xregion_url)
        self._broker = (time.monotonic(), value)
        return value

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        """Vectors of 1 to 32 texts from the embedding server (api/embedding.md, 4.1), or None
        on any failure: routing then falls back (a caller error is never asked again)."""
        if not texts or len(texts) > 32 or any(not text for text in texts):
            return None
        try:
            response = await self._embed.post(self.settings.embedding_url + "/embed",
                                              json={"inputs": texts, "normalize": True, "truncate": True})
            if response.status_code != 200:
                log_event("embedding_refused", "warning", status=response.status_code)
                return None
            vectors = response.json()
        except (httpx.HTTPError, ValueError):
            log_event("embedding_unavailable", "warning")
            return None
        if (not isinstance(vectors, list) or len(vectors) != len(texts)
                or any(not isinstance(v, list) or len(v) != EMBED_DIMENSIONS for v in vectors)):
            log_event("embedding_answer_unusable", "warning")
            return None
        try:
            return [[float(x) for x in vector] for vector in vectors]
        except (TypeError, ValueError):
            return None

    async def aclose(self) -> None:
        for client in (self.session, self.registry, self.gateway, self.query, self.audit, self.oversight,
                       *self._agents.values()):
            with contextlib.suppress(Exception):
                await client.aclose()
        for plain in (self._plain, self._embed):
            with contextlib.suppress(Exception):
                await plain.aclose()
