"""The `llama` backend of the local route (api/llm-gateway.md, section 7.2; branch 28).

    backend = LlamaBackend(settings.local_llm_url, max_tokens=..., timeout_seconds=...)
    body = backend.prepare(request)                # the chat body: the audit payload `prompt`
    output = await backend.call(run, body)         # one POST /v1/chat/completions
    ready = await backend.ready()                  # GET /health: 200 only once the model is loaded

The llama.cpp server of the cell (`local-llm-<cell>`, model Qwen3-4B-Q4_K_M.gguf) is called
through its OpenAI-compatible chat path: no credential, no streaming, tool calling only in
`model` mode. The gateway keeps its transcript in the vendor's Messages shape
(app.transcript.Run.request); this module translates that request to the chat shape and the
server's answer back to a ModelOutput. Nothing here decides what the model is shown: the chat
body prepare() makes is sent unchanged and is the exact request that went to `model.call.opened`.

Thinking is off. The server is started with `--reasoning off`, `--reasoning-format deepseek` and
the template switch `enable_thinking=false` (topology.yaml, local-llm-<cell>); every request
sends `chat_template_kwargs: {"enable_thinking": false}` as well. Whatever thought might still
come back (`message.reasoning_content`, or a `<think>` block in the text) is never part of the
answer: it stays in the raw response, which goes to the audit payload unchanged.

Errors (7.2): no connection, or no answer within the time limit -> 503 local_llm_unavailable; a
503 of the server itself (the model is still loading) -> 503 local_llm_unavailable as well; any
other status, or an answer that is not the chat shape -> 502 local_model_error. A connection that
cannot be made, or a 503 while the model loads, is tried again for CONNECT_RETRY_SECONDS
(services start in any order); a request the server answered is never sent twice.

The time limit LOCAL_TIMEOUT_SECONDS holds for a whole step: the one repair attempt of 6.3 (a
second call within the same step) gets only what is left of it. So a step on the local route
never takes longer than the limit, and the agent runtime's step time-out (330 s) is longer than
any step (agents/_runtime/app/callees.py).
"""

from __future__ import annotations

import asyncio
import json
import re
import time

import httpx

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app.backends import Backend, ModelOutput, StubBackend
from app.routing import LOCAL_MODEL_NAME
from app.transcript import Run

CHAT_PATH = "/v1/chat/completions"
HEALTH_PATH = "/health"
CONNECT_SECONDS = 5.0
CONNECT_RETRY_SECONDS = 10.0
RETRY_PAUSE_SECONDS = 0.5
HEALTH_TIMEOUT_SECONDS = 3.0
MIN_CALL_SECONDS = 1.0

UNAVAILABLE_MESSAGE = "The local model cannot be reached at the moment."
ERROR_MESSAGE = "The local model answered with an error."

# Sampling for answers written from facts: low temperature, the model's recommended top_p and
# top_k for non-thinking use, a fixed seed so the same transcript tends to give the same text.
SAMPLING = {"temperature": 0.2, "top_p": 0.8, "top_k": 20, "seed": 42}
TEMPLATE_KWARGS = {"enable_thinking": False}

_THINK = re.compile(r"<think>.*?</think>\s*", re.DOTALL)
_CLOSE_ONLY = re.compile(r"\A.*?</think>\s*", re.DOTALL)
_OPEN_THINK = re.compile(r"^\s*<think>.*\Z", re.DOTALL)  # a think block that was never closed
# [F1, F2], [F1,F2; F3], [F1, 2]: one bracket per reference, as the gateway records them (5.2).
_GROUP = re.compile(r"\[\s*F\d+(?:\s*[,;]\s*F?\d+)+\s*\]")
_NUMBER = re.compile(r"\d+")


def unavailable() -> IfpError:
    return IfpError(503, "local_llm_unavailable", UNAVAILABLE_MESSAGE)


def model_error() -> IfpError:
    return IfpError(502, "local_model_error", ERROR_MESSAGE)


# ------------------------------------------------------------------ the request: Messages -> chat


def _texts(blocks: list[dict]) -> list[str]:
    return [block.get("text", "") for block in blocks if isinstance(block, dict) and block.get("type") == "text"]


def _tool_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n\n".join(_texts(content))
    return "" if content is None else str(content)


def chat_messages(request: dict) -> list[dict]:
    """The transcript in the chat shape. System first; per Messages turn: a user turn's text
    blocks become one user message (joined by an empty line), its tool results one `tool`
    message each (right after the assistant message that asked for them, as the chat shape
    wants); an assistant turn's text becomes its content and its tool_use blocks its
    tool_calls, with the arguments as JSON text."""
    out: list[dict] = [{"role": "system", "content": request.get("system") or ""}]
    for message in request.get("messages") or []:
        content = message.get("content")
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content or [])
        if message.get("role") == "assistant":
            text = "\n\n".join(_texts(blocks))
            calls = [{"id": block["id"], "type": "function",
                      "function": {"name": block["name"],
                                   "arguments": json.dumps(block.get("input"), ensure_ascii=False,
                                                           separators=(",", ":"))}}
                     for block in blocks if isinstance(block, dict) and block.get("type") == "tool_use"]
            item: dict = {"role": "assistant", "content": text if text or not calls else None}
            if calls:
                item["tool_calls"] = calls
            out.append(item)
            continue
        for block in blocks:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                out.append({"role": "tool", "tool_call_id": block.get("tool_use_id"),
                            "content": _tool_text(block.get("content"))})
        texts = _texts(blocks)
        if texts:
            out.append({"role": "user", "content": "\n\n".join(texts)})
    return out


def chat_tools(request: dict) -> list[dict]:
    """The contract's tools (`model` mode) in the chat shape; none in `guided` mode."""
    return [{"type": "function",
             "function": {"name": tool["name"], "description": tool.get("description") or "",
                          "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}}}}
            for tool in request.get("tools") or []]


def chat_request(request: dict, *, max_tokens: int) -> dict:
    """The body of POST /v1/chat/completions for one gateway request."""
    body = {"model": LOCAL_MODEL_NAME, "messages": chat_messages(request), "max_tokens": max_tokens,
            "stream": False, "chat_template_kwargs": dict(TEMPLATE_KWARGS), **SAMPLING}
    tools = chat_tools(request)
    if tools:
        body["tools"] = tools
        # "required" only in the first step of a guided run's fallback (branch 56b); "auto" otherwise.
        body["tool_choice"] = "required" if request.get("tool_choice") == "required" else "auto"
        body["parallel_tool_calls"] = True
    return body


# ------------------------------------------------------------------ the answer: chat -> ModelOutput


def clean_text(text: str | None) -> str | None:
    """The answer text as the gateway records it: no think block, references one per bracket
    ([F1, F2] -> [F1] [F2]), no space around. None stays None."""
    if text is None:
        return None
    cleaned = _THINK.sub("", text)
    cleaned = _CLOSE_ONLY.sub("", cleaned)  # the template opened the block, the model closed it
    cleaned = _OPEN_THINK.sub("", cleaned)

    def split(match: re.Match) -> str:
        return " ".join(f"[F{number}]" for number in _NUMBER.findall(match.group(0)))

    return _GROUP.sub(split, cleaned).strip()


def _arguments(raw) -> dict | None:
    """The arguments of a tool call as an object, or None (the gateway then repairs once)."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    try:
        value = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def has_thought(answer: dict) -> bool:
    """True when the server's answer carries a thought: a reasoning block, or a think tag in
    the text (LLC-06 says neither may appear with thinking off)."""
    try:
        message = answer["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        return False
    content = message.get("content") if isinstance(message.get("content"), str) else ""
    return bool(message.get("reasoning_content")) or "<think>" in content or "</think>" in content


def read_answer(answer: dict, *, step_no: int) -> ModelOutput:
    """A ModelOutput from the server's chat answer. Raises local_model_error when the answer
    is not the chat shape."""
    try:
        choice = answer["choices"][0]
        message = choice["message"]
    except (KeyError, IndexError, TypeError):
        raise model_error() from None
    if not isinstance(message, dict):
        raise model_error()
    finish = choice.get("finish_reason")
    text = clean_text(message.get("content") if isinstance(message.get("content"), str) else None)
    calls = []
    for number, call in enumerate(message.get("tool_calls") or [], start=1):
        function = (call or {}).get("function") or {}
        call_id = call.get("id") if isinstance(call, dict) and isinstance(call.get("id"), str) and call["id"] else None
        calls.append({"id": call_id or f"toolu_local_{step_no:02d}_{number:02d}", "name": function.get("name"),
                      "input": _arguments(function.get("arguments"))})
    blocks: list[dict] = []
    if text:
        blocks.append({"type": "text", "text": text})
    blocks += [{"type": "tool_use", "id": call["id"], "name": call["name"], "input": call["input"]} for call in calls]
    usage = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
    tokens = {"input_tokens": int(usage.get("prompt_tokens") or 0), "output_tokens": int(usage.get("completion_tokens") or 0)}
    if finish == "length":
        kind, stop = "cut_off", "max_tokens"
    elif calls:
        kind, stop = "tool_requests", "tool_use"
    else:
        # An empty answer has no text: the gateway asks once more, then fails the run (6.3).
        kind, stop = "final", "end_turn"
        text = text or None
    return ModelOutput(kind=kind, stop_reason=stop, model=LOCAL_MODEL_NAME, blocks=blocks,
                       text=text if kind == "final" else None, tool_calls=calls if kind == "tool_requests" else [],
                       raw=answer, **tokens)


# ------------------------------------------------------------------ the backend


class LlamaBackend(Backend):
    """LOCAL_ROUTE=llama: the llama.cpp server of the cell."""

    name = "llama"
    model = LOCAL_MODEL_NAME

    def __init__(self, base_url: str, *, max_tokens: int = 512, timeout_seconds: float = 300.0,
                 connect_retry_seconds: float = CONNECT_RETRY_SECONDS,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.max_tokens = max_tokens
        self.timeout_seconds = float(timeout_seconds)
        self.connect_retry_seconds = float(connect_retry_seconds)
        self._client = httpx.AsyncClient(base_url=self.base_url, follow_redirects=False, trust_env=False,
                                         transport=transport)
        self._deadlines: dict[tuple[str, int], float] = {}  # (run_id, step_no) -> end of that step's time

    # -- the step's time

    def _deadline(self, run: Run) -> float:
        """The end of this step's time: set by its first call, shared by the repair attempt."""
        step_no = run.steps + 1
        now = time.monotonic()
        for key in [key for key, end in self._deadlines.items() if end < now - 60]:
            del self._deadlines[key]
        return self._deadlines.setdefault((run.run_id, step_no), now + self.timeout_seconds)

    # -- the request

    def prepare(self, request: dict) -> dict:
        """The chat body this backend sends: the audit payload `prompt` of model.call.opened is
        this exact body (api/llm-gateway.md, section 9), not the gateway's Messages request."""
        return chat_request(request, max_tokens=self.max_tokens)

    # -- the call

    async def call(self, run: Run, request: dict) -> ModelOutput:
        """Sends `request`, the body prepare() made, unchanged."""
        step_no = run.steps + 1
        deadline = self._deadline(run)
        body = request
        retry_until = time.monotonic() + self.connect_retry_seconds
        while True:
            left = deadline - time.monotonic()
            if left < MIN_CALL_SECONDS:
                log_event("local_model_out_of_time", "error", ids={"run_id": run.run_id}, step_no=step_no)
                raise unavailable()
            timeout = httpx.Timeout(left, connect=min(CONNECT_SECONDS, left))
            try:
                response = await self._client.post(CHAT_PATH, json=body, timeout=timeout)
            except httpx.ConnectError:
                if time.monotonic() < retry_until:
                    await asyncio.sleep(RETRY_PAUSE_SECONDS)
                    continue
                log_event("local_model_unreachable", "error", ids={"run_id": run.run_id}, step_no=step_no)
                raise unavailable() from None
            except httpx.TimeoutException:
                log_event("local_model_timed_out", "error", ids={"run_id": run.run_id}, step_no=step_no)
                raise unavailable() from None
            except httpx.TransportError:
                log_event("local_model_connection_lost", "error", ids={"run_id": run.run_id}, step_no=step_no)
                raise unavailable() from None
            if response.status_code == 503:  # the server is up and still loading the model
                if time.monotonic() < retry_until:
                    await asyncio.sleep(RETRY_PAUSE_SECONDS)
                    continue
                log_event("local_model_loading", "error", ids={"run_id": run.run_id}, step_no=step_no)
                raise unavailable()
            break
        if response.status_code != 200:
            log_event("local_model_error", "error", ids={"run_id": run.run_id}, step_no=step_no,
                      status=response.status_code)
            raise model_error()
        try:
            answer = response.json()
        except ValueError:
            raise model_error() from None
        if not isinstance(answer, dict):
            raise model_error()
        output = read_answer(answer, step_no=step_no)
        if has_thought(answer):
            # Thinking is off on the server; a thought that still appears is kept out of the
            # answer and noted (LLC-06), never logged as text.
            log_event("local_model_thought_removed", "warning", ids={"run_id": run.run_id}, step_no=step_no)
        return output

    async def ready(self) -> bool:
        """6.7 local_route: the server's GET /health is 200 once the model is loaded (503 while
        it loads)."""
        try:
            response = await self._client.get(HEALTH_PATH, timeout=HEALTH_TIMEOUT_SECONDS)
        except httpx.HTTPError:
            return False
        return response.status_code == 200

    async def aclose(self) -> None:
        await self._client.aclose()


def local_backend(settings, *, transport: httpx.AsyncBaseTransport | None = None) -> Backend:
    """The backend of the local route for these settings: llama or the stub (7.1, 7.2)."""
    if settings.local_route == "stub":
        return StubBackend()
    return LlamaBackend(settings.local_llm_url, max_tokens=settings.local_max_tokens,
                        timeout_seconds=settings.local_timeout_seconds, transport=transport)
