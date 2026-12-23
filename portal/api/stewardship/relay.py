"""The steward and oversight areas: a path-for-path relay (docs/contracts/api/portal.md, 7.7).

    /api/v1/steward/<rest>     ->  ask-service /v1/steward/<rest>     ->  oversight-service
    /api/v1/oversight/<rest>   ->  ask-service /v1/oversight/<rest>   ->  oversight-service

The portal is a pipe here: it knows no shape and checks no role. <rest> must be 1 to 200
characters of A-Z a-z 0-9 _ - . : / %, no "..", no leading "/", every "%" followed by two
hexadecimal digits; otherwise 404 not_found. The path is passed on as received, never decoded and
encoded again (the raw path of the ASGI request when the server gives it). The query string and
the JSON body (at most 64 KiB, the middleware's limit) go on unchanged; the credentials are the
service assertion and the person's exchanged token, as for every call; never a header taken from
the browser. The time limit is RELAY_TIMEOUT_SECONDS (150), not ASK_TIMEOUT_SECONDS. The answer,
status and body, is returned unchanged, 503 oversight_service_unavailable included. Nothing of
these calls is stored or logged.

Built in branch 31 (feat/steward-route-and-oversight; test case PRT-23).
"""

from __future__ import annotations

import re

from django.conf import settings

from ask import relay as ask_relay
from core.errors import error_response

REST = re.compile(r"^(?!/)[A-Za-z0-9_\-.:/%]{1,200}$")
PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
PREFIX = "/api"


def rest_is_valid(rest: str) -> bool:
    return bool(REST.fullmatch(rest)) and ".." not in rest and not PERCENT.search(rest)


def received_rest(request, area: str, rest: str) -> str:
    """<rest> as it came on the wire: from the ASGI scope's raw path when the server gives it
    (uvicorn does), otherwise the value the router read."""
    scope = getattr(request, "scope", None)
    raw = scope.get("raw_path") if isinstance(scope, dict) else None
    if isinstance(raw, (bytes, bytearray)):
        path = bytes(raw).split(b"?", 1)[0].decode("ascii", "replace")
        start = f"{PREFIX}/v1/{area}/"
        if path.startswith(start):
            return path[len(start):]
    return rest


def relay(request, area: str, rest: str):
    rest = received_rest(request, area, rest)
    if not rest_is_valid(rest):
        return error_response("not_found")
    query = [(name, value) for name, values in request.GET.lists() for value in values]
    body = request.body if request.method in ("POST", "DELETE") and request.body else None
    upstream = ask_relay.call(request, request.method, f"/v1/{area}/{rest}", body=body, query=query or None,
                              timeout=settings.IFP.relay_timeout_seconds)
    return ask_relay.passed_on(upstream)
