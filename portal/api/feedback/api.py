"""Feedback on a turn (docs/contracts/api/portal.md, 7.4): a rating plus a category, no free text.

    PUT /api/v1/turns/{turn_id}/feedback   CSRF. {"rating": -1, "category": "stale"}

Built in branch 32 (feat/portal-history-and-reopen; test case PRT-11). In this branch the body's
shape is checked (an unknown field such as `comment` is 422 validation_failed) and the path then
answers 501 not_implemented; the table feedback_feedback exists already.
"""

from __future__ import annotations

from django.http import HttpRequest
from ninja import Router

from core.errors import error_response
from core.schemas import ErrorBody, FeedbackRecorded, FeedbackRequest

router = Router(tags=["feedback"])
LATER = "Feedback is built in a later branch (32)."


@router.put("/v1/turns/{turn_id}/feedback",
            response={200: FeedbackRecorded, 401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 409: ErrorBody,
                      422: ErrorBody, 501: ErrorBody},
            summary="Rate a turn", description="Passed to ask-service first, then one row per person and turn is kept. "
                                               "Not built in this branch: 501 not_implemented.")
def give_feedback(request: HttpRequest, turn_id: str, body: FeedbackRequest):
    if (body.rating == 1) != (body.category == "helpful"):
        return error_response("validation_failed")
    return error_response("not_implemented", LATER)
