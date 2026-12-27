"""POST /v1/system-sessions: a session for a registered system (api/session-service.md, 5.5).

Reached only through api-door-<cell>, which forwards /session/v1/system-sessions to this path.
The route itself (app.api) checks the caller's assertion against the allow-list "sys-*"; this
module does the rest, in this order:

    1  the Keycloak token: every check of tokens.md 2.5, with the registered system clients
       (sys-<system>) as the only allowed clients; a person's token (azp ifp-portal-<cell>)
       is refused here                                            403 keycloak_client_not_allowed
    2  the token carries ifp_system and its client is sys-<ifp_system>
                                                                  403 keycloak_client_not_allowed
    3  the body is exactly {}: the request cannot name a scope, a contract or anything else
                                                                  422 validation_failed
    4  the assertion was signed with the key of sys-<ifp_system>  403 system_key_mismatch
    5  a contract with caller.kind = "system" and caller.system = <ifp_system> exists
                                                                  403 not_entitled
    6  the scope is always <cell>-public, the "no wall" scope (rule 4 of tokens.md 3.2); the
       rest is derived from the system's contract, never taken from the request
    7  opa (ifp/session/allow, kind system), the row and session.opened in one transaction,
       the signed token: app.api.issue, exactly as for every other kind

Refusals of steps 2, 4, 5 and 7 are written as session.refused (best effort) with the actor
system:<ifp_system>; a refusal of step 1 is written by the shared Keycloak check as
call.refused. A system session is never closed by anyone; it ends at expires_at.
"""

from __future__ import annotations

import json

from fastapi import Request
from fastapi.responses import JSONResponse

from ifp_common.assertion import Caller
from ifp_common.errors import IfpError
from ifp_common.keycloak import CLIENT_NOT_ALLOWED_MESSAGE, KeycloakClaims, require_person

from app.opa import session_input
from app.policydata import Contract, Policy

KIND = "system"
SUB_TYPE = "system"
SYSTEM_PREFIX = "sys-"
# tokens.md, 3.2: the audience of a system session token.
AUD_SYSTEM = ["systems-query", "graph-slot", "catalog-api", "audit-service"]
MAX_BODY_BYTES = 1024

KEY_MISMATCH_MESSAGE = "This system signed its call with a key that is not its own."
NOT_ENTITLED_MESSAGE = "This system has no contract in this cell."


def system_contract(policy: Policy, system: str) -> Contract | None:
    """The contract whose caller is this registered system (5.5, rule 3)."""
    found = [contract for contract in policy.contracts.values()
             if contract.caller_kind == KIND and contract.system == system]
    return found[0] if len(found) == 1 else None


def public_scope_id(cell: str) -> str:
    """The cell's "no wall" scope: the only scope a system session can have."""
    return f"{cell}-public"


async def _body_is_empty_object(request: Request) -> bool:
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        return False
    try:
        body = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, ValueError, RecursionError):
        return False
    return body == {} and isinstance(body, dict)


def _system_of(claims: KeycloakClaims, policy: Policy) -> str | None:
    """Step 2: the system the Keycloak token is for, or None when the token is not a registered
    system's client-credentials token (no ifp_system, or a client that is not sys-<ifp_system>)."""
    system = claims.system
    if system is None or claims.azp != f"{SYSTEM_PREFIX}{system}" or claims.azp not in policy.system_clients():
        return None
    return system


async def open_system_session(rt, request: Request, caller: Caller) -> JSONResponse:
    """5.5, steps 1 to 7 of the module docstring. `rt` is app.api.Runtime; the caller's assertion
    has passed checks 1 to 8 (allow-list "sys-*")."""
    from app.api import invalid, issue, no_flags, refused  # app.api imports this module

    policy, settings = rt.policy, rt.settings
    cell = policy.cell

    # 1: the shared Keycloak check, with only the registered system clients allowed.
    claims = await require_person(allowed_azp=policy.system_clients())(request)

    # 2: a registered system's own token.
    system = _system_of(claims, policy)
    scope_id = public_scope_id(cell)
    if system is None:
        actor = f"system:{claims.azp[len(SYSTEM_PREFIX):]}"
        error = IfpError(403, "keycloak_client_not_allowed", CLIENT_NOT_ALLOWED_MESSAGE)
        raise await refused(rt, error, actor=actor, kind=KIND, wall_scope=scope_id, agent=None)
    actor = f"system:{system}"

    # 3: nothing can be asked for: the body is {}.
    if not await _body_is_empty_object(request):
        raise invalid()

    # 4: the assertion was signed with this system's own key.
    if caller.identity != f"{SYSTEM_PREFIX}{system}":
        error = IfpError(403, "system_key_mismatch", KEY_MISMATCH_MESSAGE)
        raise await refused(rt, error, actor=actor, kind=KIND, wall_scope=scope_id, agent=None)

    # 5: the system has a contract.
    contract = system_contract(policy, system)
    scope = policy.scope(scope_id)
    if contract is None or scope is None or scope.walls or scope.all_walls:
        error = IfpError(403, "not_entitled", NOT_ENTITLED_MESSAGE)
        raise await refused(rt, error, actor=actor, kind=KIND, wall_scope=scope_id, agent=None)

    # 6: everything is derived; the scope is the "no wall" scope.
    holder = f"{SYSTEM_PREFIX}{system}"
    token_claims = {
        "region": settings.ifp_region, "aud": list(AUD_SYSTEM), "kind": KIND, "sub": actor, "sub_type": SUB_TYPE,
        "roles": [], "agent": None, "projection": contract.projection, "contract": contract.contract,
        "holder": holder, "wall_scope": scope.id, "walls": scope.token_walls(), "all_walls": False,
        "purpose": contract.purpose, "run": None, "cnv": None, "trn": None, "qh": None,
        "tp": {"mode": "latest"}, "flags": no_flags(),
    }
    opa_input = session_input(
        cell=cell, region=settings.ifp_region, caller=caller.identity, kind=KIND, subject_type=SUB_TYPE,
        subject_id=system, auth_time=None, entitlements={}, wall_scope=scope.id, agent=None,
        contract=contract.contract, purpose=contract.purpose)

    # 7: opa, the row and session.opened, the signed token.
    answer = await issue(rt, request, caller=caller, claims=token_claims, opa_input=opa_input, actor=actor,
                         time_mode="latest")
    return JSONResponse(answer, status_code=201)
