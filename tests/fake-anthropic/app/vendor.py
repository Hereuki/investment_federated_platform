"""What the fake hosted server checks and answers (docs/contracts/api/llm-gateway.md, section 8).

Pure functions, no HTTP: main.py calls them.

    problem = check_request(headers, body)      # None, or (status, error type, message)
    plan = plan_answer(body, attempts)          # what to answer: Plan
    message = message_of(plan, ids)             # the vendor's Message JSON
    events = stream_events(message)             # the vendor's Server-Sent Events, in order

The answer is scripted by directives in the question text (the last user text that is not a
tool result and holds a directive; without one, the last user text):

    [[fake:call <tool> <one-line JSON>]]   (may repeat) first request: one tool_use block per
                                           directive; after the results: the default answer
    [[fake:refusal]]                       HTTP 200, stop_reason "refusal", category "cyber"
    [[fake:rate_limit <n>]]                429 rate_limit_error for the first n attempts
    [[fake:overloaded <n>]]                529 overloaded_error for the first n attempts
    [[fake:bad_tool]]                      a tool_use for "no_such_operation" (every request)
    [[fake:uncited]]                       end_turn with a sentence that cites [F999]
    [[fake:invent]]                        end_turn "The value is 123456.78." without citation
    [[fake:stream_cut]]                    message_start, then the connection is closed
    [[fake:malformed]]                     a body (or an event) that is not JSON
    [[fake:slow <seconds>]]                waits before answering

The default answer: "<statement> [F<n>]" for every fact of the envelopes in the request, in
transcript order; with no envelope, exactly "Nothing was found in this view.".

`[[fake:malformed]]` is not in the contract's list: it is the "malformed body" of LLM-27.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from app.config import FAKE_KEY, FALLBACK_BETA, MODEL

NOTHING_FOUND = "Nothing was found in this view."
UNCITED = "This statement cites a fact that is not in the transcript [F999]."
INVENTED = "The value is 123456.78."
BAD_TOOL = "no_such_operation"
REFUSAL_DETAILS = {"type": "refusal", "category": "cyber", "explanation": "fake refusal"}
USAGE = {"input_tokens": 100, "output_tokens": 20}
PIECE = 12  # characters per text_delta / input_json_delta

_DIRECTIVE = re.compile(r"\[\[fake:([a-z_]+)((?: [^\]]*)?)\]\]")
_CALL = re.compile(r"\[\[fake:call (\S+) (\{.*?\})\]\]")


# ------------------------------------------------------------------ request checks


def key_of(headers: dict[str, str]) -> str | None:
    """The API key as the vendor reads it: the header x-api-key, or "Authorization: Bearer <key>"
    (the vendor's SDK 2.x sends the key this way)."""
    if headers.get("x-api-key"):
        return headers["x-api-key"]
    scheme, _, value = headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def check_request(headers: dict[str, str], body: object) -> tuple[int, str, str] | None:
    """The vendor's checks for the things the gateway must get right, in the contract's order.
    `headers` has lower-case names. Returns None when the request is accepted."""
    if key_of(headers) != FAKE_KEY:
        return 401, "authentication_error", "invalid x-api-key"
    if not headers.get("anthropic-version"):
        return 400, "invalid_request_error", "anthropic-version: header is required"
    if not isinstance(body, dict):
        return 400, "invalid_request_error", "the body must be a JSON object"
    for name in ("model", "max_tokens", "messages"):
        if name not in body:
            return 400, "invalid_request_error", f"{name}: Field required"
    messages = body["messages"]
    if not isinstance(messages, list) or not messages:
        return 400, "invalid_request_error", "messages: at least one message is required"
    if not isinstance(body["max_tokens"], int) or body["max_tokens"] < 1:
        return 400, "invalid_request_error", "max_tokens: must be a positive integer"
    if body["model"] != MODEL:
        return 404, "not_found_error", f"model: {body['model']}"
    for name in ("temperature", "top_p", "top_k"):
        if name in body:
            return 400, "invalid_request_error", f"{name}: is not supported on this model"
    thinking = body.get("thinking")
    if isinstance(thinking, dict) and thinking.get("type") in ("disabled", "enabled"):
        return 400, "invalid_request_error", f"thinking.type: {thinking.get('type')} is not supported on this model"
    tool_choice = body.get("tool_choice")
    if isinstance(tool_choice, dict) and tool_choice.get("type") in ("any", "tool"):
        return 400, "invalid_request_error", "tool_choice: type \"tool\" and \"any\" are not supported for this model."
    for message in messages:
        if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
            return 400, "invalid_request_error", "messages: each message needs the role user or assistant"
    if messages[-1]["role"] == "assistant":
        return 400, "invalid_request_error", "This model does not support assistant message prefill."
    if "fallbacks" in body:
        betas = {part.strip() for part in headers.get("anthropic-beta", "").split(",")}
        if FALLBACK_BETA not in betas:
            return 400, "invalid_request_error", f"fallbacks: requires the beta header {FALLBACK_BETA}"
    return _check_tool_results(messages)


def _blocks(message: dict) -> list[dict]:
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []


def _check_tool_results(messages: list[dict]) -> tuple[int, str, str] | None:
    """Every tool_result answers an earlier tool_use; all results of one step are in the one
    user message right after the assistant message that asked for them."""
    asked: set[str] = set()
    for index, message in enumerate(messages):
        blocks = _blocks(message)
        if message["role"] == "assistant":
            wanted = [block.get("id") for block in blocks if block.get("type") == "tool_use"]
            asked.update(wanted)
            if wanted:
                following = messages[index + 1] if index + 1 < len(messages) else None
                given = {block.get("tool_use_id") for block in _blocks(following or {})
                         if block.get("type") == "tool_result"} if following and following["role"] == "user" else set()
                if not set(wanted) <= given:
                    return 400, "invalid_request_error", (
                        "messages: tool_use ids were found without tool_result blocks immediately after")
            continue
        results = [block for block in blocks if block.get("type") == "tool_result"]
        if not results:
            continue
        previous = messages[index - 1] if index > 0 else None
        if previous is None or previous["role"] != "assistant" or not any(
                block.get("type") == "tool_use" for block in _blocks(previous)):
            return 400, "invalid_request_error", "messages: tool_result blocks must follow the tool_use that asked for them"
        for block in results:
            if block.get("tool_use_id") not in asked:
                return 400, "invalid_request_error", "messages: unexpected tool_use_id found in tool_result blocks"
    return None


# ------------------------------------------------------------------ what to answer


def question_of(body: dict) -> str:
    """The question: the last user text that holds a directive; without one, the last user
    text. Tool results are not text."""
    texts = []
    for message in body["messages"]:
        if message.get("role") != "user":
            continue
        text = " ".join(block.get("text", "") for block in _blocks(message) if block.get("type") == "text")
        if text:
            texts.append(text)
    for text in reversed(texts):
        if "[[fake:" in text:
            return text
    return texts[-1] if texts else ""


def directives(question: str) -> dict[str, str]:
    """Directive name -> its argument (the first occurrence; `call` is read by calls())."""
    found: dict[str, str] = {}
    for match in _DIRECTIVE.finditer(question):
        found.setdefault(match.group(1), match.group(2).strip())
    return found


def calls(question: str) -> list[tuple[str, dict]]:
    out = []
    for match in _CALL.finditer(question):
        try:
            parameters = json.loads(match.group(2))
        except ValueError:
            continue
        if isinstance(parameters, dict):
            out.append((match.group(1), parameters))
    return out


def facts_shown(body: dict) -> list[tuple[str, str]]:
    """(F<n>, statement) of every fact of every envelope in the request, in transcript order:
    the hosted form {"envelope", "refs"} and the local short form {"operation", "facts"},
    in text blocks and in tool results."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def read(text: object) -> None:
        if not isinstance(text, str) or not text.startswith("{"):
            return
        try:
            shown = json.loads(text)
        except ValueError:
            return
        if not isinstance(shown, dict):
            return
        pairs = []
        if isinstance(shown.get("envelope"), dict) and isinstance(shown.get("refs"), dict):
            for fact in shown["envelope"].get("facts") or []:
                ref = shown["refs"].get(fact.get("fact_id"))
                if ref:
                    pairs.append((ref, fact.get("statement", "")))
        elif isinstance(shown.get("facts"), list):
            pairs = [(fact.get("ref"), fact.get("statement", "")) for fact in shown["facts"] if isinstance(fact, dict)]
        for ref, statement in pairs:
            if ref and ref not in seen:
                seen.add(ref)
                out.append((ref, statement))

    for message in body["messages"]:
        for block in _blocks(message):
            if block.get("type") == "text":
                read(block.get("text"))
            elif block.get("type") == "tool_result":
                content = block.get("content")
                if isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and part.get("type") == "text":
                            read(part.get("text"))
                else:
                    read(content)
    return out


def default_text(body: dict) -> str:
    facts = facts_shown(body)
    if not facts:
        return NOTHING_FOUND
    return " ".join(f"{statement} [{ref}]" for ref, statement in facts)


@dataclass
class Plan:
    """What the fake does with one accepted request."""

    error: tuple[int, str, str] | None = None  # status, error type, message
    retry_after: str | None = None
    stop_reason: str = "end_turn"
    content: list[dict] = field(default_factory=list)
    stop_details: dict | None = None
    cut: bool = False  # stream_cut
    malformed: bool = False
    slow: float = 0.0


def plan_answer(body: dict, attempt: int) -> Plan:
    """The answer to an accepted request. `attempt` counts the requests of this question so
    far, this one included (1 for the first)."""
    question = question_of(body)
    found = directives(question)
    plan = Plan()
    try:
        plan.slow = max(0.0, float(found.get("slow") or 0))
    except ValueError:
        plan.slow = 0.0
    for name, error_type, status in (("rate_limit", "rate_limit_error", 429), ("overloaded", "overloaded_error", 529)):
        if name in found:
            try:
                limit = int(found[name] or 1)
            except ValueError:
                limit = 1
            if attempt <= limit:
                plan.error = (status, error_type, "fake " + name)
                plan.retry_after = "0"
                return plan
    if "stream_cut" in found:
        plan.cut = True
        return plan
    if "malformed" in found:
        plan.malformed = True
        return plan
    if "refusal" in found:
        plan.stop_reason = "refusal"
        plan.stop_details = dict(REFUSAL_DETAILS)
        return plan
    answered = any(block.get("type") == "tool_result" for message in body["messages"] for block in _blocks(message))
    if "bad_tool" in found:
        plan.stop_reason = "tool_use"
        plan.content = [{"type": "tool_use", "id": "", "name": BAD_TOOL, "input": {}}]
        return plan
    wanted = calls(question)
    if wanted and not answered:
        plan.stop_reason = "tool_use"
        # A thinking block first, as the real model writes one: the gateway must pass it back
        # unchanged at the next step (contract 7.3, "History").
        plan.content = [{"type": "thinking", "thinking": "", "signature": ""}]
        plan.content += [{"type": "tool_use", "id": "", "name": name, "input": parameters} for name, parameters in wanted]
        return plan
    if "uncited" in found:
        text = UNCITED
    elif "invent" in found:
        text = INVENTED
    else:
        text = default_text(body)
    plan.content = [{"type": "text", "text": text}]
    return plan


# ------------------------------------------------------------------ the vendor's shapes


def error_body(error_type: str, message: str) -> dict:
    return {"type": "error", "error": {"type": error_type, "message": message}, "request_id": "req_fake"}


def message_of(plan: Plan, number: int, model: str) -> dict:
    """The complete Message. `number` makes the ids of this answer (msg_fake_0001, ...)."""
    content = []
    tools = 0
    for block in plan.content:
        block = dict(block)
        if block["type"] == "tool_use":
            tools += 1
            block["id"] = f"toolu_fake_{number:04d}_{tools:02d}"
        elif block["type"] == "thinking":
            block["signature"] = f"fake-signature-{number:04d}"
        content.append(block)
    return {"id": f"msg_fake_{number:04d}", "type": "message", "role": "assistant", "model": model,
            "content": content, "stop_reason": plan.stop_reason, "stop_sequence": None,
            "stop_details": plan.stop_details, "usage": dict(USAGE)}


def _pieces(text: str) -> list[str]:
    return [text[i:i + PIECE] for i in range(0, len(text), PIECE)] or [""]


def stream_events(message: dict) -> list[tuple[str, dict]]:
    """The vendor's events for a complete message: message_start, per block
    content_block_start / content_block_delta (in pieces) / content_block_stop, message_delta
    (stop_reason, stop_details, usage), message_stop."""
    start = dict(message, content=[], stop_reason=None, stop_details=None,
                 usage={"input_tokens": message["usage"]["input_tokens"], "output_tokens": 1})
    events: list[tuple[str, dict]] = [("message_start", {"type": "message_start", "message": start})]
    for index, block in enumerate(message["content"]):
        if block["type"] == "text":
            events.append(("content_block_start", {"type": "content_block_start", "index": index,
                                                   "content_block": {"type": "text", "text": ""}}))
            for piece in _pieces(block["text"]):
                events.append(("content_block_delta", {"type": "content_block_delta", "index": index,
                                                       "delta": {"type": "text_delta", "text": piece}}))
        elif block["type"] == "tool_use":
            events.append(("content_block_start", {"type": "content_block_start", "index": index,
                                                   "content_block": {"type": "tool_use", "id": block["id"],
                                                                     "name": block["name"], "input": {}}}))
            for piece in _pieces(json.dumps(block["input"], separators=(",", ":"))):
                events.append(("content_block_delta", {"type": "content_block_delta", "index": index,
                                                       "delta": {"type": "input_json_delta", "partial_json": piece}}))
        elif block["type"] == "thinking":
            events.append(("content_block_start", {"type": "content_block_start", "index": index,
                                                   "content_block": {"type": "thinking", "thinking": "",
                                                                     "signature": ""}}))
            events.append(("content_block_delta", {"type": "content_block_delta", "index": index,
                                                   "delta": {"type": "signature_delta",
                                                             "signature": block["signature"]}}))
        events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
    events.append(("message_delta", {"type": "message_delta",
                                     "delta": {"stop_reason": message["stop_reason"], "stop_sequence": None,
                                               "stop_details": message["stop_details"]},
                                     "usage": {"output_tokens": message["usage"]["output_tokens"]}}))
    events.append(("message_stop", {"type": "message_stop"}))
    return events


def sse(name: str, data: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode("utf-8")
