"""The fixed sentence of each refusal code (api/ask-service.md, 5.4: `message` in an `error`
event is a fixed sentence per code from a table in the code; it never holds text from a person,
a model or data). The same sentences are the `message` of the error bodies of this service.
"""

from __future__ import annotations

DEFAULT = "The question could not be answered."

MESSAGES = {
    # access
    "not_entitled": "You are not entitled to this working context.",
    "policy_denied": "The platform's policy does not allow this question here.",
    "not_found": "Nothing was found at this address.",
    # views and builds
    "no_build_for_time_pair": "There is no view for this date yet. One can be built on request.",
    "build_too_stale": "The view of this context is older than its contract allows.",
    "build_unavailable": "There is no live view of this context at the moment.",
    "build_failed": "The view for this date could not be built.",
    "build_not_ready": "The view for this date was not ready in time.",
    "queue_cap_reached": "You have asked for as many views for earlier dates as a day allows.",
    "no_free_slot": "No place is free to build a view for this date at the moment.",
    "row_cap_exceeded": "A view for this date would be larger than the platform allows.",
    "time_pair_not_allowed": "A view for this date is not allowed.",
    # model
    "no_model_permitted": "No language model may receive data from this context.",
    "model_route_not_shown": "The model that would answer is not the one you were shown. Look again and resend.",
    "model_refused": "The language model declined to answer this question.",
    # Branch 39 (api/web.md): the run looked nothing up. no_approved_query_message() adds what
    # the agent can answer.
    "no_approved_query": "This agent has no approved query for this kind of question, so nothing was looked up.",
    "transcript_too_large": "The evidence for this question is more than the model on this route can read at once.",
    # the run
    "run_failed": "The agent could not finish this question.",
    "agent_unavailable": "The agent for this context cannot be reached at the moment.",
    "answer_not_recorded": "The answer could not be recorded, so it is not shown.",
    "run_interrupted": "The service restarted while this question was being answered.",
    "cancelled": "The question was stopped.",
    # operations of the query API (a run that got no evidence at all)
    "live_needs_latest": "Live values can only be read for the latest view.",
    "live_db_unavailable": "Live values cannot be read at the moment.",
    "operation_failed": "The operation the agent called was refused.",
    # this service's own codes
    "conversation_pinned": "A conversation keeps its context, time and agent. Start a new conversation.",
    "turn_in_progress": "The previous question of this conversation is still being answered.",
    "too_many_turns": "You have too many questions in progress. Wait for one to finish.",
    "no_agent_for_context": "No agent has a view of this context at the moment.",
    "turn_finished": "This question has already ended.",
    "turn_not_answered": "Only an answered question can be rated.",
    "xregion_broker_unavailable": "Totals from the other region cannot be added at the moment.",
    "not_implemented": "This part of the service is not built yet.",
    # dependencies
    "audit_unavailable": "The audit trail cannot be written, so nothing may be done.",
    "policy_unavailable": "The policy engine cannot be reached at the moment.",
    "session_state_unavailable": "The state of the session could not be checked.",
    "session_service_unavailable": "The session service cannot be reached at the moment.",
    "registry_api_unavailable": "The build registry cannot be reached at the moment.",
    "llm_gateway_unavailable": "The model gateway cannot be reached at the moment.",
    "query_api_unavailable": "The query service cannot be reached at the moment.",
    "identity_unavailable": "The identity service cannot be reached at the moment.",
    "platform_db_unavailable": "The turn index cannot be used at the moment. Try again later.",
}


def no_approved_query_message(description: str) -> str:
    """The whole sentence of no_approved_query (api/web.md, branch 39), with the agent's own
    description from its compiled contract."""
    can = " ".join(str(description or "").split()).rstrip(".")
    return MESSAGES["no_approved_query"] + (f" It can answer: {can}." if can else "")


def message(code: str) -> str:
    if code in MESSAGES:
        return MESSAGES[code]
    if code.endswith("_unavailable"):
        return "A service this question needs cannot be reached at the moment."
    return DEFAULT
