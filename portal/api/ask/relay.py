"""Passing a request on to ask-service (docs/contracts/api/portal.md, 5.4, 6 and 9).

    1. refresh if needed, exchange (accounts/tokens.py)
    2. the call, with the service assertion and the exchanged token (platform_client/ask.py)
    3. ask-service answers 401 keycloak_token_invalid: refresh and exchange once more and repeat
       the call once; then the answer is passed on as it is

The answer, whatever its status, is returned unchanged: same status, same body (README.md, 4.4,
rule 4). Nothing of it is stored or logged.
"""

from __future__ import annotations

import json

from django.http import HttpResponse

from accounts import tokens
from platform_client import ask

TOKEN_INVALID = "keycloak_token_invalid"


def error_code(response) -> str | None:
    if response.status_code < 400:
        return None
    try:
        body = response.json()
        code = body["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) else None


def call(request, method: str, path: str, *, body: bytes | None = None, query: dict | list | None = None,
         remote_cell: str | None = None, timeout: float | None = None):
    for attempt in range(2):
        force = attempt == 1
        bearer = tokens.platform_token(request, force_refresh=force)
        remote = tokens.remote_platform_token(request, remote_cell) if remote_cell else None
        response = ask.call(method, path, bearer=bearer, body=body, query=query, remote_bearer=remote,
                            timeout=timeout)
        if response.status_code == 401 and error_code(response) == TOKEN_INVALID and attempt == 0:
            continue
        return response
    return response  # not reached


def passed_on(response) -> HttpResponse:
    """The upstream answer as the browser's answer: status and body unchanged."""
    content_type = response.headers.get("content-type") or "application/json"
    return HttpResponse(response.content, status=response.status_code, content_type=content_type)


def json_body(response) -> dict | None:
    try:
        body = json.loads(response.content)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None
