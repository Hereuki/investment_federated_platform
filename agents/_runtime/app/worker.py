"""One run, in its own short-lived process (api/agent-runtime.md, section 7).

    python -m app.worker        (started by app.runs for one run; never by hand)

The process reads ONE line of JSON on stdin - the run's start, with the session token - and
writes the run's events on stdout, one JSON object per line:

    {"event": "tool", "data": {...}, "steps": 1, "operations": 1}

It exits at `done`. It holds the token in memory only, writes no file, and shares no memory
with another run: each run is a new process. Everything else it might print (a log line of a
library) goes to stderr, so stdout carries nothing but events. A SIGTERM ends it at once
(cancel, time limit, a dropped stream): no further call is made.

The run loop:

- `model`: ask the gateway for the next step; call each requested operation with exactly the
  parameters given; hand every result back under its request id; repeat until `final` or
  `refused`. A requested tool that is not in the contract is never called: the run ends.
- `guided`: choose the operations (app.plan), call them, hand every result back with
  `request_id` null before the first step, then ask for one step: the answer. When nothing was
  chosen the gateway may answer that step with tool requests instead (the fallback of branch 56b,
  docs/contracts/query-plans.md): the run then goes on as `model` does, within max_steps.

The runtime never changes an envelope, never builds a prompt, and never sends the question or
any text to the gateway.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from app import events, plan
from app.callees import CalleeError, Gateway, Outcome, QueryApi
from app.team import OTHER_REGION, Team, load_team

MAX_ITEMS = 16  # the gateway takes 1 to 16 results per call


class RunEnded(Exception):
    """The run cannot go on: an `error` event with `code`, then `done` with `outcome`."""

    def __init__(self, code: str, outcome: str = "failed"):
        super().__init__(code)
        self.code = code
        self.outcome = outcome


class Run:
    def __init__(self, start: dict, team: Team, gateway: Gateway, query: QueryApi, emit):
        self.run_id = start["run_id"]
        self.question = start["question"]
        self.plan_mode = start["plan_mode"]
        self.cross_region = start["cross_region"] is True
        # The session token's time mode (tp.mode); it picks among routing entries of the same
        # question in guided mode (plan.same_time, branch 39).
        self.time_mode = "fixed" if start.get("time_mode") == "fixed" else "latest"
        self.cell = start["cell"]
        self.scope = start["scope"]
        self.surface = start["surface"]
        self.max_operations = start["guided_max_operations"]
        self.team = team
        self.gateway = gateway
        self.query = query
        self._emit = emit
        self.steps = 0
        self.operations = 0
        self.fallback = False   # a guided run in the gateway's fallback (branch 56b)

    # ---------------------------------------------------------------- events

    def emit(self, name: str, data: dict) -> None:
        self._emit({"event": name, "data": data, "steps": self.steps, "operations": self.operations})

    def stage(self, stage: str) -> None:
        self.emit("status", events.status(self.run_id, stage))

    # ---------------------------------------------------------------- the two callees

    async def step(self) -> dict:
        try:
            answer = await self.gateway.step(self.run_id)
        except CalleeError as error:
            raise RunEnded(error.code, "refused" if error.status == 403 else "failed") from None
        self.steps += 1
        return answer

    async def call(self, tool: str, parameters: dict) -> Outcome:
        self.stage("calling_operation")
        outcome = await self.query.call(tool, parameters)
        self.operations += 1
        self.emit("tool", {
            "run_id": self.run_id, "operation": tool, "surface": self.surface,
            "outcome": "ok" if outcome.envelope is not None else "refused",
            "error_code": outcome.error_code, "fact_count": outcome.fact_count,
            "envelope_id": outcome.envelope_id,
        })
        return outcome

    async def _hand(self, items: list[dict]) -> None:
        try:
            await self.gateway.hand_back(self.run_id, items)
        except CalleeError as error:
            if error.status == 413 and error.code == "transcript_too_large":
                raise
            raise RunEnded(error.code, "refused" if error.status == 403 else "failed") from None

    async def hand_back(self, items: list[dict]) -> None:
        """All results in calls of at most 16; on 413 transcript_too_large one per call, in
        order. `guided`: stop at the first that does not fit (the rest are not used). `model`:
        hand back the code transcript_too_large in place of each result that does not fit."""
        self.stage("handing_back")
        chunks = [items[i:i + MAX_ITEMS] for i in range(0, len(items), MAX_ITEMS)]
        for chunk in chunks:
            try:
                await self._hand(chunk)
                continue
            except CalleeError:
                pass  # 413: one per call
            for item in chunk:
                try:
                    await self._hand([item])
                except CalleeError:
                    if self.plan_mode == "guided" and not self.fallback:
                        return  # what did not fit is not used; the gateway decides the rest
                    await self._hand([{"request_id": item["request_id"], "envelope": None,
                                       "error_code": "transcript_too_large"}])

    # ---------------------------------------------------------------- the two plan modes

    async def guided(self) -> str:
        self.stage("planning")
        chosen = plan.choose(self.team, self.question, cell=self.cell, scope=self.scope,
                             cross_region=self.cross_region, limit=self.max_operations, time_mode=self.time_mode)
        results: list[dict] = []
        if chosen.lookups and len(chosen.choices) < self.max_operations:
            parameters = plan.lookup_parameters(self.team, self.question)
            if parameters is not None:
                found = await self.call("semantic_search", parameters)
                results.append(_item(None, found))
                if found.envelope is not None:
                    room = self.max_operations - 1 - len(chosen.choices)
                    chosen.choices.extend(plan.resolve(chosen, self.team, self.question, [found.envelope])[:max(room, 0)])
        budget = self.max_operations - self.operations
        for choice in chosen.choices[:max(budget, 0)]:
            results.append(_item(None, await self.call(choice.operation, choice.parameters)))
        if results:
            await self.hand_back(results)
        self.stage("writing_answer")
        answer = await self.step()
        if answer["kind"] == "final":
            return "final"
        if answer["kind"] == "refused":
            return "refused"
        if results or answer["kind"] != "tool_requests":
            raise RunEnded("agent_error")  # a guided run that looked something up is never asked for tools
        # The gateway's fallback (branch 56b): nothing was chosen, the model asks for operations.
        self.fallback = True
        return await self.model(first=answer)

    async def model(self, first: dict | None = None) -> str:
        while True:
            if first is not None:
                answer, first = first, None
            else:
                if self.steps >= self.team.max_steps:
                    raise RunEnded("step_limit_reached")  # agent.yaml max_steps
                self.stage("calling_model")
                answer = await self.step()
            if answer["kind"] == "final":
                return "final"
            if answer["kind"] == "refused":
                return "refused"
            requests = answer["tool_requests"]
            if not requests:
                raise RunEnded("agent_error")
            if any(not self.team.callable(request["operation"]) for request in requests):
                # Outside the contract: never called (the gateway checks this too).
                raise RunEnded("agent_error")
            items = []
            for request in requests:
                tool = request["operation"]
                if tool.endswith(OTHER_REGION) and not self.cross_region:
                    # No leg was opened for this run: the other cell is never asked.
                    items.append(_item(request["request_id"], Outcome(None, "xregion_leg_unknown")))
                    continue
                items.append(_item(request["request_id"], await self.call(tool, request["parameters"])))
            await self.hand_back(items)

    async def drive(self) -> None:
        self.stage("started")
        try:
            outcome = await (self.guided() if self.plan_mode == "guided" else self.model())
        except RunEnded as ended:
            self.emit("error", events.error(self.run_id, ended.code))
            outcome = ended.outcome
        self.emit("done", events.done(self.run_id, outcome, self.steps, self.operations))


def _item(request_id: str | None, outcome: Outcome) -> dict:
    item = {"request_id": request_id, "envelope": outcome.envelope, "error_code": outcome.error_code}
    if outcome.error_reason is not None:
        item["error_reason"] = outcome.error_reason   # plan_invalid: shown to the model (branch 56b)
    return item


async def run(start: dict, emit, *, gateway_transport=None, query_transport=None, mcp_http=None) -> None:
    """Drive one run. `emit` takes each event line (a dict). The transports are for tests."""
    from ifp_common.assertion import AssertionSigner

    team = load_team(start["agent"], start["surface"], start["team_dir"])
    signer = AssertionSigner.from_env()
    gateway = Gateway(start["llm_gateway_url"], signer, start["token"], start["request_id"], gateway_transport)
    query = QueryApi(start["query_url"], team.contract, start["surface"], signer, start["token"],
                     start["request_id"], query_transport, mcp_http)
    try:
        await Run(start, team, gateway, query, emit).drive()
    finally:
        await gateway.aclose()
        await query.aclose()


def main() -> int:
    # stdout is the event channel: keep it for events and send everything else to stderr.
    channel = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    line = sys.stdin.readline()
    sys.stdin.close()

    def emit(item: dict) -> None:
        channel.write(json.dumps(item, separators=(",", ":")) + "\n")
        channel.flush()

    try:
        asyncio.run(run(json.loads(line), emit))
    except Exception as exc:  # noqa: BLE001 - one code, never the content
        # The parent sees the stream end without `done` and ends the run with agent_error.
        sys.stderr.write(json.dumps({"event": "run_process_failed", "exception": type(exc).__name__}) + "\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
