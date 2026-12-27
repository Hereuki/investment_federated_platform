"""What stands behind a route (api/llm-gateway.md, section 7).

    body = backend.prepare(request)
    output = await backend.call(run, body)

Every backend gets the run (read-only) and the request the gateway built
(app.transcript.Run.request). prepare() turns it into the exact body the backend sends (that
body is the audit payload `prompt` of model.call.opened, written before the call); call()
sends it and returns a ModelOutput. A backend that cannot answer raises IfpError with the code
of section 7: the step fails, the run ends, and nothing is sent to another route.

Built: `stub` (7.1, branch 19), `llama` (7.2, branch 28, its own module app/llama.py) and
`anthropic` (7.3, branch 29, app.hosted). Without an API key the hosted route is never chosen
at all ("not configured") and no hosted client is made.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ifp_common.errors import IfpError

from app import schema
from app.transcript import NOTHING_FOUND, Run


@dataclass
class ModelOutput:
    """One model call's outcome, as the gateway reads it."""

    kind: str  # final, tool_requests, refused, cut_off
    stop_reason: str  # end_turn, tool_use, refusal, max_tokens
    model: str  # the model that answered
    blocks: list[dict]  # the content blocks, recorded unchanged in the transcript
    text: str | None = None
    tool_calls: list[dict] = field(default_factory=list)  # {"id", "name", "input"}
    refusal_category: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    raw: dict = field(default_factory=dict)  # the response as received (audit payload "response")
    vendor_status: int | None = None
    vendor_error_type: str | None = None


class Backend:
    name = "backend"

    def prepare(self, request: dict) -> dict:
        """The exact body this backend sends for the gateway's request (default: unchanged)."""
        return request

    async def call(self, run: Run, request: dict) -> ModelOutput:  # pragma: no cover - interface
        raise NotImplementedError

    async def ready(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


# ------------------------------------------------------------------ 7.1 the stub


_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "each", "every", "for", "from", "give", "given", "in", "is",
    "it", "its", "of", "on", "one", "or", "the", "this", "that", "to", "what", "which", "with", "how", "me",
    "returns", "return", "s",
})
_TOKEN_EDGE = ".,;:!?\"'()[]{}<>"
_EXAMPLE = re.compile(r"for example ([A-Za-z0-9._-]+)")


def _words(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower()) if word not in _STOP}


def _tokens(question: str) -> list[str]:
    """The words of the question as written, without surrounding punctuation."""
    out = []
    for raw in question.split():
        token = raw.strip(_TOKEN_EDGE)
        if token:
            out.append(token)
    return out


def _shape(identifier: str) -> str:
    """The letters before the first dash: FND for FND-GL-0001."""
    return identifier.split("-", 1)[0]


def _candidates(prop: dict, tokens: list[str], used: set[str]) -> str | None:
    """A value for one string parameter, taken literally from the question: a token that
    matches the parameter's pattern (or enum), holds a digit (an identifier, not a word), and,
    when the parameter's description gives an example, has the example's shape (the letters
    before its first dash). The first such token not yet used."""
    enum = prop.get("enum")
    if isinstance(enum, list):
        for token in tokens:
            if token in enum and token not in used:
                return token
        return None
    types = prop.get("type") if isinstance(prop.get("type"), list) else [prop.get("type")]
    if "string" not in types:
        return None
    example = _EXAMPLE.search(prop.get("description") or "")
    for token in tokens:
        if token in used or not any(ch.isdigit() for ch in token):
            continue
        if example is not None and _shape(token) != _shape(example.group(1)):
            continue
        if schema.check(token, {key: value for key, value in prop.items() if key in schema.KNOWN}) is None:
            return token
    return None


_COUNT_WORDS = ("how many", "count", "number of")


def stub_plan_call(run: Run) -> dict | None:
    """The fallback of a guided run (7.1, branch 56b): a query plan whose start class is the
    vocabulary class the question names (its name, or its name with a trailing "s", without
    regard to case; the longest name first), counted when the question asks how many. None when
    the question names no class. Deterministic, and never a value of the question."""
    tool = run.agent.tool("query_plan")
    if tool is None or "query_plan" not in run.offered():
        return None
    classes = tool.input_schema.get("properties", {}).get("start", {}).get("properties", {}).get(
        "class", {}).get("enum") or []
    words = set(_WORD.findall(run.question.lower()))
    for name in sorted(classes, key=lambda c: (-len(c), c)):
        low = name.lower()
        if low in words or low + "s" in words or (low.endswith("y") and low[:-1] + "ies" in words):
            plan: dict = {"start": {"class": name}, "limit": 50}
            if any(phrase in run.question.lower() for phrase in _COUNT_WORDS):
                plan["count"] = True
            return {"name": "query_plan", "input": plan}
    return None


def stub_tool_call(run: Run) -> dict | None:
    """Model mode, step 1 (7.1): the tool whose name and description share the most words
    with the question (ties: the first in the tool list), with only the parameters whose value
    appears literally in the question. None when a required parameter cannot be filled.
    In a fallback, only the offered tools (branch 56b), and query_plan is left to stub_plan_call."""
    asked = _words(run.question)
    best, best_score = None, 0
    offered = run.offered() if run.fallback else None
    for tool in run.agent.tools:
        if offered is not None and (tool.name not in offered or tool.name == "query_plan"):
            continue
        score = len(asked & (_words(tool.name.replace("_", " ")) | _words(tool.description)))
        if score > best_score:
            best, best_score = tool, score
    if best is None:
        return None
    properties = best.input_schema.get("properties", {})
    required = best.input_schema.get("required", [])
    tokens, used, parameters = _tokens(run.question), set(), {}
    for name in required:
        value = _candidates(properties.get(name, {}), tokens, used)
        if value is None:
            return None
        parameters[name] = value
        used.add(value)
    if schema.check(parameters, best.input_schema) is not None:
        return None
    return {"name": best.name, "input": parameters}


def stub_answer(run: Run) -> str:
    """The stub's answer (7.1): the statement of every fact in the transcript, each followed by
    its reference, joined by spaces, in transcript order. With no fact, exactly the
    "nothing found" sentence."""
    if not run.facts:
        return NOTHING_FOUND
    return " ".join(f"{fact.statement} [{fact.ref}]" for fact in run.facts)


class StubBackend(Backend):
    """A deterministic stand-in inside the gateway. No network, no download. It can never
    invent a value: its answer is made of the envelopes' statements only."""

    name = "stub"
    model = "stub"

    async def call(self, run: Run, request: dict) -> ModelOutput:
        asked_before = any(block.get("type") == "tool_use" for round_ in run.rounds for block in round_["blocks"])
        text = None
        if run.mode == "model" and not asked_before:
            call = (stub_plan_call(run) or stub_tool_call(run)) if run.fallback else stub_tool_call(run)
            if call is None:
                text = NOTHING_FOUND  # 7.1: a required parameter cannot be filled
            else:
                tool_id = f"toolu_stub_{run.steps + 1:02d}_01"
                block = {"type": "tool_use", "id": tool_id, "name": call["name"], "input": call["input"]}
                return self._output("tool_requests", "tool_use", [block], request,
                                    tool_calls=[{"id": tool_id, "name": call["name"], "input": call["input"]}])
        if text is None:
            text = stub_answer(run)
        return self._output("final", "end_turn", [{"type": "text", "text": text}], request, text=text)

    def _output(self, kind: str, stop_reason: str, blocks: list[dict], request: dict, **kw) -> ModelOutput:
        size_in = len(request["system"]) + sum(len(str(message["content"])) for message in request["messages"])
        size_out = sum(len(str(block)) for block in blocks)
        raw = {"type": "message", "role": "assistant", "model": self.model, "content": blocks,
               "stop_reason": stop_reason}
        return ModelOutput(kind=kind, stop_reason=stop_reason, model=self.model, blocks=blocks, raw=raw,
                           input_tokens=max(1, size_in // 4), output_tokens=max(1, size_out // 4), **kw)


# ------------------------------------------------------------------ 7.2: a later branch


class NotBuiltBackend(Backend):
    """A backend of a later branch. A step on it is 501 not_implemented; nothing is sent."""

    def __init__(self, name: str, model: str, branch: str):
        self.name = name
        self.model = model
        self.branch = branch

    async def call(self, run: Run, request: dict) -> ModelOutput:
        raise IfpError(501, "not_implemented",
                       f"The {self.name} route of the gateway is built in a later branch ({self.branch}).")


class NotConfigured(Backend):
    """The hosted route without ANTHROPIC_API_KEY. It is never chosen (5.3: available.hosted is
    false), so a step can only reach it through a fault; it then refuses and sends nothing."""

    name = "anthropic"

    def __init__(self, model: str):
        self.model = model

    async def call(self, run: Run, request: dict) -> ModelOutput:
        from app.routing import no_model

        raise no_model()


def make_backends(settings, *, local_transport: httpx.AsyncBaseTransport | None = None) -> dict:
    """The two backends of the settings: the local route (stub or llama, app.llama.local_backend)
    and the hosted route (the vendor's SDK when a key is set, NotConfigured otherwise)."""
    from app.llama import local_backend  # app.llama imports this module

    local = local_backend(settings, transport=local_transport)
    if settings.hosted_configured():
        from app.hosted import AnthropicBackend

        hosted: Backend = AnthropicBackend(settings)
    else:
        hosted = NotConfigured(settings.hosted_model)
    return {"local": local, "hosted": hosted}
