"""systems-query-<cell>: the query API in mode systems (api/query-api.md, sections 2, 5 and 5.6).

The registered systems reach it through api-door-<cell> only. It runs exactly the sequence of
section 4 that the agents instance runs (app/api.py), with its own profile (app.api.PROFILES):

    identity, audience name, envelope signer   systems-query
    session kind it accepts                    system (403 session_kind_not_allowed otherwise)
    callers                                    sys-* and only the session's holder (check 6 of
                                               tokens.md 3.3: 403 session_holder_mismatch)
    contracts it serves                        those whose caller.kind is "system"
                                               (sys-sample-dashboard); any other: 404 not_found
    readiness                                  keys, generated, session_service, policy, audit,
                                               registry, build_creds (no live_db: no network to it)

What differs from the agents instance, all here:

    GET /v1/keys/envelope                      added: its public envelope key, for a registered
                                               system to verify envelopes (5.6). Assertion of a
                                               sys-* identity; no session
    POST /v1/_platform/restriction_check,      removed: agents instance only (section 5). Such a
    POST /v1/<c>/<o>/other-region              path answers 404 not_found here
"""

from __future__ import annotations

from cryptography.hazmat.primitives import serialization
from fastapi import Depends, FastAPI

from ifp_common import keys
from ifp_common.assertion import Caller
from ifp_common.deps import require_caller
from ifp_common.logging import setup_logging

from app.api import Runtime, create_agents_app

INSTANCE = "systems-query"
SYSTEM_CALLERS = ("sys-*",)
AGENTS_ONLY_PATHS = frozenset({"/v1/_platform/restriction_check", "/v1/{contract}/{operation}/other-region"})


def envelope_key_document(settings) -> dict:
    """The answer of GET /v1/keys/envelope (5.6): the public half of this instance's own
    envelope key, the key every envelope it returns is signed with."""
    private = keys.own_private_key("envelope", settings.ifp_keys_dir)
    pem = private.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo).decode("ascii")
    return {"kid": keys.make_kid(settings.ifp_cell, INSTANCE, "envelope"), "alg": "EdDSA", "public_key_pem": pem}


def create_systems_app(rt: Runtime, *, start_tasks: bool = True) -> FastAPI:
    if rt.settings.query_api_mode != "systems" or rt.settings.ifp_service != INSTANCE:
        raise ValueError("the systems application runs with QUERY_API_MODE=systems and IFP_SERVICE=systems-query")
    app = create_agents_app(rt, start_tasks=start_tasks)
    app.router.routes = [route for route in app.router.routes
                         if getattr(route, "path", None) not in AGENTS_ONLY_PATHS]
    document = envelope_key_document(rt.settings)

    @app.get("/v1/keys/envelope")
    async def envelope_key(caller: Caller = Depends(require_caller(*SYSTEM_CALLERS))) -> dict:
        return dict(document)

    return app


def build_systems_app(settings) -> FastAPI:
    from app.startup import build_runtime

    setup_logging()
    return create_systems_app(build_runtime(settings))
