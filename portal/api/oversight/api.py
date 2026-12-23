"""/api/v1/oversight/<rest> (docs/contracts/api/portal.md, 7.7). See stewardship/relay.py.

One view per method, so that each operation of the OpenAPI document has its own operationId
(oversight_api_oversight_get, _post, _delete) and the generated client needs no renaming.
"""

from __future__ import annotations

from django.http import HttpRequest
from ninja import Router

from stewardship.api import RESPONSES
from stewardship.relay import relay

router = Router(tags=["oversight"])
DOC = ("Relayed path for path to ask-service /v1/oversight/<rest>, which passes it to oversight-service (contract "
       "of oversight-service, section 5). Query string and JSON body unchanged; the answer, status and body, "
       "unchanged. POST and DELETE need the CSRF header.")


@router.get("/v1/oversight/{path:rest}", response=RESPONSES, summary="Oversight area relay (GET)", description=DOC)
def oversight_get(request: HttpRequest, rest: str):
    return relay(request, "oversight", rest)


@router.post("/v1/oversight/{path:rest}", response=RESPONSES, summary="Oversight area relay (POST)", description=DOC)
def oversight_post(request: HttpRequest, rest: str):
    return relay(request, "oversight", rest)


@router.delete("/v1/oversight/{path:rest}", response=RESPONSES, summary="Oversight area relay (DELETE)",
               description=DOC)
def oversight_delete(request: HttpRequest, rest: str):
    return relay(request, "oversight", rest)
