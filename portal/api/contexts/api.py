"""Working contexts (docs/contracts/api/portal.md, 7.3).

    GET /api/v1/contexts                            passed through; the portal adds last_used
    PUT /api/v1/contexts/last                       CSRF. Remembers the picker's choice (a hint)
    GET /api/v1/contexts/{context_id}/suggestions   passed through

The list is computed by the platform from the person's entitlements on every call. The portal
checks no entitlement: last_used is set only on an item the platform listed.
"""

from __future__ import annotations

import json
import re

from django.http import HttpRequest, HttpResponse
from ninja import Router

from ifp_common import clock

from ask import relay
from contexts.models import LastContext
from core.errors import error_response
from core.schemas import CONTEXT_ID, ContextList, ErrorBody, LastContext as LastContextOut, LastContextBody, SuggestionList

router = Router(tags=["contexts"])
ERRORS = {401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 503: ErrorBody}


@router.get("/v1/contexts", response={200: ContextList, **ERRORS}, summary="The person's working contexts",
            description="Passed through to ask-service (GET /v1/contexts); the portal adds `last_used`.")
def list_contexts(request: HttpRequest):
    upstream = relay.call(request, "GET", "/v1/contexts")
    body = relay.json_body(upstream) if upstream.status_code == 200 else None
    if body is None or not isinstance(body.get("items"), list):
        return relay.passed_on(upstream)
    last = LastContext.objects.filter(user_sub=request.web_session.user_sub).values_list("context_id", flat=True).first()
    marked = False
    for item in body["items"]:
        if isinstance(item, dict):
            item["last_used"] = (not marked) and last is not None and item.get("context_id") == last
            marked = marked or item["last_used"]
    return HttpResponse(json.dumps(body, ensure_ascii=False), status=200, content_type="application/json")


@router.put("/v1/contexts/last", response={200: LastContextOut, 401: ErrorBody, 403: ErrorBody, 422: ErrorBody},
            summary="Remember the context picked last",
            description="A hint that only preselects. The id is not checked against entitlements.")
def remember_context(request: HttpRequest, body: LastContextBody):
    LastContext.objects.update_or_create(user_sub=request.web_session.user_sub,
                                         defaults={"context_id": body.context_id, "updated_at": clock.now()})
    return {"context_id": body.context_id}


@router.get("/v1/contexts/{context_id}/suggestions", response={200: SuggestionList, **ERRORS},
            summary="Suggested questions of a context", description="Passed through to ask-service.")
def suggestions(request: HttpRequest, context_id: str):
    if not re.fullmatch(CONTEXT_ID, context_id):
        return error_response("not_found")
    return relay.passed_on(relay.call(request, "GET", f"/v1/contexts/{context_id}/suggestions"))
