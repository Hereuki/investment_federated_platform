"""Pinned answers (docs/contracts/api/portal.md, 7.6): pointers to the person's own turns.

Built in branch 32 (feat/portal-history-and-reopen). In this branch the three paths answer 501
not_implemented; the table library_pin exists already and GET /api/v1/turns/{id} reads it.
"""

from __future__ import annotations

from django.http import HttpRequest
from ninja import Router

from core.errors import error_response
from core.schemas import ErrorBody, PinList, PinState

router = Router(tags=["library"])
LATER = "The library is built in a later branch (32)."
ERRORS = {401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 501: ErrorBody}


@router.get("/v1/library/pins", response={200: PinList, **ERRORS}, summary="The person's pinned answers")
def list_pins(request: HttpRequest, limit: str | None = None, cursor: str | None = None):
    return error_response("not_implemented", LATER)


@router.put("/v1/library/pins/{turn_id}", response={200: PinState, **ERRORS}, summary="Pin an answer")
def pin(request: HttpRequest, turn_id: str):
    return error_response("not_implemented", LATER)


@router.delete("/v1/library/pins/{turn_id}", response={200: PinState, **ERRORS}, summary="Unpin an answer")
def unpin(request: HttpRequest, turn_id: str):
    return error_response("not_implemented", LATER)
