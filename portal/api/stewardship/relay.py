"""The steward and oversight areas: a path-for-path relay (docs/contracts/api/portal.md, 7.7).

    /api/v1/steward/<rest>     ->  ask-service /v1/steward/<rest>
    /api/v1/oversight/<rest>   ->  ask-service /v1/oversight/<rest>

Built in branch 31 (feat/steward-route-and-oversight; test case PRT-23), together with
oversight-service; ask-service itself answers 501 for these paths until then. In this branch the
portal checks <rest> as the contract says (otherwise 404 not_found) and answers 501
not_implemented. It stores nothing of these calls.
"""

from __future__ import annotations

import re

from core.errors import error_response

REST = re.compile(r"^(?!/)[A-Za-z0-9_\-.:/%]{1,200}$")
PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
LATER = "The steward and oversight areas are built in a later branch (31)."


def rest_is_valid(rest: str) -> bool:
    return bool(REST.fullmatch(rest)) and ".." not in rest and not PERCENT.search(rest)


def relay(request, area: str, rest: str):
    if not rest_is_valid(rest):
        return error_response("not_found")
    return error_response("not_implemented", LATER)
