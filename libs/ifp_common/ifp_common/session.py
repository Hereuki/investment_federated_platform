"""Session tokens and approval tokens (tokens.md, sections 3, 5.3 and 8.8).

A session token is the platform's permission for one run: one person or system, one caller,
ONE wall scope, one region, one purpose. Only session-service signs it; every service that
accepts it checks it with verify_session_token().

    sign_session_token(claims)                          session-service only
    verify_session_token(token, audience, keyset, caller)   checks 1 to 6 of section 3.3
    require_open(claims, session_client)                check 7
    require_session("query-api", check_open=True)       all of it, as a FastAPI dependency
    sign_approval_token(claims) / verify_approval_token(token, audience, keyset)

"Never two wall scopes in one token" is kept on both sides. The maker looks the scope up by
its id in the generated policy data and writes the walls of exactly that scope. The checker
refuses a token whose "wall_scope" is not one single scope id of its cell, whoever signed
it, and a token whose "walls" are not exactly the walls registered for that one scope.

Both sides read the registered scopes from the policy data of their image
(ifp_common.walls.default_scopes) unless they are given some. A checker whose image holds
no policy data must say so with scopes=NOT_HELD; then, and only then, the walls of a token
are not compared with the registered scope. Without policy data and without that word,
every token is refused.

This module does not load FastAPI; require_session() loads it when it is called.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from ifp_common import _jws, hashes, ids, keys
from ifp_common.assertion import Caller
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet
from ifp_common.walls import NOT_HELD, REGION_OF_CELL, UnknownWallScope, WallScopes, default_scopes, visible

SESSION_TYP = "ifp-session+jwt"
APPROVAL_TYP = "ifp-approval+jwt"
ISSUER = "session-service"
LEEWAY_SECONDS = 5
MAX_LIFETIME_SECONDS = 600
MAX_LIFETIME_BUILD_TEST_SECONDS = 900
APPROVAL_LIFETIME_SECONDS = 120
MAX_SESSION_TOKEN_CHARS = 8192
# The session audience every slot shares (tokens.md 3.2): session-service writes "graph-slot".
# The earlier name "ontop-slot" is accepted by a slot supervisor for one token lifetime after
# its own start (900 s, the longest lifetime, that of build_test), then refused:
# slot_audience_check below. No setting holds a date.
SLOT_SESSION_AUDIENCE = "graph-slot"
FORMER_SLOT_SESSION_AUDIENCE = "ontop-slot"
FORMER_SLOT_AUDIENCE_WINDOW_SECONDS = MAX_LIFETIME_BUILD_TEST_SECONDS
SLOT_SESSION_AUDIENCES = (FORMER_SLOT_SESSION_AUDIENCE, SLOT_SESSION_AUDIENCE)

KINDS = ("agent", "steward", "system", "build_test", "xregion")
SUB_TYPE_OF_KIND = {"agent": "person", "steward": "person", "xregion": "person",
                    "system": "system", "build_test": "service"}
APPROVAL_AUDIENCE_OF_KIND = {"restriction_add": "registry-api", "restriction_remove": "registry-api",
                             "erasure": "audit-service"}
APPROVAL_REASON_CODES = ("inside_information", "client_instruction", "regulatory_request",
                         "data_subject_request", "investigation", "correction")

_SESSION_CLAIMS = frozenset({
    "iss", "cell", "region", "aud", "sid", "jti", "kind", "sub", "sub_type", "roles", "agent",
    "projection", "contract", "holder", "wall_scope", "walls", "all_walls", "purpose", "run",
    "cnv", "trn", "qh", "tp", "flags", "pdi", "iat", "nbf", "exp",
})
_FLAGS = frozenset({"steward", "oversight", "aggregate_only", "all_walls_basis", "approval_id",
                    "all_walls_exp"})
_APPROVAL_CLAIMS = frozenset({"iss", "cell", "aud", "apr", "jti", "kind", "requested_by",
                              "approved_by", "target", "reason_code", "iat", "exp"})
_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_WALL_SCOPE = re.compile(r"^(eu|us)-[a-z0-9_]{1,40}$")
_QH = re.compile(r"^[A-Za-z0-9_-]{43}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

MISSING_MESSAGE = "This call needs a session."
INVALID_MESSAGE = "The session could not be verified."
EXPIRED_MESSAGE = "The session has expired or is not valid yet. Ask the question again."
CELL_MESSAGE = "This credential belongs to the other cell."
AUDIENCE_MESSAGE = "The session was not issued for this service."
HOLDER_MESSAGE = "The session does not belong to the caller that presents it."
CLOSED_MESSAGE = "This session has been closed. Ask the question again."
STATE_UNAVAILABLE_MESSAGE = "The state of the session could not be checked."
APPROVAL_INVALID_MESSAGE = "The approval could not be verified."

question_hash = hashes.question_hash  # tokens.md, 8.8, lists it in this module


@dataclass(frozen=True)
class SessionClaims:
    """The checked claims of a session token (tokens.md, 3.1)."""

    sid: str
    kind: str
    sub: str
    sub_type: str
    roles: list[str]
    agent: str | None
    projection: str | None
    contract: str
    holder: str | None
    wall_scope: str
    walls: list[str]
    all_walls: bool
    region: str
    cell: str
    purpose: str
    run: str | None
    cnv: str | None
    trn: str | None
    qh: str | None
    tp: dict
    flags: dict
    pdi: str
    iat: int
    exp: int
    aud: list[str]
    raw: dict

    def sees(self, row_walls) -> bool:
        """True if a row behind `row_walls` is visible in this session: every wall of the row
        is in the session's one wall scope (ifp_common.walls.visible)."""
        return visible(row_walls, self.walls, all_walls=self.all_walls)


class _Bad(Exception):
    """A claim set that breaks a rule. The text says which; it holds no claim value."""


def _own(name: str) -> str:
    value = (os.environ.get(name) or "").strip()
    if not value:
        raise RuntimeError(f"{name} is not set; every service has it (ifp_common.settings)")
    return value


def _text(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _text_or_none(value: object) -> bool:
    return value is None or _text(value)


def _id_or_none(value: object, prefix: str) -> bool:
    return value is None or ids.is_id(value, prefix)


def _text_list(value: object) -> bool:
    return isinstance(value, list) and all(_text(item) for item in value) and len(set(value)) == len(value)


def _check_time_pair(tp: object) -> None:
    if not isinstance(tp, dict):
        raise _Bad("tp is an object")
    if tp == {"mode": "latest"}:
        return
    if set(tp) != {"mode", "as_of", "known_at"} or tp["mode"] != "fixed":
        raise _Bad('tp is {"mode": "latest"} or {"mode": "fixed", "as_of", "known_at"}')
    if not (isinstance(tp["as_of"], str) and _DATE.fullmatch(tp["as_of"])):
        raise _Bad("tp.as_of is a date")
    if not (isinstance(tp["known_at"], str) and _TIMESTAMP.fullmatch(tp["known_at"])):
        raise _Bad("tp.known_at is a timestamp")


def _check_session_claims(claims: dict) -> None:
    """The rules a session token keeps whoever made it (tokens.md, 3.1 and 3.2)."""
    if set(claims) != _SESSION_CLAIMS:
        raise _Bad("the claims are not exactly those of tokens.md, 3.1")
    if claims["iss"] != ISSUER:
        raise _Bad("iss is session-service")
    cell = claims["cell"]
    if cell not in REGION_OF_CELL:
        raise _Bad("cell is eu or us")
    if claims["region"] != REGION_OF_CELL[cell]:
        raise _Bad("region belongs to the cell")
    aud = claims["aud"]
    if not _text_list(aud) or not aud or not all(_NAME.fullmatch(name) for name in aud):
        raise _Bad("aud is a list of audience names")
    if not ids.is_id(claims["sid"], "ses") or claims["jti"] != claims["sid"]:
        raise _Bad("sid is ses_ + 32 hex and jti equals it")
    kind = claims["kind"]
    if kind not in KINDS:
        raise _Bad("kind is not known")
    sub, sub_type = claims["sub"], claims["sub_type"]
    if sub_type != SUB_TYPE_OF_KIND[kind]:
        raise _Bad("sub_type does not fit the kind")
    if not _text(sub) or not sub.startswith(sub_type + ":") or len(sub) <= len(sub_type) + 1:
        raise _Bad("sub is <sub_type>:<id>")
    if not _text_list(claims["roles"]):
        raise _Bad("roles is a list of texts")
    for name in ("agent", "projection"):
        if not _text_or_none(claims[name]):
            raise _Bad(f"{name} is a text or null")
    if not _text(claims["contract"]) or not _text(claims["purpose"]) or not _text(claims["pdi"]):
        raise _Bad("contract, purpose and pdi are texts")

    holder = claims["holder"]
    if kind == "agent":
        if not (_text(holder) and _NAME.fullmatch(holder) and holder.startswith("agent-")):
            raise _Bad("an agent session names the agent container as holder")
    elif kind == "system":
        if not (_text(holder) and _NAME.fullmatch(holder) and holder.startswith("sys-")):
            raise _Bad("a system session names the system as holder")
    elif holder is not None:
        raise _Bad("this kind of session has no holder")

    # ONE wall scope: a single scope id of this cell, never a list and never two ids in one text.
    wall_scope = claims["wall_scope"]
    if not isinstance(wall_scope, str) or not _WALL_SCOPE.fullmatch(wall_scope):
        raise _Bad("wall_scope is exactly one wall scope id")
    if not wall_scope.startswith(cell + "-"):
        raise _Bad("the wall scope belongs to another cell")
    walls = claims["walls"]
    if not _text_list(walls) or walls != sorted(walls):
        raise _Bad("walls is a sorted list of wall ids without repeats")

    flags = claims["flags"]
    if not isinstance(flags, dict) or set(flags) != _FLAGS:
        raise _Bad("flags has exactly the six fields of tokens.md, 3.1")
    for name in ("steward", "oversight", "aggregate_only"):
        if not isinstance(flags[name], bool):
            raise _Bad(f"flags.{name} is true or false")
    if flags["all_walls_basis"] not in (None, "approval", "compliance_role"):
        raise _Bad("flags.all_walls_basis is null, approval or compliance_role")
    if not _id_or_none(flags["approval_id"], "apr"):
        raise _Bad("flags.approval_id is null or apr_ + 32 hex")
    if not (flags["all_walls_exp"] is None or _jws.is_int(flags["all_walls_exp"])):
        raise _Bad("flags.all_walls_exp is null or a whole number")
    if flags["steward"] != (kind == "steward"):
        raise _Bad("flags.steward is true exactly in a steward session")
    if flags["oversight"] and kind != "steward":
        raise _Bad("flags.oversight is only for a steward session")
    if kind == "xregion" and not flags["aggregate_only"]:
        raise _Bad("a cross-region session is aggregate-only")

    for name in ("iat", "nbf", "exp"):
        if not _jws.is_int(claims[name]):
            raise _Bad(f"{name} is a whole number")
    limit = MAX_LIFETIME_BUILD_TEST_SECONDS if kind == "build_test" else MAX_LIFETIME_SECONDS
    if not 0 < claims["exp"] - claims["iat"] <= limit:
        raise _Bad("the lifetime is longer than this kind of session may have")
    if not claims["iat"] <= claims["nbf"] < claims["exp"]:
        raise _Bad("nbf lies between iat and exp")
    if flags["all_walls_exp"] is not None and claims["exp"] > flags["all_walls_exp"]:
        raise _Bad("exp is later than flags.all_walls_exp")

    all_walls = claims["all_walls"]
    if not isinstance(all_walls, bool):
        raise _Bad("all_walls is true or false")
    if all_walls != (wall_scope == f"{cell}-all"):
        raise _Bad("all_walls is true exactly for the scope <cell>-all")
    if all_walls:
        if walls != [] or kind != "steward":
            raise _Bad("an all-walls session is a steward session with an empty walls list")
        if flags["all_walls_basis"] is None or flags["all_walls_exp"] is None:
            raise _Bad("an all-walls session names its basis and its end")
        if flags["all_walls_basis"] == "approval" and flags["approval_id"] is None:
            raise _Bad("an approved all-walls session names its approval")
    if kind == "system" and (wall_scope != f"{cell}-public" or walls != []):
        raise _Bad("a system session has the no-wall scope")

    for name, prefix in (("run", "run"), ("cnv", "cnv"), ("trn", "trn")):
        if not _id_or_none(claims[name], prefix):
            raise _Bad(f"{name} is null or {prefix}_ + 32 hex")
    if not (claims["qh"] is None or (isinstance(claims["qh"], str) and _QH.fullmatch(claims["qh"]))):
        raise _Bad("qh is null or a keyed hash")
    _check_time_pair(claims["tp"])


def _check_against_scopes(claims: dict, scopes: WallScopes) -> None:
    """The token's one scope exists, and its cell, region and walls are that scope's."""
    try:
        scope = scopes.get(claims["wall_scope"])
    except UnknownWallScope:
        raise _Bad("the wall scope is not registered") from None
    if scope.cell != claims["cell"] or scope.region != claims["region"]:
        raise _Bad("the wall scope belongs to another cell or region")
    if scope.all_walls != claims["all_walls"] or scope.token_walls() != claims["walls"]:
        raise _Bad("walls are not exactly the walls of the one named scope")


def _registry(scopes: object, *, may_be_absent: bool) -> WallScopes | None:
    """The registered scopes to check against: the given ones, or those of the image.
    None only for the explicit NOT_HELD of a checker."""
    if scopes is None:
        return default_scopes()
    if scopes is NOT_HELD and may_be_absent:
        return None
    if not isinstance(scopes, WallScopes):
        raise TypeError("scopes is a WallScopes (ifp_common.walls)")
    return scopes


# ------------------------------------------------------------------ session-service: sign


def sign_session_token(claims: dict, *, scopes: WallScopes | None = None) -> str:
    """session-service only. Signs a session token with own/session.key.

    Fills iss, cell (IFP_CELL), jti (= sid) and the header (typ, kid). If "walls" or
    "all_walls" are left out they are filled from the one named scope. Everything else of
    tokens.md, 3.1, must be given.

    `scopes` are the registered wall scopes (default: the generated policy data of the
    image; PolicyDataError if the image holds none). The scope is looked up by its id; walls
    that are not exactly the walls of that one scope are refused. Raises ValueError when the
    claims break a rule: such a token is never built.
    """
    if not isinstance(claims, dict):
        raise ValueError("claims is an object")
    cell = _own("IFP_CELL")
    if cell not in REGION_OF_CELL:
        raise ValueError("a session token is issued in cell eu or us")
    registry = _registry(scopes, may_be_absent=False)
    full = dict(claims)
    for name, value in (("iss", ISSUER), ("cell", cell), ("jti", full.get("sid"))):
        if name in full and full[name] != value:
            raise ValueError(f"a session token cannot be built: {name} is not what the issuer sets")
        full[name] = value
    wall_scope = full.get("wall_scope")
    if not isinstance(wall_scope, str) or not _WALL_SCOPE.fullmatch(wall_scope):
        raise ValueError("a session token cannot be built: wall_scope is exactly one wall scope id")
    try:
        scope = registry.get(wall_scope)
    except UnknownWallScope:
        raise ValueError("a session token cannot be built: the wall scope is not registered") from None
    full.setdefault("walls", scope.token_walls())
    full.setdefault("all_walls", scope.all_walls)
    try:
        _check_session_claims(full)
        _check_against_scopes(full, registry)
    except _Bad as exc:
        raise ValueError(f"a session token cannot be built: {exc}") from None
    kid = keys.make_kid(cell, ISSUER, "session")
    return _jws.encode(SESSION_TYP, kid, full, keys.own_private_key("session"))


# ------------------------------------------------------------------ everyone else: verify


def _session_key_claims(token: object, typ: str, keyset: KeySet, max_chars: int) -> dict | IfpError:
    """Steps shared by session and approval tokens: form, type, key, signature. Returns the
    claims, or the wrong_cell error; raises _Bad for everything else."""
    try:
        parts = _jws.split(token, max_chars)
    except _jws.TokenFormatError as exc:
        raise _Bad(str(exc)) from None
    header = parts[0]
    if header["typ"] != typ:
        raise _Bad("the token type is wrong")
    kid = keys.parse_kid(header["kid"])
    if kid is None or kid[2] != "session" or kid[1] != ISSUER:
        raise _Bad("the key is not the session key")
    if kid[0] != keyset.cell:
        # Signed with the other cell's session key, which is not held here (README, "choices").
        return IfpError(403, "wrong_cell", CELL_MESSAGE)
    found = keyset.find(header["kid"])
    if found is None or found[0].use != "session" or found[0].identity != ISSUER:
        raise _Bad("the session key is not known")
    try:
        return _jws.verify(parts, found[1])
    except _jws.TokenFormatError as exc:
        raise _Bad(str(exc)) from None


def verify_session_token(
    token: str | None,
    audience: str,
    keyset: KeySet,
    caller: Caller | None = None,
    *,
    cell: str | None = None,
    scopes: object = None,
) -> SessionClaims:
    """Checks 1 to 6 of tokens.md, section 3.3, in that order. Returns the claims.

    `audience` is the verifier's audience name (its identity; "graph-slot" for every slot), or
    a tuple of names: SLOT_SESSION_AUDIENCES, which a slot supervisor passes so that a token of
    the former name reaches slot_audience_check (the window of one token lifetime).
    `caller` is the checked assertion of the same request: check 6 needs it. `cell` defaults
    to IFP_CELL. Raises IfpError with the code of the first check that fails.

    `scopes` are the registered wall scopes (a WallScopes; default: the policy data of the
    image). The token's one scope must be registered, and its walls must be exactly the
    walls of that scope: 401 session_invalid otherwise. If the image holds no policy data,
    nothing is accepted (PolicyDataError, a 500) unless the service passes
    scopes=ifp_common.walls.NOT_HELD; the walls are then taken as the token states them.
    """
    own_cell = cell or _own("IFP_CELL")
    registry = _registry(scopes, may_be_absent=True)

    # 1: present
    if token is None or token == "":
        raise IfpError(401, "session_missing", MISSING_MESSAGE)

    # 2: signature, type, issuer - and a well-formed claim set with ONE wall scope
    try:
        claims = _session_key_claims(token, SESSION_TYP, keyset, MAX_SESSION_TOKEN_CHARS)
        if isinstance(claims, IfpError):
            raise claims
        _check_session_claims(claims)
        if registry is not None:
            _check_against_scopes(claims, registry)
    except _Bad:
        raise IfpError(401, "session_invalid", INVALID_MESSAGE) from None

    # 3: nbf and exp, leeway 5 seconds
    now = _jws.now_seconds()
    if claims["nbf"] > now + LEEWAY_SECONDS or now > claims["exp"] + LEEWAY_SECONDS:
        raise IfpError(401, "session_expired", EXPIRED_MESSAGE)

    # 4: this cell
    if claims["cell"] != own_cell or keyset.cell != own_cell:
        raise IfpError(403, "wrong_cell", CELL_MESSAGE)

    # 5: issued for this service (one of the accepted names, while an audience is renamed)
    accepted = (audience,) if isinstance(audience, str) else tuple(audience) if isinstance(
        audience, (tuple, frozenset)) else ()
    if not accepted or not all(isinstance(name, str) and name for name in accepted) \
            or not any(name in claims["aud"] for name in accepted):
        raise IfpError(403, "session_wrong_audience", AUDIENCE_MESSAGE)

    # 6: an untrusted container may present only its own session
    if caller is not None and caller.identity.startswith(("agent-", "sys-")):
        if caller.identity != claims["holder"]:
            raise IfpError(403, "session_holder_mismatch", HOLDER_MESSAGE)

    return SessionClaims(
        sid=claims["sid"], kind=claims["kind"], sub=claims["sub"], sub_type=claims["sub_type"],
        roles=list(claims["roles"]), agent=claims["agent"], projection=claims["projection"],
        contract=claims["contract"], holder=claims["holder"], wall_scope=claims["wall_scope"],
        walls=list(claims["walls"]), all_walls=claims["all_walls"], region=claims["region"],
        cell=claims["cell"], purpose=claims["purpose"], run=claims["run"], cnv=claims["cnv"],
        trn=claims["trn"], qh=claims["qh"], tp=claims["tp"], flags=claims["flags"],
        pdi=claims["pdi"], iat=claims["iat"], exp=claims["exp"], aud=list(claims["aud"]), raw=claims,
    )


def slot_audience_check(claims: SessionClaims, started_at: float) -> None:
    """The slot session audience after its rename (tokens.md 3.2; api/neo4j-supervisor.md 2).

    A token whose `aud` holds "graph-slot" passes. A token that holds the former name
    "ontop-slot" and not "graph-slot" passes only if its `exp` is at most
    FORMER_SLOT_AUDIENCE_WINDOW_SECONDS (900) after `started_at`, the supervisor's own start
    (seconds since the epoch): a token issued before session-service switched lives out its
    lifetime; a later one cannot carry the old name. Otherwise 403 session_wrong_audience.
    Run after verify_session_token(..., SLOT_SESSION_AUDIENCES, ...).
    """
    if SLOT_SESSION_AUDIENCE in claims.aud:
        return
    if FORMER_SLOT_SESSION_AUDIENCE in claims.aud and _jws.is_int(claims.exp) \
            and claims.exp <= started_at + FORMER_SLOT_AUDIENCE_WINDOW_SECONDS:
        return
    raise IfpError(403, "session_wrong_audience", AUDIENCE_MESSAGE)


async def require_open(claims: SessionClaims, session_client) -> None:
    """Check 7 of tokens.md, section 3.3: ask session-service whether the session is still
    open (GET /v1/sessions/{sid}/state). Asked on every request, never cached.

    `session_client` is an ifp_common.http.ServiceClient for session-service. Raises
    401 session_closed (closed, or unknown there), or 503 session_state_unavailable when no
    clear answer comes back.
    """
    unavailable = IfpError(503, "session_state_unavailable", STATE_UNAVAILABLE_MESSAGE)
    try:
        response = await session_client.request("GET", f"/v1/sessions/{claims.sid}/state")
    except IfpError:
        raise unavailable from None
    if response.status_code == 404:
        raise IfpError(401, "session_closed", CLOSED_MESSAGE)
    if response.status_code != 200:
        raise unavailable
    try:
        body = response.json()
    except ValueError:
        raise unavailable from None
    if not isinstance(body, dict) or body.get("sid") != claims.sid or not isinstance(body.get("open"), bool):
        raise unavailable
    if body["open"] is not True:
        raise IfpError(401, "session_closed", CLOSED_MESSAGE)


def require_session(audience: str | tuple[str, ...], *, check_open: bool = False):
    """A FastAPI dependency that checks the service assertion and the session token of the
    request (Authorization: Bearer) and returns the SessionClaims. `audience` is one name, or
    a tuple of names (SLOT_SESSION_AUDIENCES for a slot supervisor).

        @app.post("/v1/risk/{operation}")
        async def run(caller: Caller = Depends(require_caller("agent-risk-*")),
                      session: SessionClaims = Depends(require_session("query-api", check_open=True))): ...
    """
    from ifp_common import deps  # loads FastAPI

    return deps.require_session(audience, check_open=check_open)


# ------------------------------------------------------------------ approval tokens


def _check_approval_claims(claims: dict) -> None:
    if set(claims) != _APPROVAL_CLAIMS:
        raise _Bad("the claims are not exactly those of tokens.md, 5.3")
    if claims["iss"] != ISSUER or claims["cell"] not in REGION_OF_CELL:
        raise _Bad("iss or cell is wrong")
    kind = claims["kind"]
    if kind not in APPROVAL_AUDIENCE_OF_KIND:
        raise _Bad("this kind of approval has no token")
    if claims["aud"] != APPROVAL_AUDIENCE_OF_KIND[kind]:
        raise _Bad("the audience does not execute this kind of approval")
    if not ids.is_id(claims["apr"], "apr") or claims["jti"] != claims["apr"]:
        raise _Bad("apr is apr_ + 32 hex and jti equals it")
    if not _text(claims["requested_by"]) or not _text(claims["approved_by"]):
        raise _Bad("requested_by and approved_by are texts")
    if claims["requested_by"] == claims["approved_by"]:
        raise _Bad("an approval needs two different people")
    if not isinstance(claims["target"], dict):
        raise _Bad("target is an object")
    if claims["reason_code"] not in APPROVAL_REASON_CODES:
        raise _Bad("reason_code is not known")
    if not _jws.is_int(claims["iat"]) or not _jws.is_int(claims["exp"]):
        raise _Bad("iat and exp are whole numbers")
    if not 0 < claims["exp"] - claims["iat"] <= APPROVAL_LIFETIME_SECONDS:
        raise _Bad("an approval token lives 120 seconds at most")


def sign_approval_token(claims: dict) -> str:
    """session-service only. Signs an approval token (tokens.md, 5.3) with own/session.key.

    Fills iss, cell (IFP_CELL), jti (= apr) and the header. Raises ValueError when the claims
    break a rule, for example when the two people are the same person.
    """
    if not isinstance(claims, dict):
        raise ValueError("claims is an object")
    cell = _own("IFP_CELL")
    full = dict(claims)
    for name, value in (("iss", ISSUER), ("cell", cell), ("jti", full.get("apr"))):
        if name in full and full[name] != value:
            raise ValueError(f"an approval token cannot be built: {name} is not what the issuer sets")
        full[name] = value
    try:
        _check_approval_claims(full)
    except _Bad as exc:
        raise ValueError(f"an approval token cannot be built: {exc}") from None
    kid = keys.make_kid(cell, ISSUER, "session")
    return _jws.encode(APPROVAL_TYP, kid, full, keys.own_private_key("session"))


def verify_approval_token(token: str | None, audience: str, keyset: KeySet, *, cell: str | None = None) -> dict:
    """The checks every executing service makes on the header X-IFP-Approval (tokens.md,
    5.3): signature, type, cell, audience, expiry, two different people. Returns the claims.

    Every failure is 403 approval_invalid. The caller still checks that kind and target
    match the action asked for, and that this approval was not executed before.
    """
    own_cell = cell or _own("IFP_CELL")
    invalid = IfpError(403, "approval_invalid", APPROVAL_INVALID_MESSAGE)
    try:
        claims = _session_key_claims(token, APPROVAL_TYP, keyset, MAX_SESSION_TOKEN_CHARS)
        if isinstance(claims, IfpError):
            raise _Bad("the approval comes from the other cell")
        _check_approval_claims(claims)
    except _Bad:
        raise invalid from None
    now = _jws.now_seconds()
    if claims["iat"] > now + LEEWAY_SECONDS or now > claims["exp"] + LEEWAY_SECONDS:
        raise invalid
    if claims["cell"] != own_cell or keyset.cell != own_cell or claims["aud"] != audience:
        raise invalid
    return claims
