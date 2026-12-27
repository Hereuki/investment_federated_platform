"""Step 13 on a Neo4j slot (api/query-api.md 4, 4.3; api/neo4j-supervisor.md, slot mode), and what
its answer means. From branch 45.

    POST http://neo4j-slot-<nn>-<cell>:8000/v1/run
    X-IFP-Assertion: audience neo4j-slot-<nn> (the build's slot_identity)
    Authorization: Bearer <session token>
    {"template_id": "<contract>/<operation>", "build_id": "b_...", "parameters": {...},
     "deny": [...] (traversal and algorithm only), "timeout_seconds": 20}

No Cypher and no Neo4j password ever leave this service: the supervisor runs only the compiled
Cypher baked into its release, by template id, and binds the platform values ($_build_id ...)
itself. `deny` (the expanded deny list) is sent for the kinds traversal and algorithm only,
inside this call; it is never logged or stored here.

200 body: {"columns": [...], "rows": [[...]], "completion": {...} | null, "engine": {...},
"generation": n, "ended_confirmed": true}. Values are strings, integers (a decimal as its scaled
integer), booleans, null and lists of these.

The transaction's end is confirmed by a 200 with ended_confirmed true, or by any error answer of
the run; the algorithm lock is released only then (app/algolock.py). No answer within
timeout_seconds + 5 (the slot's margin) + 10 (RUN_CONFIRM_SECONDS) + 5 seconds: 503
build_unavailable, unconfirmed (api/query-api.md 4.4, point 4).

The supervisor's refusals as the codes of this service (step 13): 504 query_timeout (a look-up),
409 operation_budget_spent (an algorithm, or a bounded traversal, over its budget), 413
algorithm_too_large, the slot's 409 build_identity_mismatch passed on; 503 build_unavailable for
502 neo4j_error, 503 slot_idle, slot_loading, slot_not_ready, run_unconfirmed, 404
template_not_found, 422 cypher_not_accepted, 413 result_too_large and a slot that cannot be
reached. Anything else (a refused credential, 422 validation_failed) is a defect here: 500.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx

from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient
from ifp_common.logging import log_event
from ifp_common.templates import ID_BASE, restore

from app import clients

BUDGET_SPENT_MESSAGE = "The operation needed more time than its budget allows, so no partial result is given."
TOO_LARGE_MESSAGE = "The subgraph this operation would work on is larger than allowed."
# api/query-api.md 4.4: the slot's margin (5 s) + RUN_CONFIRM_SECONDS (10 s) + 5 s.
CONFIRM_EXTRA_SECONDS = 20
GENERATION_HEADER = "X-IFP-Slot-Generation"
_BUILD_UNAVAILABLE = {"neo4j_error", "slot_idle", "slot_loading", "slot_not_ready", "slot_failed", "run_unconfirmed",
                      "template_not_found", "cypher_not_accepted", "result_too_large"}


def slot_identity(build: dict) -> str:
    return build.get("slot_identity") or f"neo4j-slot-{build['slot_no']:02d}"


@dataclass
class GraphAnswer:
    columns: list[str]
    rows: list[list]
    completion: dict | None = None
    engine: dict = field(default_factory=dict)
    generation: int | None = None
    ended: bool = True
    plan: dict | None = None      # POST /v1/plan only: {sha256, cypher_sha256, cypher} (branch 56b)


PLAN_INVALID_MESSAGE = "The query plan is not valid for this contract."


class GraphCallFailed(IfpError):
    """A refusal of the supervisor, with `ended`: whether its answer confirmed the end of the
    transaction (every error answer does; no answer does not)."""

    def __init__(self, status: int, code: str, message: str, ended: bool):
        super().__init__(status, code, message)
        self.ended = ended


class GraphSlots:
    """POST /v1/run at the build's Neo4j slot. The assertion's audience is the slot's identity
    (neo4j-slot-NN); the session token goes along (its aud holds graph-slot)."""

    def __init__(self, url_template: str, transport: httpx.AsyncBaseTransport | None = None):
        self.url_template = url_template
        self.transport = transport
        self.clients: dict[tuple, ServiceClient] = {}

    def client(self, slot_no: int, identity: str, timeout: float) -> ServiceClient:
        key = (identity, timeout)
        if key not in self.clients:
            url = self.url_template.replace("{nn}", f"{slot_no:02d}")
            self.clients[key] = ServiceClient(identity, url, timeout=timeout, transport=self.transport)
        return self.clients[key]

    async def run(self, build: dict, session_token: str, template_id: str, parameters: dict,
                  timeout_seconds: int, deny: list[str] | None = None, plan: dict | None = None) -> GraphAnswer:
        """POST /v1/run; with `plan`, POST /v1/plan (docs/contracts/query-plans.md): the plan as
        data, compiled by the supervisor; `deny` is always sent with a plan."""
        timeout_seconds = max(1, int(timeout_seconds))
        identity = slot_identity(build)
        client = self.client(build["slot_no"], identity, timeout_seconds + CONFIRM_EXTRA_SECONDS)
        if plan is not None:
            path = "/v1/plan"
            body = {"plan": plan, "build_id": build["build_id"], "deny": list(deny or []),
                    "timeout_seconds": timeout_seconds}
        else:
            path = "/v1/run"
            body = {"template_id": template_id, "build_id": build["build_id"], "parameters": parameters,
                    "timeout_seconds": timeout_seconds}
            if deny is not None:
                body["deny"] = deny
        started = time.monotonic()
        try:
            response = await client.request("POST", path, json=body, bearer=session_token)
        except IfpError:
            # No answer: nothing confirms that the transaction ended.
            log_event("slot_unreachable", "warning", ids={"build_id": build["build_id"]}, slot=identity,
                      waited=int(time.monotonic() - started))
            raise GraphCallFailed(503, "build_unavailable", clients.BUILD_UNAVAILABLE_MESSAGE, ended=False) from None
        finally:
            del body
        if response.status_code == 200:
            try:
                answer = parse_answer(response.json(), response.headers.get(GENERATION_HEADER))
                if plan is not None:
                    answer.plan = parse_plan(response.json())
                return answer
            except (ValueError, TypeError, KeyError):
                log_event("slot_answer_invalid", "error", ids={"build_id": build["build_id"]}, slot=identity)
                raise GraphCallFailed(503, "build_unavailable", clients.BUILD_UNAVAILABLE_MESSAGE, ended=False) from None
        code = clients._error_code(response)
        log_event("slot_refused", "warning", ids={"build_id": build["build_id"]}, slot=identity,
                  status=response.status_code, code=code)
        if plan is not None and code in ("plan_invalid", "plan_not_compiled"):
            # The query API checked the plan first: the supervisor's own check refusing it means the
            # two disagree (a defect), and plan_not_compiled is never expected (query-plans.md 9).
            raise GraphCallFailed(422, code, PLAN_INVALID_MESSAGE, True)
        if code == "operation_budget_spent":
            raise GraphCallFailed(409, "operation_budget_spent", BUDGET_SPENT_MESSAGE, True)
        if code == "algorithm_too_large":
            raise GraphCallFailed(413, "algorithm_too_large", TOO_LARGE_MESSAGE, True)
        if code == "query_timeout" or (response.status_code == 504 and code is None):
            raise GraphCallFailed(504, "query_timeout", clients.TIMEOUT_MESSAGE, True)
        if code in ("build_identity_mismatch", "slot_assignment_mismatch"):
            raise GraphCallFailed(409, "build_identity_mismatch", clients.IDENTITY_MESSAGE, True)
        if code == "session_expired":
            raise GraphCallFailed(401, "session_expired", clients.SESSION_EXPIRED_MESSAGE, True)
        if code in _BUILD_UNAVAILABLE or response.status_code in (502, 503):
            # run_unconfirmed: the supervisor stopped Neo4j itself, so nothing runs any more
            raise GraphCallFailed(503, "build_unavailable", clients.BUILD_UNAVAILABLE_MESSAGE, True)
        raise GraphCallFailed(500, "internal_error", "An internal error occurred.", True)

    async def aclose(self) -> None:
        for client in self.clients.values():
            await client.aclose()


def parse_answer(document, generation_header: str | None = None) -> GraphAnswer:
    if not isinstance(document, dict) or document.get("ended_confirmed") is not True:
        raise ValueError("ended_confirmed")
    columns, rows = document["columns"], document["rows"]
    if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns) or not isinstance(rows, list):
        raise ValueError("columns")
    completion = document.get("completion")
    if completion is not None:
        if not isinstance(completion, dict) or completion.get("state") not in ("complete", "stopped") \
                or completion.get("reason") not in (None, "budget", "node_cap") \
                or isinstance(completion.get("steps_reached"), bool) or not isinstance(completion.get("steps_reached"), int):
            raise ValueError("completion")
        if (completion["state"] == "stopped") != (completion["reason"] is not None):
            raise ValueError("completion")
        completion = {"state": completion["state"], "reason": completion["reason"],
                      "steps_reached": completion["steps_reached"]}
    engine = document.get("engine")
    if not isinstance(engine, dict) or engine.get("name") != "neo4j" or not isinstance(engine.get("version"), str):
        raise ValueError("engine")
    engine = {"name": "neo4j", "version": engine["version"], "gds": engine.get("gds"), "slot": engine.get("slot"),
              "seed": engine.get("seed")}
    if engine["seed"] is not None and (isinstance(engine["seed"], bool) or not isinstance(engine["seed"], int)):
        raise ValueError("seed")
    generation = document.get("generation")
    return GraphAnswer(columns=columns, rows=rows, completion=completion, engine=engine,
                       generation=generation if isinstance(generation, int) else None, ended=True)


def parse_plan(document) -> dict:
    """The plan block of a /v1/plan answer: the two hashes and the compiled text."""
    plan = document.get("plan") if isinstance(document, dict) else None
    if not isinstance(plan, dict) or not all(isinstance(plan.get(k), str) for k in ("sha256", "cypher_sha256", "cypher")):
        raise ValueError("plan")
    if not plan["sha256"].startswith("sha256:") or not plan["cypher_sha256"].startswith("sha256:"):
        raise ValueError("plan")
    return {"sha256": plan["sha256"], "cypher_sha256": plan["cypher_sha256"], "cypher": plan["cypher"]}


# ------------------------------------------------------------------ the rows as bindings


def _snake(term: str | None) -> str | None:
    if not term:
        return None
    import re

    name = term.split(":", 1)[-1]
    return name if name.islower() else re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _address(value: str, cls: str | None) -> dict:
    if value.startswith(ID_BASE):
        return {"type": "uri", "value": value}
    snake = _snake(cls)
    return {"type": "uri", "value": f"{ID_BASE}{snake}/{value}" if snake else value}


def _literal(value) -> dict | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return {"type": "literal", "value": "true" if value else "false"}
    if isinstance(value, list):
        return {"type": "literal", "value": " ".join(str(item) for item in value)}
    if isinstance(value, dict):
        raise ValueError("a value of a Neo4j slot is not an object")
    return {"type": "literal", "value": str(value)}


def bindings_of_rows(template: dict, columns: list[str], rows: list[list]) -> tuple[list[dict], list]:
    """The supervisor's rows in the binding form app.shaping reads (variable -> {"type",
    "value"}), so that every answer gives its facts through the same code. Decimals are restored
    first (ifp_common.templates.restore: from the scaled integer, written at the column's scale);
    an entity column (and the subject) becomes an address of its class; every other value a
    literal. Also returns, per row, the `_prov_walls` list (null when the row has none).
    Raises ValueError for a value that went through another form."""
    restored = restore(template, columns, rows)
    result = template["result"]
    by_var = {column["var"]: column for column in result["columns"]}
    subject = result.get("subject") or {}
    out, walls = [], []
    for row in restored:
        binding: dict = {}
        for var, value in row.items():
            if var == "_prov_walls":
                continue
            if value is None:
                continue
            column = by_var.get(var)
            is_entity = (column is not None and column.get("type") == "entity") or (
                column is None and var == subject.get("var"))
            if is_entity:
                if not isinstance(value, str):
                    raise ValueError("an entity is given by its id")
                cls = (column or {}).get("class") or (subject.get("class") if var == subject.get("var") else None)
                binding[var] = _address(value, cls)
            else:
                binding[var] = _literal(value)
        out.append(binding)
        row_walls = row.get("_prov_walls")
        if row_walls is not None and (not isinstance(row_walls, list) or not all(isinstance(w, str) for w in row_walls)):
            raise ValueError("_prov_walls is a list of walls")
        walls.append(sorted(set(row_walls)) if row_walls is not None else None)
    return out, walls
