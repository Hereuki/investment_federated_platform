"""Feedback on a turn (docs/contracts/api/portal.md, 7.4): a rating plus a category, no free text.

    PUT /api/v1/turns/{turn_id}/feedback   CSRF. {"rating": -1, "category": "stale"}

The body's shape is checked first (an unknown field such as `comment` is 422 validation_failed;
a rating that does not fit the category too). The body is then passed to ask-service
(`POST /v1/turns/{turn_id}/feedback`), which checks the owner and writes `feedback.recorded`;
`should_not_see` raises an incident there. Only after its 200 does the portal keep one row per
person and turn in `feedback_feedback` (a newer one replaces it): the rating and the category,
never text. Errors of the platform are passed on unchanged and nothing is stored (fix B4,
test case PRT-11).
"""

from __future__ import annotations

import datetime
import re

from django.db import transaction
from django.http import HttpRequest
from ninja import Router

from ifp_common import clock
from ifp_common.logging import log_event

from ask import relay
from core.errors import error_response
from core.schemas import TURN_ID, ErrorBody, FeedbackRecorded, FeedbackRequest
from feedback.models import Feedback

router = Router(tags=["feedback"])


def _moment(value) -> datetime.datetime:
    """The platform's created_at, or now when it gave none the portal can read."""
    if isinstance(value, str):
        try:
            return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            pass
    return clock.now()


def keep(user_sub: str, turn_id: str, rating: int, category: str, created_at: datetime.datetime) -> None:
    """One row per person and turn: a newer feedback replaces the older one."""
    with transaction.atomic():
        Feedback.objects.filter(owner_sub=user_sub, turn_id=turn_id).delete()
        Feedback.objects.create(owner_sub=user_sub, turn_id=turn_id, rating=rating, category=category,
                                created_at=created_at)


@router.put("/v1/turns/{turn_id}/feedback",
            response={200: FeedbackRecorded, 401: ErrorBody, 403: ErrorBody, 404: ErrorBody, 409: ErrorBody,
                      422: ErrorBody, 503: ErrorBody},
            summary="Rate a turn",
            description="A rating and a category, no free text. Passed to ask-service first (it checks the owner and "
                        "records the feedback; `should_not_see` raises an incident there), then one row per person "
                        "and turn is kept, a newer one replacing the older. Errors of the platform are passed on "
                        "unchanged and nothing is stored.")
def give_feedback(request: HttpRequest, turn_id: str, body: FeedbackRequest):
    if (body.rating == 1) != (body.category == "helpful"):
        return error_response("validation_failed")
    if not re.fullmatch(TURN_ID, turn_id):
        return error_response("not_found")
    upstream = relay.call(request, "POST", f"/v1/turns/{turn_id}/feedback", body=request.body)
    answer = relay.json_body(upstream) if upstream.status_code == 200 else None
    if answer is None:
        return relay.passed_on(upstream)
    try:
        keep(request.web_session.user_sub, turn_id, body.rating, body.category, _moment(answer.get("created_at")))
    except Exception as exc:  # recorded on the platform already: still 200, as for a pointer
        log_event("feedback_write_failed", "error", ids={"turn_id": turn_id}, exception=type(exc).__name__)
    return relay.passed_on(upstream)
