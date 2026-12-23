"""/api/v1/steward/<rest> (docs/contracts/api/portal.md, 7.7). See stewardship/relay.py.

One view per method, so that each operation of the OpenAPI document has its own operationId
(stewardship_api_steward_get, _post, _delete) and the generated client needs no renaming.
"""

from __future__ import annotations

from django.http import HttpRequest
from ninja import Router

from core.schemas import ErrorBody
from stewardship.relay import relay

router = Router(tags=["steward"])
DOC = ("Relayed path for path to ask-service /v1/steward/<rest>, which passes it to oversight-service (contract of "
       "oversight-service, section 5). Query string and JSON body unchanged; the answer, status and body, unchanged. "
       "POST and DELETE need the CSRF header.")
RESPONSES = {200: dict, 201: dict, 401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 409: ErrorBody, 410: ErrorBody,
             422: ErrorBody, 503: ErrorBody, 504: ErrorBody}


@router.get("/v1/steward/{path:rest}", response=RESPONSES, summary="Steward area relay (GET)", description=DOC)
def steward_get(request: HttpRequest, rest: str):
    return relay(request, "steward", rest)


@router.post("/v1/steward/{path:rest}", response=RESPONSES, summary="Steward area relay (POST)", description=DOC)
def steward_post(request: HttpRequest, rest: str):
    return relay(request, "steward", rest)


@router.delete("/v1/steward/{path:rest}", response=RESPONSES, summary="Steward area relay (DELETE)", description=DOC)
def steward_delete(request: HttpRequest, rest: str):
    return relay(request, "steward", rest)
