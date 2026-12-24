"""7.3 the `anthropic` backend: the hosted route (docs/contracts/api/llm-gateway.md, 7.3).

The vendor's Messages API, called with the vendor's official Python SDK (`anthropic`), never
with hand-made HTTP. Made only when ANTHROPIC_API_KEY is set (app.backends.make_backends).

    body = backend.prepare(request)     # the exact request: the audit payload `prompt`
    output = await backend.call(run, body)

| Topic      | What is done |
|------------|--------------|
| Address    | base_url = HOSTED_BASE_URL; the SDK's HTTP client goes through HOSTED_PROXY_URL (llm-egress) for every request; no proxy from the environment |
| Request    | model, max_tokens, system, messages; in `model` mode tools (name, description, input_schema, strict) with tool_choice auto; output_config.effort; with HOSTED_REFUSAL_FALLBACK=default "fallbacks": "default" and the beta server-side-fallback-2026-07-01 |
| Never sent | temperature, top_p, top_k, thinking, a forced tool_choice, a last assistant message |
| Streaming  | on; the SDK assembles the complete message and only that is used |
| Retries    | the SDK's own two; none added here |
| Time limit | HOSTED_TIMEOUT_SECONDS for the whole call, retries included (and per attempt in the SDK) |

How the outcome is read: end_turn -> final; tool_use -> tool_requests; refusal -> refused
(category from stop_details); max_tokens -> cut_off (one repair attempt in app.api).
Failures -> IfpError: 429 and 5xx after the retries, a time-out, a cut stream ->
503 hosted_model_overloaded; other 4xx -> 502 hosted_model_error (the vendor's status and
error type go to model.call.closed only); the proxy unreachable or refusing ->
503 llm_egress_unavailable; a body that is not the vendor's -> 502 hosted_model_error.

The key is held by the SDK client only. It is never logged, never in a response, never in an
audit field, and never in `prompt` (the SDK adds it as a header).
"""

from __future__ import annotations

import asyncio
import re
import time

import anthropic
import httpx2

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app.backends import Backend, ModelOutput
from app.transcript import Run

FALLBACK_BETA = "server-side-fallback-2026-07-01"
SDK_RETRIES = 2
_CODE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

OVERLOADED_MESSAGE = "The hosted model is overloaded or did not answer in time. Ask again later."
ERROR_MESSAGE = "The hosted model could not answer this request."
EGRESS_MESSAGE = "The way out of the cell to the hosted model is not available."


class HostedError(IfpError):
    """A hosted failure, with what the vendor said for the audit fields of model.call.closed
    (vendor_status, vendor_error_type). The caller gets only the code."""

    def __init__(self, status: int, code: str, message: str, *, vendor_status: int | None = None,
                 vendor_error_type: str | None = None):
        super().__init__(status, code, message)
        self.vendor_status = vendor_status
        self.vendor_error_type = vendor_error_type


def overloaded(vendor_status: int | None = None, vendor_error_type: str | None = None) -> HostedError:
    return HostedError(503, "hosted_model_overloaded", OVERLOADED_MESSAGE, vendor_status=vendor_status,
                       vendor_error_type=vendor_error_type)


def model_error(vendor_status: int | None, vendor_error_type: str | None) -> HostedError:
    return HostedError(502, "hosted_model_error", ERROR_MESSAGE, vendor_status=vendor_status,
                       vendor_error_type=vendor_error_type)


def egress_unavailable(vendor_status: int | None = None, reason: str | None = None) -> HostedError:
    return HostedError(503, "llm_egress_unavailable", EGRESS_MESSAGE, vendor_status=vendor_status,
                       vendor_error_type=reason)


def _causes(error: BaseException) -> list[BaseException]:
    out, seen = [], set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        out.append(current)
        current = current.__cause__ or current.__context__
    return out


def _proxy_failed(error: BaseException) -> bool:
    """A connection that could not be made: every hosted request goes to llm-egress first, so
    a connect failure or a refused tunnel is the proxy's (api/llm-egress.md, 5)."""
    return any(isinstance(cause, (httpx2.ConnectError, httpx2.ProxyError, httpx2.ConnectTimeout))
               for cause in _causes(error))


def _cut(error: BaseException) -> bool:
    """The connection broke while the answer was being read (a cut stream)."""
    return any(isinstance(cause, (httpx2.RemoteProtocolError, httpx2.ReadError)) for cause in _causes(error))


def _error_body(error: anthropic.APIStatusError) -> dict:
    body = error.body if isinstance(error.body, dict) else {}
    inner = body.get("error") if isinstance(body.get("error"), dict) else body
    return inner if isinstance(inner, dict) else {}


def read_status_error(error: anthropic.APIStatusError) -> HostedError:
    """The table of 7.3 for an HTTP status after the SDK's retries."""
    status = error.status_code
    inner = _error_body(error)
    code = inner.get("code")
    if isinstance(code, str) and code.startswith("egress_"):
        return egress_unavailable(status, code)  # the proxy's own answer (api/llm-egress.md, 5)
    vendor_type = inner.get("type")
    # An audit field holds a code only: anything else the vendor might send is left out.
    vendor_type = vendor_type if isinstance(vendor_type, str) and _CODE.fullmatch(vendor_type) else None
    if status == 429 or status >= 500:
        return overloaded(status, vendor_type)
    return model_error(status, vendor_type)


class AnthropicBackend(Backend):
    name = "anthropic"

    def __init__(self, settings, *, http_client: httpx2.AsyncClient | None = None):
        self.settings = settings
        self.model = settings.hosted_model
        self._http_client = http_client
        self._client: anthropic.AsyncAnthropic | None = None

    def client(self) -> anthropic.AsyncAnthropic:
        if self._client is None:
            settings = self.settings
            http_client = self._http_client or anthropic.DefaultAsyncHttpxClient(
                proxy=settings.hosted_proxy_url, trust_env=False)
            self._client = anthropic.AsyncAnthropic(
                api_key=settings.anthropic_api_key.get_secret_value(), base_url=settings.hosted_base_url,
                max_retries=SDK_RETRIES, timeout=float(settings.hosted_timeout_seconds), http_client=http_client)
        return self._client

    # ------------------------------------------------------------------ the request

    def prepare(self, request: dict) -> dict:
        settings = self.settings
        body: dict = {"model": request["model"], "max_tokens": settings.hosted_max_tokens,
                      "system": request["system"], "messages": request["messages"]}
        tools = request.get("tools") or []
        if tools:
            body["tools"] = [{"name": tool["name"], "description": tool["description"],
                              "input_schema": tool["inputSchema"], "strict": True} for tool in tools]
            body["tool_choice"] = {"type": "auto"}
        body["output_config"] = {"effort": settings.hosted_effort}
        if settings.hosted_refusal_fallback == "default":
            body["fallbacks"] = "default"
        body["stream"] = True
        return body

    # ------------------------------------------------------------------ the call

    async def call(self, run: Run, request: dict) -> ModelOutput:
        params = {key: value for key, value in request.items() if key != "stream"}
        if "fallbacks" in params:
            params["betas"] = [FALLBACK_BETA]
        started = time.monotonic()
        try:
            async with asyncio.timeout(self.settings.hosted_timeout_seconds):
                async with self.client().beta.messages.stream(**params) as stream:
                    message = await stream.get_final_message()
        except IfpError:
            raise
        except TimeoutError:
            raise self._failed(overloaded(None, "timeout"), started) from None
        except anthropic.APITimeoutError:
            raise self._failed(overloaded(None, "timeout"), started) from None
        except anthropic.APIConnectionError as error:
            if _proxy_failed(error):
                failure = egress_unavailable(None, "unreachable")
            else:
                failure = overloaded(None, "stream_cut" if _cut(error) else "connection")
            raise self._failed(failure, started) from None
        except anthropic.APIStatusError as error:
            raise self._failed(read_status_error(error), started) from None
        except httpx2.HTTPError as error:  # the stream broke after it had started
            failure = egress_unavailable(None, "unreachable") if _proxy_failed(error) else overloaded(None, "stream_cut")
            raise self._failed(failure, started) from None
        except Exception as error:  # an answer that is not the vendor's shape (not JSON, wrong order)
            raise self._failed(model_error(200, "malformed_response:" + type(error).__name__), started) from None
        return self._output(message, started)

    def _failed(self, error: HostedError, started: float) -> HostedError:
        log_event("hosted_call_failed", "warning", code=error.code, vendor_status=error.vendor_status,
                  vendor_error_type=error.vendor_error_type, duration_ms=int((time.monotonic() - started) * 1000))
        return error

    def _output(self, message, started: float) -> ModelOutput:
        stop_reason = message.stop_reason
        if stop_reason is None:  # the stream ended before message_delta: a cut stream
            raise self._failed(overloaded(200, "stream_cut"), started)
        blocks = [block.to_dict(mode="json") for block in message.content]
        tool_calls = [{"id": block.get("id"), "name": block.get("name"), "input": block.get("input")}
                      for block in blocks if block.get("type") == "tool_use"]
        text = "".join(block.get("text", "") for block in blocks if block.get("type") == "text")
        details = getattr(message, "stop_details", None)
        category = getattr(details, "category", None) if details is not None else None
        kind = {"end_turn": "final", "stop_sequence": "final", "tool_use": "tool_requests",
                "refusal": "refused"}.get(stop_reason, "cut_off")
        usage = message.usage
        log_event("hosted_call_done", "info", stop_reason=stop_reason, blocks=len(blocks), tool_calls=len(tool_calls),
                  input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
                  duration_ms=int((time.monotonic() - started) * 1000))
        return ModelOutput(kind=kind, stop_reason=stop_reason, model=message.model, blocks=blocks,
                           text=text if kind == "final" else None, tool_calls=tool_calls, refusal_category=category,
                           input_tokens=usage.input_tokens or 0, output_tokens=usage.output_tokens or 0,
                           raw=message.to_dict(mode="json"), vendor_status=200, vendor_error_type=None)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.close()
        elif self._http_client is not None:
            await self._http_client.aclose()
