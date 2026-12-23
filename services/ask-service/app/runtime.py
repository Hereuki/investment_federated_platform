"""What the application holds while it runs: settings, generated files, keys, the database, the
callees, the event buffers and the turns in progress.

The only things kept in memory beyond the database (api/ask-service.md, section 9): the event
buffers of turns, the session tokens of running turns (and, for the life of a turn, the
person's token, so that a session can be renewed during a long build wait), Keycloak's
public keys. Nothing of it is ever written to a log or the database.
"""

from __future__ import annotations

import asyncio
import datetime
from dataclasses import dataclass, field

from ifp_common.audit import AuditClient
from ifp_common.keycloak import KeycloakVerifier
from ifp_common.keys import KeySet
from ifp_common.walls import WallScope

from app.clients import Neighbours
from app.config import Settings
from app.events import EventHub, TurnEvents
from app.generated import AgentContract, Release
from app.routing import Router


@dataclass(repr=False)
class Work:
    """One turn in progress. Held in memory only; never logged (repr is switched off)."""

    turn_id: str
    conversation_id: str
    seq: int
    owner_sub: str  # Keycloak sub
    scope: WallScope
    agent: str
    contract: AgentContract
    question: str
    time: dict
    shown: list[str]
    build_if_missing: bool
    route: dict  # the route object of 5.3
    question_ref: str
    person_token: str
    session_token: str
    sid: str
    run_id: str
    expires_at: datetime.datetime
    question_hash: str
    stream: TurnEvents
    phase: str = "running"  # running, filing, ended
    run_opened: bool = False
    agent_started: bool = False
    plan_mode: str | None = None
    cancel_requested: bool = False  # set by POST /v1/turns/{id}/cancel; a stop of the process is not a cancel
    task: asyncio.Task | None = None


@dataclass
class Runtime:
    settings: Settings
    release: Release
    store: object  # app.store.PgStore, or the stand-in of the unit tests
    neighbours: Neighbours
    audit: AuditClient
    keycloak: KeycloakVerifier
    keyset: KeySet
    question_key: bytes
    hub: EventHub
    router: Router
    work: dict[str, Work] = field(default_factory=dict)
    tasks: list[asyncio.Task] = field(default_factory=list)
    released: bool = False
