"""The event types of the audit trail: who may write which, and with which credential.

Source: docs/contracts/api/audit-service.md, sections 2, 4.4 and 6. This table is the whole
allow-list of POST /v1/events; a type or a writer that is not here is refused.
"""

from __future__ import annotations

A = "A"  # service assertion only
AS = "A+S"  # service assertion and session token

QUERY_INSTANCES = ("query-api", "steward-query", "systems-query", "xregion-query")

# Every service that may call audit-service at all (topology.yaml, allowed_calls).
CALLERS = (
    "ask-service", "session-service", *QUERY_INSTANCES, "llm-gateway", "oversight-service",
    "registry-api", "catalog-api", "projection-builder", "ingest-batch", "tick-ingest",
)

# Written only by audit-service itself, as the result of its own paths.
OWN_TYPES = ("answer.filed", "erasure.done", "anchor.written")

_EVERY = {caller: A for caller in CALLERS}

WRITERS: dict[str, dict[str, str]] = {
    "release.loaded": dict(_EVERY),
    "call.refused": dict(_EVERY),
    "question.received": {"ask-service": AS},
    "session.opened": {"session-service": A},
    "session.refused": {"session-service": A},
    "session.closed": {"session-service": A},
    "run.opened": {"llm-gateway": AS},
    "run.closed": {"llm-gateway": A},
    "model.call.opened": {"llm-gateway": AS},
    "model.call.closed": {"llm-gateway": A},
    "query.opened": {instance: AS for instance in QUERY_INSTANCES},
    "query.closed": {instance: A for instance in QUERY_INSTANCES},
    "answer.reopened": {"ask-service": AS},
    "feedback.recorded": {"ask-service": A},
    "build.requested": {"registry-api": A, "query-api": AS},
    "build.started": {"projection-builder": A},
    "build.published": {"projection-builder": A},
    "build.switched": {"registry-api": A},
    "build.failed": {"projection-builder": A},
    "build.retired": {"projection-builder": A},
    "ingest.batch.opened": {"ingest-batch": A},
    "ingest.batch.closed": {"ingest-batch": A},
    "tick.window": {"tick-ingest": A},
    "approval.requested": {"session-service": A},
    "approval.decided": {"session-service": A},
    "approval.refused": {"session-service": A},
    "restriction.added": {"registry-api": A},
    "restriction.removed": {"registry-api": A},
    "answer.filed": {},
    "erasure.done": {},
    "anchor.written": {},
}

# closed type -> its opened type (4.4)
OPENED_OF = {
    "session.closed": "session.opened",
    "run.closed": "run.opened",
    "model.call.closed": "model.call.opened",
    "query.closed": "query.opened",
    "ingest.batch.closed": "ingest.batch.opened",
}
OPENED_TYPES = tuple(OPENED_OF.values())
CLOSED_OF = {opened: closed for closed, opened in OPENED_OF.items()}

# The service actors another service may name, where the contracts say the actor of the event
# is the service that asked (without a session token a service otherwise names only itself):
# registry-api writes build.requested for the requesting service (api/registry-api.md 5.6, 6);
# session-service writes the session events of a build-test session with actor
# service:projection-builder (api/session-service.md, section 7).
SERVICE_ACTORS = {
    ("registry-api", "build.requested"): ("service:first-builds", "service:projection-builder"),
    ("session-service", "session.opened"): ("service:projection-builder",),
    ("session-service", "session.refused"): ("service:projection-builder",),
}

# Ids a closed event may add when its opened event had none (4.4).
MAY_BE_ADDED_ON_CLOSE = ("build_id", "operation", "decision_id")

# Event types only an oversight session may look up (5.5).
OVERSIGHT_PREFIXES = ("restriction.", "approval.")

ID_KEYS = ("actor", "session_id", "run_id", "turn_id", "conversation_id", "wall_scope", "build_id",
           "operation", "decision_id")

PAYLOAD_KINDS = ("question", "answer", "prompt", "response", "envelope", "parameters", "history")


def is_known(event_type: object) -> bool:
    return isinstance(event_type, str) and event_type in WRITERS


def credential(event_type: str, caller: str) -> str | None:
    """A or AS when `caller` may write `event_type` through POST /v1/events; None when not."""
    return WRITERS.get(event_type, {}).get(caller)


def needs_oversight(event_type: str) -> bool:
    return event_type.startswith(OVERSIGHT_PREFIXES)
