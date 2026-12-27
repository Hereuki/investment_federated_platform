"""The run and its transcript (api/llm-gateway.md, sections 1, 5 and 5.2).

The transcript lives here, in the gateway's memory, and nowhere else. It is append-only: the
question and history given at open, then, per step, what the model wrote and what came back
for it. What a model is shown is rendered from it at every step, in the same bytes each time.

A model is shown only:
- the registered instructions of the session's agent and the platform's answer rules;
- the history given at open (question, envelope bodies, answer text of each kept turn);
- the question given at open;
- in `model` mode the tool list of the session's contract;
- the bodies of verified envelopes (hosted route: whole, without sig; local route: a short
  form of at most local_facts_per_envelope statements, a cap of policy/caps.yaml).

The request is written in the shape of the vendor's Messages API (system, messages, tools),
whatever the backend. It is the exact request that goes to `model.call.opened` as `prompt`.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field

from ifp_common.envelope import canonical_json
from ifp_common.session import SessionClaims

from app.generated import AgentFiles

STATUSES = ("open", "final", "refused", "failed", "cancelled")
NOTHING_FOUND = "Nothing was found in this view."
PLAN_TOOL = "query_plan"
# A question that asks for a count (branch 56b): only then is a counting operation a candidate.
COUNT_WORDS = re.compile(r"\b(how many|count|counts|counting|number of|total)\b", re.IGNORECASE)
SEARCH_TOOL = "semantic_search"
# The note a model is shown when a guided run falls back to model steps (docs/contracts/query-plans.md,
# api/llm-gateway.md 5.4; branch 56b). Fixed text: never the question, never a value.
FALLBACK_NOTE = (
    "No approved operation was chosen for this question by its words. Call one of the other listed "
    "operations only if its result is exactly what the question asks: a count answers only a question "
    "that asks how many, a profile only a question about one named entity. To list, filter, rank or "
    "compare things, call query_plan with a plan that uses only the listed classes, relations and "
    "properties. Ids of entities come from earlier facts or from semantic_search. Then answer from the "
    "facts only, citing them."
)
_REF = re.compile(r" ?\[F(\d+)\]")


@dataclass(frozen=True)
class RouteInfo:
    route: str
    backend: str  # stub, llama, anthropic
    model: str
    location: str  # in_cell, outside
    plan_mode: str  # model, guided

    def as_dict(self) -> dict:
        return {"route": self.route, "backend": self.backend, "model": self.model, "location": self.location,
                "plan_mode": self.plan_mode}


@dataclass
class HistoryTurn:
    seq: int
    question: str
    answer: str
    envelopes: list[dict]  # verified wire forms


@dataclass
class Fact:
    ref: str  # F<n>
    fact_id: str
    statement: str


@dataclass
class ToolRequest:
    request_id: str
    tool: str  # the tool name the model asked for
    operation: str  # the operation name the answering envelope must carry
    parameters: dict


@dataclass
class Result:
    """One answered tool request (model mode) or one guided hand-back item."""

    request_id: str | None
    envelope: dict | None  # verified wire form
    error_code: str | None
    operation: str | None
    error_reason: str | None = None  # plan_invalid only: one word of the plan checks (branch 56b)


@dataclass
class Run:
    run_id: str
    sid: str
    claims: SessionClaims
    agent: AgentFiles
    question: str
    build: dict  # build_id, synthetic, resident (given at open)
    history: list[HistoryTurn]  # the turns the model sees (newest kept)
    history_stamps: list[dict | None]  # build stamps of every supplied history envelope
    route: RouteInfo
    rule: str | None
    decision_id: str
    opened_ref: str
    facts_per_envelope: int
    status: str = "open"
    failure_code: str | None = None
    refusal: dict | None = None
    steps: int = 0
    accepted: list[dict] = field(default_factory=list)  # envelopes of this run, in the order accepted
    envelope_ids: set = field(default_factory=set)
    facts: list[Fact] = field(default_factory=list)
    refs: dict = field(default_factory=dict)  # fact_id -> F<n>
    guided_results: list[Result] = field(default_factory=list)
    rounds: list[dict] = field(default_factory=list)  # model mode: {"blocks": [...], "results": [Result]}
    outstanding: dict = field(default_factory=dict)  # request_id -> ToolRequest
    operation_errors: list[dict] = field(default_factory=list)
    answer: dict | None = None
    usage: dict = field(default_factory=lambda: {"steps": 0, "input_tokens": 0, "output_tokens": 0})
    audit_refs: list[str] = field(default_factory=list)
    ended_at: float | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The fallback of a guided run (branch 56b): candidates given at open (ranked by ask-service),
    # whether the run fell back, at which step, and how many model steps it may take.
    candidates: list = field(default_factory=list)
    fallback: bool = False
    fallback_from_step: int = 0
    plan_steps: int = 3

    @property
    def mode(self) -> str:
        """`model` while a guided run is in its fallback; otherwise the route's plan mode."""
        return "model" if self.fallback else self.route.plan_mode

    def fallback_allowed(self) -> bool:
        return self.route.plan_mode == "guided" and self.plan_steps > 0 and self.agent.tool(PLAN_TOOL) is not None

    def fallback_steps_left(self) -> int:
        return self.plan_steps - (self.steps - self.fallback_from_step)

    # ------------------------------------------------------------------ facts and references

    def add_facts(self, envelope: dict) -> None:
        for fact in envelope["body"]["facts"]:
            if fact["fact_id"] in self.refs:
                continue
            ref = f"F{len(self.facts) + 1}"
            self.refs[fact["fact_id"]] = ref
            self.facts.append(Fact(ref=ref, fact_id=fact["fact_id"], statement=fact["statement"]))

    def all_envelopes(self) -> list[dict]:
        """Every envelope in the transcript, history first."""
        return [envelope for turn in self.history for envelope in turn.envelopes] + list(self.accepted)

    def data_stamps(self) -> tuple[bool, bool]:
        """(resident, synthetic) of 5.3: the build stamp given at open and every envelope of the
        run or of its history. An envelope with build null changes neither."""
        resident = self.build["resident"] is True
        synthetic = self.build["synthetic"] is True
        stamps = list(self.history_stamps) + [envelope["body"]["build"] for envelope in self.accepted]
        for stamp in stamps:
            if stamp is None:
                continue
            resident = resident or stamp.get("resident") is not False
            synthetic = synthetic and stamp.get("synthetic") is True
        return resident, synthetic

    def looked_up(self) -> bool:
        """True once anything was handed back in this run: an envelope (even with no fact) or an
        operation's error code (6.3, branch 39: a run that looked nothing up is refused
        no_approved_query)."""
        return bool(self.accepted or self.operation_errors or self.guided_results
                    or any(round_["results"] for round_ in self.rounds))

    def finished(self) -> bool:
        return self.status != "open"

    def end(self, status: str, failure_code: str | None = None) -> None:
        self.status = status
        self.failure_code = failure_code
        self.outstanding.clear()
        self.ended_at = time.monotonic()

    # ------------------------------------------------------------------ what a model is shown

    def envelope_text(self, envelope: dict) -> str:
        body = envelope["body"]
        if self.route.route == "hosted":
            refs = {fact["fact_id"]: self.refs[fact["fact_id"]] for fact in body["facts"]}
            return canonical_json({"envelope": body, "refs": refs}).decode("utf-8")
        shown = list(body["facts"][: self.facts_per_envelope])
        # A stopped traversal's own fact (its last: "Stopped at the budget, N steps reached.") is
        # always listed, last, even beyond the limit (api/llm-gateway.md 6; branch 45).
        completion = body.get("completion")
        if isinstance(completion, dict) and completion.get("state") == "stopped" and body["facts"] \
                and body["facts"][-1] not in shown:
            shown.append(body["facts"][-1])

        def item(fact: dict) -> dict:
            out = {"ref": self.refs[fact["fact_id"]], "statement": fact["statement"]}
            marks = fact.get("marks")
            if isinstance(marks, list) and marks:  # derived, model-derived (branch 45)
                out["marks"] = list(marks)
            return out

        return canonical_json({
            "operation": body["operation"].get("name"),
            "facts": [item(fact) for fact in shown],
            "more_facts_not_shown": len(body["facts"]) - len(shown),
        }).decode("utf-8")

    @staticmethod
    def refused_text(code: str, reason: str | None = None) -> str:
        return f"the operation was refused: {code}" + (f" ({reason})" if reason else "")

    def tools(self) -> list[dict]:
        if self.fallback:
            # The fallback offers the candidates, semantic_search and query_plan; its last step none,
            # so the model answers from the facts it has (api/llm-gateway.md 5.4).
            if self.fallback_steps_left() <= 1:
                return []
            asks_count = COUNT_WORDS.search(self.question) is not None
            candidates = [name for name in self.candidates if asks_count or name not in self.agent.counts]
            names = list(dict.fromkeys([PLAN_TOOL] + candidates + [SEARCH_TOOL]))
            by_name = {tool.name: tool for tool in self.agent.tools}
            return [by_name[name].as_listed() for name in names if name in by_name]
        if self.route.plan_mode != "model":
            return []
        return [tool.as_listed() for tool in self.agent.tools]

    def offered(self) -> set[str]:
        return {tool["name"] for tool in self.tools()}

    def _result_block(self, result: Result) -> dict:
        content = self.envelope_text(result.envelope) if result.envelope is not None \
            else self.refused_text(result.error_code, result.error_reason)
        return {"type": "tool_result", "tool_use_id": result.request_id, "content": content}

    def messages(self, *, extra_results: list[Result] | None = None) -> list[dict]:
        out: list[dict] = []
        for turn in self.history:
            content = [{"type": "text", "text": turn.question}]
            content += [{"type": "text", "text": self.envelope_text(envelope)} for envelope in turn.envelopes]
            out.append({"role": "user", "content": content})
            out.append({"role": "assistant", "content": [{"type": "text", "text": turn.answer}]})
        question = [{"type": "text", "text": self.question}]
        guided = list(self.guided_results) + (list(extra_results or []) if self.mode == "guided" else [])
        for result in guided:
            question.append({"type": "text", "text": self.envelope_text(result.envelope) if result.envelope is not None
                             else self.refused_text(result.error_code)})
        if self.fallback:
            question.append({"type": "text", "text": FALLBACK_NOTE})
        out.append({"role": "user", "content": question})
        # Each round: what the model wrote, then either the results of its tool requests (all
        # of one step in one user message) or the gateway's note that the output was unusable.
        for number, round_ in enumerate(self.rounds):
            out.append({"role": "assistant", "content": list(round_["blocks"])})
            results = list(round_["results"])
            if number == len(self.rounds) - 1 and extra_results and self.mode == "model":
                results = results + list(extra_results)
            if round_.get("feedback"):
                out.append({"role": "user", "content": list(round_["feedback"])})
            elif results:
                out.append({"role": "user", "content": [self._result_block(result) for result in results]})
        return out

    def request(self, model_name: str, *, extra_results: list[Result] | None = None) -> dict:
        """The request of the next model call, in the vendor's Messages shape."""
        body = {"model": model_name, "system": self.agent.system_text(),
                "messages": self.messages(extra_results=extra_results)}
        tools = self.tools()
        if tools:
            body["tools"] = tools
            if self.fallback and self.steps == self.fallback_from_step and self.route.route == "local":
                # The first fallback step must name a tool: the local server's grammar then holds the
                # reply to the listed schemas (query-plans.md 6). The hosted route is never in a fallback.
                body["tool_choice"] = "required"
        return body

    def prompt_chars(self, *, extra_results: list[Result] | None = None, history: list[HistoryTurn] | None = None) -> int:
        """The size of the transcript, in characters: instructions, every text and every tool
        result. The local route's budget is counted in this measure (6.2 step 7 and 6.4). The
        tool list of `model` mode is fixed per contract and not part of it."""
        saved = self.history
        if history is not None:
            self.history = history
        try:
            body = self.request("budget", extra_results=extra_results)
        finally:
            self.history = saved
        total = len(body["system"])
        for message in body["messages"]:
            for block in message["content"]:
                total += len(block.get("text", "")) + len(block.get("content", "")) if isinstance(block, dict) else 0
        return total

    # ------------------------------------------------------------------ the answer of record

    def record_answer(self, text: str) -> dict:
        """[F<n>] -> [1], [2], ... in order of first use; a reference to no fact of the
        transcript is removed and counted."""
        by_ref = {fact.ref: fact for fact in self.facts}
        markers: dict[str, int] = {}
        citations: list[dict] = []
        unresolved = 0

        def replace(match: re.Match) -> str:
            nonlocal unresolved
            ref = "F" + match.group(1)
            fact = by_ref.get(ref)
            if fact is None:
                unresolved += 1
                return ""
            if ref not in markers:
                markers[ref] = len(markers) + 1
                citations.append({"marker": markers[ref], "fact_id": fact.fact_id})
            space = " " if match.group(0).startswith(" ") else ""
            return f"{space}[{markers[ref]}]"

        recorded = _REF.sub(replace, text)
        self.answer = {"text": recorded, "citations": citations, "unresolved_citations": unresolved}
        return self.answer

    def answer_body(self) -> dict:
        answer = self.answer if self.status == "final" and self.answer is not None else None
        return {
            "run_id": self.run_id,
            "status": self.status,
            "answer": {
                "text": answer["text"] if answer else None,
                "citations": list(answer["citations"]) if answer else [],
                "unresolved_citations": answer["unresolved_citations"] if answer else 0,
            },
            "refusal": self.refusal,
            "failure_code": self.failure_code,
            "envelopes": list(self.accepted),
            "operation_errors": list(self.operation_errors),
            "model": dict(self.route.as_dict(), rule=self.rule, decision_id=self.decision_id),
            "usage": dict(self.usage),
            "audit_refs": list(self.audit_refs),
        }
