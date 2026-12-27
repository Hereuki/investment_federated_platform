"""FastAPI dependencies for the credentials of an incoming call (tokens.md, 8.5 and 8.8).

    from ifp_common.assertion import Caller, require_caller
    from ifp_common.session import SessionClaims, require_session

    @app.post("/v1/risk/{operation}")
    async def run(caller: Caller = Depends(require_caller("agent-risk-*")),
                  session: SessionClaims = Depends(require_session("query-api", check_open=True))):
        ...

What the dependencies read from the application (set these at start):

    app.state.settings         the service's settings (create_app sets it): identity and cell
    app.state.keyset           KeySet.load()  - loaded at first use if it is not set
    app.state.keysets          xregion-broker only (IFP_CELL=global): keys.load_keysets(),
                               the key sets of both cells - loaded at first use if not set
    app.state.wall_scopes      the registered wall scopes every session token is checked
                               against. Not set: the policy data of the image
                               (walls.default_scopes()); if the image holds none, every
                               session token is refused with a 500. A service whose image
                               holds no policy data sets walls.NOT_HELD here.
    app.state.session_client   ServiceClient for session-service; needed for check_open=True
    app.state.audit            optional AuditClient: a refused credential is then also written
                               to the audit trail as "call.refused"

The assertion of a request is checked once, whichever dependency asks first, and the result
is kept on the request. So require_session() never accepts a session token without a
checked assertion, and the two dependencies can be named in any order.

A route has an allow-list or it has no callers: require_session() refuses every call on a
route that has no require_caller() (403 caller_not_allowed, and the error log line
"route_without_allow_list"). Check 8 of tokens.md, 1.2, cannot be left out by accident.

This module loads FastAPI. Jobs do not import it.
"""

from __future__ import annotations

import re

from fastapi import Request

from ifp_common import _jws
from ifp_common import assertion as assertion_module
from ifp_common import session as session_module
from ifp_common import keys as keys_module
from ifp_common.assertion import Caller
from ifp_common.errors import IfpError
from ifp_common.keys import KeySet
from ifp_common.logging import log_event
from ifp_common.session import SessionClaims

_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
_ALLOWED_NAME = re.compile(r"^[a-z][a-z0-9-]{0,62}\*?$")
_AUDIT_TEXT = re.compile(r"^[A-Za-z0-9_.:/@+=,#-]{0,200}$")


def keyset_of(app) -> KeySet:
    """The key set of an application: app.state.keyset, loaded at first use."""
    keyset = getattr(app.state, "keyset", None)
    if keyset is None:
        settings = getattr(app.state, "settings", None)
        keyset = KeySet.load(getattr(settings, "ifp_keys_dir", None))
        app.state.keyset = keyset
    return keyset


def keysets_of(app) -> dict[str, KeySet]:
    """The key sets of both cells, for a service of the global cell (xregion-broker):
    app.state.keysets, loaded at first use from <keys_dir>/eu and <keys_dir>/us."""
    keysets = getattr(app.state, "keysets", None)
    if keysets is None:
        settings = getattr(app.state, "settings", None)
        keysets = keys_module.load_keysets(getattr(settings, "ifp_keys_dir", None))
        app.state.keysets = keysets
    return keysets


def _identity_and_cell(app) -> tuple[str | None, str | None]:
    settings = getattr(app.state, "settings", None)
    return getattr(settings, "ifp_service", None), getattr(settings, "ifp_cell", None)


def request_path(request: Request) -> str:
    """The path of the request as it came over the wire, without the query string."""
    raw = request.scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)):
        return bytes(raw).split(b"?", 1)[0].decode("latin-1")
    return request.scope["path"]


def _one_header(request: Request, name: str) -> tuple[str | None, bool]:
    """The value of a header that may appear once: (value, False). (None, True) if it
    appears more than once."""
    values = request.headers.getlist(name)
    if len(values) > 1:
        return None, True
    return (values[0] if values else None), False


def bearer_token(request: Request) -> tuple[str | None, bool]:
    """The token of "Authorization: Bearer <token>". (token, True) when the header is well
    formed, (None, True) when there is no header, (None, False) when it is something else."""
    value, repeated = _one_header(request, "Authorization")
    if repeated:
        return None, False
    if value is None:
        return None, True
    scheme, _, token = value.partition(" ")
    if scheme.lower() != "bearer" or not token or " " in token:
        return None, False
    return token, True


def _safe_name(value: object) -> str | None:
    return value if isinstance(value, str) and _NAME.fullmatch(value) else None


async def _refused(request: Request, kind: str, error: IfpError, *, token: str | None = None,
                   caller: Caller | None = None) -> None:
    """Log a refused credential (tokens.md, 1.2) and, where the service has an audit client,
    audit it as call.refused. The id of that event becomes the error's audit_ref."""
    if caller is not None:
        claimed, aud = caller.identity, _identity_and_cell(request.app)[0]
    else:
        claims = _jws.peek_claims(token)  # NOT verified: used for the log line only
        claimed, aud = _safe_name(claims.get("iss")), _safe_name(claims.get("aud"))
    log_event(f"{kind}_refused", "warning", iss=claimed, aud=aud, code=error.code)
    audit = getattr(request.app.state, "audit", None)
    if audit is None or error.status >= 500 or error.audit_ref is not None:
        return
    path = request_path(request)
    fields = {
        "caller": claimed,
        "path": path if _AUDIT_TEXT.fullmatch(path) else None,
        "method": request.method if _AUDIT_TEXT.fullmatch(request.method) else None,
    }
    try:
        error.audit_ref = await audit.event("call.refused", outcome="refused", reason_code=error.code, fields=fields)
    except IfpError:
        pass  # the call is refused either way; the audit client has logged its own failure


async def caller_of(request: Request) -> Caller:
    """The checked assertion of this request (checks 1 to 7). Checked once per request."""
    cached = getattr(request.state, "ifp_caller", None)
    if isinstance(cached, Caller):
        return cached
    token, repeated = _one_header(request, assertion_module.HEADER)
    identity, cell = _identity_and_cell(request.app)
    try:
        if repeated:
            raise IfpError(401, "assertion_invalid", assertion_module.INVALID_MESSAGE)
        try:
            # A service of the global cell takes the keys of either cell; the key id says which.
            held = keysets_of(request.app) if cell == assertion_module.GLOBAL_CELL else keyset_of(request.app)
            caller = assertion_module.verify_assertion(
                token, request.method, request_path(request), held, audience=identity, cell=cell,
            )
        except ValueError:  # a method or path that no assertion can name
            raise IfpError(401, "assertion_invalid", assertion_module.INVALID_MESSAGE) from None
    except IfpError as error:
        await _refused(request, "assertion", error, token=token)
        raise
    request.state.ifp_caller = caller
    return caller


def require_caller(*allowed: str):
    """See ifp_common.assertion.require_caller."""
    if not allowed:
        raise ValueError("require_caller needs at least one allowed caller")
    for name in allowed:
        if not isinstance(name, str) or not _ALLOWED_NAME.fullmatch(name):
            raise ValueError('an allowed caller is an identity, or a prefix ending in "*"')
    names = tuple(allowed)

    async def dependency(request: Request) -> Caller:
        caller = await caller_of(request)
        try:
            assertion_module.check_allowed(caller, names)
        except IfpError as error:
            await _refused(request, "assertion", error, caller=caller)
            raise
        return caller

    dependency.ifp_allow_list = names  # how require_session() sees that the route has check 8
    return dependency


def _route_has_allow_list(request: Request) -> bool:
    """True if the route of this request names a require_caller() dependency, at any depth
    (on the function, on its router or on the application)."""
    route = request.scope.get("route")
    todo = [getattr(route, "dependant", None)]
    while todo:
        dependant = todo.pop()
        if dependant is None:
            continue
        if getattr(getattr(dependant, "call", None), "ifp_allow_list", None):
            return True
        todo.extend(getattr(dependant, "dependencies", None) or ())
    return False


def require_session(audience: str | tuple[str, ...], *, check_open: bool = False):
    """See ifp_common.session.require_session."""
    names = (audience,) if isinstance(audience, str) else audience
    if not isinstance(names, tuple) or not names or \
            not all(isinstance(name, str) and _NAME.fullmatch(name) for name in names):
        raise ValueError("the audience is this service's audience name, or a tuple of names")

    async def dependency(request: Request) -> SessionClaims:
        caller = await caller_of(request)
        if not _route_has_allow_list(request):
            # Checks 1 to 7 passed, but nobody wrote down who may call this route. Then
            # nobody may: a session token alone says nothing about the calling service.
            log_event("route_without_allow_list", "error", method=request.method)
            error = IfpError(403, "caller_not_allowed", assertion_module.NOT_ALLOWED_MESSAGE)
            await _refused(request, "assertion", error, caller=caller)
            raise error
        token, well_formed = bearer_token(request)
        _, cell = _identity_and_cell(request.app)
        try:
            if not well_formed:
                raise IfpError(401, "session_invalid", session_module.INVALID_MESSAGE)
            claims = session_module.verify_session_token(
                token, audience, keyset_of(request.app), caller, cell=cell,
                scopes=getattr(request.app.state, "wall_scopes", None),
            )
            if check_open:
                client = getattr(request.app.state, "session_client", None)
                if client is None:
                    raise IfpError(503, "session_state_unavailable", session_module.STATE_UNAVAILABLE_MESSAGE)
                await session_module.require_open(claims, client)
        except IfpError as error:
            await _refused(request, "session", error, caller=caller)
            raise
        return claims

    return dependency
