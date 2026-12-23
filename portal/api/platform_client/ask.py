"""The portal's one typed client for ask-service (docs/contracts/api/portal.md, 9).

Every call carries exactly three headers of the platform, and nothing taken from the browser:

    X-IFP-Assertion    a fresh service assertion: iss portal, aud ask-service, the cell, the
                       method and the path of THIS upstream request (without the query)
    Authorization      Bearer <the signed-in person's token, exchanged for this one call>
    X-IFP-Request-Id   the id the portal made for the browser's request

A cross-region question adds X-IFP-Remote-Authorization (portal.md, 7.9). There is no call to
ask-service without a person's token, except GET /readyz (no credential).

An ask-service that cannot be reached or does not answer in time is 503
ask_service_unavailable. An answer, whatever its status, is returned as it came: the caller
passes it on unchanged.
"""

from __future__ import annotations

import threading

import httpx
from django.conf import settings

from ifp_common import request_id as request_id_module
from ifp_common.assertion import HEADER as ASSERTION_HEADER
from ifp_common.assertion import AssertionSigner
from ifp_common.logging import log_event

from core.errors import portal_error

AUDIENCE = "ask-service"
CHECK_TIMEOUT_SECONDS = 2.0
REMOTE_HEADER = "X-IFP-Remote-Authorization"

_sync_transport: httpx.BaseTransport | None = None  # tests put a fake ask-service here
_async_transport: httpx.AsyncBaseTransport | None = None
_client: httpx.Client | None = None
_signer: AssertionSigner | None = None
_lock = threading.Lock()


def set_transports(sync: httpx.BaseTransport | None, async_: httpx.AsyncBaseTransport | None) -> None:
    """Tests only: send every call to these transports."""
    global _sync_transport, _async_transport, _client
    with _lock:
        _sync_transport, _async_transport = sync, async_
        if _client is not None:
            _client.close()
        _client = None


def _http() -> httpx.Client:
    global _client
    with _lock:
        if _client is None:
            _client = httpx.Client(base_url=settings.IFP.ask_url, transport=_sync_transport, trust_env=False,
                                   follow_redirects=False, timeout=settings.IFP.ask_timeout_seconds)
        return _client


def _assertion(method: str, path: str) -> str:
    global _signer
    with _lock:
        if _signer is None:
            _signer = AssertionSigner.from_env(settings.IFP.ifp_keys_dir)
        signer = _signer
    return signer.make(AUDIENCE, method, path)


def reset_signer() -> None:
    """Tests only: read the assertion key again."""
    global _signer
    with _lock:
        _signer = None


def headers(method: str, path: str, bearer: str, remote_bearer: str | None = None) -> dict:
    out = {
        ASSERTION_HEADER: _assertion(method, path),
        "Authorization": "Bearer " + bearer,
        request_id_module.HEADER: request_id_module.current_request_id() or "",
        "Accept": "application/json",
    }
    if remote_bearer is not None:
        out[REMOTE_HEADER] = "Bearer " + remote_bearer
    return out


def call(method: str, path: str, *, bearer: str, body: bytes | None = None, query: dict | list | None = None,
         remote_bearer: str | None = None, timeout: float | None = None) -> httpx.Response:
    """One request to ask-service. `path` starts with /v1/ and has no query string."""
    if not path.startswith("/v1/") or "?" in path or "#" in path:
        raise ValueError("an upstream path starts with /v1/ and has no query string")
    sent = headers(method, path, bearer, remote_bearer)
    if body is not None:
        sent["Content-Type"] = "application/json"
    try:
        return _http().request(method, path, content=body, params=query, headers=sent,
                               timeout=timeout or settings.IFP.ask_timeout_seconds)
    except httpx.HTTPError as exc:
        log_event("ask_service_unreachable", "warning", exception=type(exc).__name__)
        raise portal_error("ask_service_unavailable") from None


class StreamLost(Exception):
    """The upstream event stream broke while it was read."""


class UpstreamStream:
    """An open answer of ask-service to GET .../events. Read it with chunks() or body(); close it
    with aclose() in every case."""

    def __init__(self, client: httpx.AsyncClient, response: httpx.Response):
        self._client = client
        self._response = response
        self.status_code = response.status_code
        self.headers = response.headers

    async def body(self, limit: int = 64 * 1024) -> bytes:
        """The whole answer (an error answer before any event), at most `limit` bytes."""
        try:
            return (await self._response.aread())[:limit]
        except httpx.HTTPError:
            raise StreamLost() from None

    async def chunks(self):
        """The bytes as they arrive, unchanged. Raises StreamLost when the stream breaks."""
        iterator = self._response.aiter_raw()
        while True:
            try:
                chunk = await iterator.__anext__()
            except StopAsyncIteration:
                return
            except httpx.HTTPError:
                raise StreamLost() from None
            yield chunk

    async def aclose(self) -> None:
        try:
            await self._response.aclose()
        finally:
            await self._client.aclose()


async def open_stream(path: str, *, bearer: str, after: int | None) -> UpstreamStream:
    """Opens GET <path> as an event stream; Last-Event-ID and ?after carry the resume point."""
    sent = headers("GET", path, bearer)
    sent["Accept"] = "text/event-stream"
    query = None
    if after is not None:
        sent["Last-Event-ID"] = str(after)
        query = {"after": str(after)}
    limit = settings.IFP.ask_timeout_seconds
    # Not ASK_TIMEOUT_SECONDS for the reading: an event stream may be quiet for a while. The relay
    # treats STREAM_SILENCE_SECONDS of silence as lost (ask/stream.py); the read limit here is a
    # little longer, a last guard also for an answer whose headers never come.
    silence = settings.IFP.stream_silence_seconds + 5
    client = httpx.AsyncClient(base_url=settings.IFP.ask_url, transport=_async_transport, trust_env=False,
                               follow_redirects=False,
                               timeout=httpx.Timeout(connect=limit, read=silence, write=limit, pool=limit))
    try:
        request = client.build_request("GET", path, params=query, headers=sent)
        response = await client.send(request, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        log_event("ask_service_unreachable", "warning", exception=type(exc).__name__)
        raise portal_error("ask_service_unavailable") from None
    except BaseException:
        await client.aclose()
        raise
    return UpstreamStream(client, response)


def readyz() -> tuple[bool, bool]:
    """(ask_service, local_model) from one GET {ASK_URL}/readyz, no credential (portal.md, 7.1)."""
    try:
        response = _http().get("/readyz", headers={"Accept": "application/json"}, timeout=CHECK_TIMEOUT_SECONDS)
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None
    except httpx.HTTPError:
        status, body = None, None
    if status != 200:
        log_event("ready_check_failed", "warning", check="ask_service", status=status)
    checks = body.get("checks") if isinstance(body, dict) else None
    return status == 200, isinstance(checks, dict) and checks.get("local_model") is True
