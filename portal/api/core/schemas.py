"""The shapes of the portal's API (docs/contracts/api/portal.md, 7 and 8), for django-ninja.

Request bodies are strict: an unknown field, a wrong type or a value outside the listed ones is
422 validation_failed (README.md, 4.1). Response shapes document what the portal returns; the
bodies the portal passes through from ask-service are returned as they came (ask-service.md is
the authority for them).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from ninja import Schema
from pydantic import ConfigDict, Field

CONTEXT_ID = r"^[a-z]{2}-[a-z0-9]{1,32}$"
TURN_ID = r"^trn_[0-9a-f]{32}$"
CONVERSATION_ID = r"^cnv_[0-9a-f]{32}$"
DATE = r"^\d{4}-\d{2}-\d{2}$"
TIMESTAMP = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"
AGENTS = ("research", "risk", "client", "trading", "ops")


class Strict(Schema):
    model_config = ConfigDict(extra="forbid", strict=True)


class Open(Schema):
    """A response shape that may carry more fields than listed (passed through from the platform)."""

    model_config = ConfigDict(extra="allow")


# ------------------------------------------------------------------ errors


class ErrorDetail(Schema):
    code: str = Field(description="Stable code in snake_case, for example unauthenticated, csrf_failed, not_entitled.")
    message: str = Field(description="One plain sentence.")
    audit_ref: str | None = Field(description="Id of the audit event of a refusal (evt_...), or null.")


class ErrorBody(Schema):
    error: ErrorDetail


# ------------------------------------------------------------------ shared pieces


class ModelRoute(Open):
    route: Literal["local", "hosted", "none"]
    engine: str | None
    rule: str | None
    hosted_configured: bool


class Route(Open):
    agent: str
    display_name: str
    routed: Literal["automatic", "chosen"]
    reason_code: str
    alternatives: list[Any]
    model_route: ModelRoute


class ContextRef(Open):
    context_id: str
    label: str
    region: str


class TimeLatest(Strict):
    mode: Literal["latest"]


class TimeFixed(Strict):
    mode: Literal["fixed"]
    as_of: str = Field(pattern=DATE, description="YYYY-MM-DD")
    known_at: str = Field(pattern=TIMESTAMP, description="UTC timestamp with seconds and Z")


TimePair = Annotated[TimeLatest | TimeFixed, Field(discriminator="mode")]


class Page(Schema):
    next_cursor: str | None


# ------------------------------------------------------------------ 7.2 sign-in and the person


class SignedOut(Schema):
    signed_out: bool
    redirect_to: str


class MeUser(Schema):
    sub: str
    username: str | None
    display_name: str | None
    job_roles: list[str]


class MeCell(Schema):
    cell: str
    region: str
    url: str
    current: bool


class MeAreas(Schema):
    steward: bool
    oversight: bool


class MeSession(Schema):
    auth_time: str
    idle_expires_at: str
    expires_at: str


class MeCsrf(Schema):
    cookie: str
    header: str


class Me(Schema):
    signed_in: bool
    user: MeUser | None
    cell: str
    region: str
    cells: list[MeCell]
    areas: MeAreas
    session: MeSession | None
    csrf: MeCsrf
    sign_in_url: str


# ------------------------------------------------------------------ 7.3 working contexts


class Wall(Open):
    id: str
    kind: str
    label: str


class ViewState(Open):
    state: Literal["live", "missing"]
    built_at: str | None
    max_age_hours: int


class ContextAgent(Open):
    agent: str
    display_name: str
    description: str
    default: bool
    view: ViewState
    model_route: ModelRoute


class CrossRegionContext(Open):
    cell: str
    context_id: str
    label: str


class Context(Open):
    context_id: str
    label: str
    region: str
    barrier: Literal["none", "mandate", "restricted_list"]
    walls: list[Wall]
    agents: list[ContextAgent]
    automatic_model_routes: list[str]
    cross_region: list[CrossRegionContext]
    last_used: bool = Field(description="Added by the portal: the context used last. True on at most one item.")


class ContextList(Page):
    items: list[Context]


class LastContextBody(Strict):
    context_id: str = Field(pattern=CONTEXT_ID)


class LastContext(Schema):
    context_id: str


class Suggestion(Open):
    id: str
    agent: str
    question: str


class SuggestionList(Page):
    items: list[Suggestion]


# ------------------------------------------------------------------ 7.4 asking


class CrossRegionRequest(Strict):
    cell: Literal["eu", "us"]
    context_id: str = Field(pattern=CONTEXT_ID)


class TurnRequest(Strict):
    question: str = Field(description="1 to PORTAL_QUESTION_MAX_CHARS characters after trimming.")
    context_id: str = Field(pattern=CONTEXT_ID, description="A context id from GET /api/v1/contexts. A request, not a fact.")
    conversation_id: str | None = Field(pattern=CONVERSATION_ID, description="null starts a new conversation.")
    agent: Literal["automatic", "research", "risk", "client", "trading", "ops"]
    time: TimePair
    shown_model_routes: list[Literal["local", "hosted"]] = Field(max_length=2)
    build_if_missing: bool
    cross_region: CrossRegionRequest | None


class TurnCreated(Open):
    turn_id: str
    conversation_id: str
    seq: int
    status: str
    context: ContextRef
    route: Route
    time: dict[str, Any]
    title: str = Field(description="Added by the portal: the conversation's generated title.")
    events_url: str = Field(description="Added by the portal: the address of the event stream.")


class TurnCancelled(Open):
    turn_id: str
    status: str


class FeedbackRequest(Strict):
    rating: Literal[1, -1]
    category: Literal["helpful", "wrong", "stale", "missing_source", "should_not_see"]


class FeedbackState(Schema):
    rating: int
    category: str
    created_at: str


class FeedbackRecorded(Schema):
    turn_id: str
    rating: int
    category: str
    created_at: str


class Turn(Open):
    turn_id: str
    conversation_id: str
    seq: int
    status: str
    content_state: str
    context: ContextRef
    route: Route
    time: dict[str, Any]
    question: str | None
    answer: dict[str, Any] | None
    evidence: list[Any]
    withheld: dict[str, Any] | None
    receipt: dict[str, Any] | None
    refusal: dict[str, Any] | None
    created_at: str
    finished_at: str | None


class TurnRead(Schema):
    turn: Turn = Field(description="The platform's body, passed through.")
    pinned: bool
    feedback: FeedbackState | None


# ------------------------------------------------------------------ 7.5 conversations


class ConversationSummary(Schema):
    conversation_id: str
    title: str
    context_id: str
    agent: str
    time: dict[str, Any]
    turn_count: int
    created_at: str
    last_turn_at: str
    archived: bool


class ConversationList(Page):
    items: list[ConversationSummary]


class TurnPointer(Schema):
    turn_id: str
    seq: int
    status: str
    receipt_ref: str | None
    created_at: str
    pinned: bool


class ConversationObject(Schema):
    conversation_id: str
    title: str
    context_id: str
    agent: str
    time: dict[str, Any]
    created_at: str
    last_turn_at: str
    archived: bool


class ConversationDetail(ConversationObject):
    turns: list[TurnPointer]


class ConversationPatch(Strict):
    archived: bool


# ------------------------------------------------------------------ 7.6 library


class PinItem(Schema):
    turn_id: str
    conversation_id: str
    title: str
    context_id: str
    agent: str
    pinned_at: str


class PinList(Page):
    items: list[PinItem]


class PinState(Schema):
    turn_id: str
    pinned: bool
    pinned_at: str | None
