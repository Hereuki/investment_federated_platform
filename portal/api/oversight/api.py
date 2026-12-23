"""/api/v1/oversight/<rest> (docs/contracts/api/portal.md, 7.7). See stewardship/relay.py."""

from __future__ import annotations

from django.http import HttpRequest
from ninja import Router

from core.schemas import ErrorBody
from stewardship.relay import relay

router = Router(tags=["oversight"])
DOC = ("Relayed path for path to ask-service /v1/oversight/<rest> (contract of oversight-service). GET, POST, DELETE; "
       "POST and DELETE need the CSRF header. Not built in this branch: 501 not_implemented.")


@router.api_operation(["GET", "POST", "DELETE"], "/v1/oversight/{path:rest}",
                      response={401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 501: ErrorBody, 503: ErrorBody},
                      summary="Oversight area relay", description=DOC)
def oversight(request: HttpRequest, rest: str):
    return relay(request, "oversight", rest)
