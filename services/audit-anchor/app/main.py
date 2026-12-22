"""audit-anchor: keeps chain hashes where audit-service cannot rewrite them.

docs/contracts/api/audit-service.md, section 9.

    POST /v1/anchors   {"seq": 4200, "hash": "<64 hex>", "anchored_at": "2026-12-21T09:16:00Z"}
                       201 {"ack": "4200 <64 hex> 2026-12-21T09:16:00Z"}   appended and on disk
                       200 the same ack      the same seq with the same hash again
                       409 anchor_out_of_order / 409 anchor_conflict / 422 validation_failed
    GET  /v1/anchors?from_seq=<n>&limit=<n>
                       200 {"items": [{"seq", "hash", "anchored_at"}], "next_cursor": null}
    GET  /healthz, /readyz   readiness check "anchor_file"

The only caller is audit-service (service assertion, audience audit-anchor). This service
writes no audit event, has no database and holds no private key.
"""

from __future__ import annotations

import json

from fastapi import Depends, Request
from fastapi.responses import JSONResponse

from ifp_common.app import create_app
from ifp_common.assertion import Caller, require_caller
from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app import anchorlog
from app.anchorlog import AnchorLog
from app.config import Settings, load_settings

CALLER = "audit-service"
MAX_BODY_BYTES = 1024
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000

VALIDATION_MESSAGE = "The request does not have the expected shape."
OUT_OF_ORDER_MESSAGE = "An anchor with this or a later position is already kept."
CONFLICT_MESSAGE = "Another hash is already kept for this position."
WRITE_FAILED_MESSAGE = "The anchor could not be written."


def _invalid() -> IfpError:
    return IfpError(422, "validation_failed", VALIDATION_MESSAGE)


async def _read_body(request: Request) -> dict:
    """The JSON object of the request body; 422 for anything else. Read by hand, after the
    caller was checked, so that an unknown caller never gets a remark about its body."""
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BODY_BYTES:
            raise _invalid()
    try:
        body = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise _invalid() from None
    if not isinstance(body, dict):
        raise _invalid()
    return body


def _whole_number(text: str | None, default: int, low: int, high: int) -> int:
    if text is None:
        return default
    if not text.isascii() or not text.isdigit() or len(text) > 18:
        raise _invalid()
    value = int(text)
    if not low <= value <= high:
        raise _invalid()
    return value


def build_app(settings: Settings):
    log = AnchorLog(settings.anchor_file)

    async def anchor_file() -> bool:
        return log.can_append()

    app = create_app(settings, ready_checks={"anchor_file": anchor_file})
    app.state.anchor_log = log

    @app.post("/v1/anchors")
    async def add_anchor(request: Request, caller: Caller = Depends(require_caller(CALLER))) -> JSONResponse:
        body = await _read_body(request)
        if set(body) != {"seq", "hash", "anchored_at"}:
            raise _invalid()
        try:
            outcome, line = log.append(body["seq"], body["hash"], body["anchored_at"])
        except ValueError:
            raise _invalid() from None
        except OSError as exc:
            log_event("anchor_write_failed", "error", exception=type(exc).__name__)
            raise IfpError(503, "anchor_unavailable", WRITE_FAILED_MESSAGE) from None
        if outcome == anchorlog.OUT_OF_ORDER:
            raise IfpError(409, "anchor_out_of_order", OUT_OF_ORDER_MESSAGE)
        if outcome == anchorlog.CONFLICT:
            log_event("anchor_conflict", "error", seq=body["seq"])
            raise IfpError(409, "anchor_conflict", CONFLICT_MESSAGE)
        if outcome == anchorlog.APPENDED:
            log_event("anchor_appended", seq=line.seq)
        return JSONResponse(status_code=201 if outcome == anchorlog.APPENDED else 200, content={"ack": line.text()})

    @app.get("/v1/anchors")
    async def list_anchors(request: Request, caller: Caller = Depends(require_caller(CALLER))) -> dict:
        params = request.query_params
        if set(params.keys()) - {"from_seq", "limit"} or len(params.getlist("from_seq")) > 1 \
                or len(params.getlist("limit")) > 1:
            raise _invalid()
        from_seq = _whole_number(params.get("from_seq"), 1, 1, anchorlog.MAX_SEQ)
        limit = _whole_number(params.get("limit"), DEFAULT_LIMIT, 1, MAX_LIMIT)
        items, more = log.page(from_seq, limit)
        return {"items": [line.as_item() for line in items], "next_cursor": None if more is None else str(more)}

    lines, malformed, last_seq = log.summary()
    log_event("anchor_file_read", lines=lines, malformed=malformed, last_seq=last_seq)
    return app


def create() -> "object":
    return build_app(load_settings())


app = create()
