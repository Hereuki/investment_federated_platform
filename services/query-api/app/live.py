"""latest_value: the latest tick value, labelled live (api/query-api.md 6.3; api/stream.md 7;
data-model.md 4). Built in branch 30, in its own module.

The request goes through the sequence of section 4 like every operation:

     6  query.opened                  the parameters as an encrypted payload; its id is audit_ref
     7  parameters                    the input schema of the contract's OpenAPI document
     8  own rule: "latest only"       the token's tp.mode must be latest: 409 live_needs_latest
     9  build                         the session's live build is still found (POST /v1/builds/resolve)
    10  staleness                     published_at within max_build_age_hours
    11  policy                        opa, request kind "platform", with the build
    12  identity probe                SQL as the build's reader (no slot: nothing goes through Ontop)
    13  run                           live.latest_value in live-db as live_reader, inside a
                                      transaction that starts with SET LOCAL ifp.walls = the token's
                                      walls; row-level security hides every series behind a wall
                                      outside them. live-db down, or the table not made yet:
                                      503 live_db_unavailable, never an empty answer
    14  restrictions                  the series' subject counts
    15  envelope                      kind "live", one fact or none, live: true
    16  query.closed                  only then is the envelope returned

A series that is hidden or does not exist gives facts: [] (the caller cannot tell which).
Besides row-level security the row's walls are checked in code against the session's walls
(ifp_common.session.SessionClaims.sees); a row that fails it is dropped and logged as an alarm.
The live store has one database role for every wall scope: that is the stated limit of 6.3.
"""

from __future__ import annotations

import asyncio
import datetime
import decimal
from dataclasses import dataclass
from typing import Awaitable, Callable

from ifp_common import ids
from ifp_common.clock import now, ts
from ifp_common.envelope import sign_envelope
from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app import clients, shaping

OPERATION = "latest_value"
INSTANCE = "query-api"
LIVE_UNAVAILABLE_MESSAGE = "The live feed cannot be read now."
LIVE_NEEDS_LATEST_MESSAGE = "A live value is given only for the latest view, not for an earlier date."
INTERNAL_MESSAGE = "An internal error occurred."
COLUMNS = ("series_id", "subject_class", "subject_id", "kind", "value", "unit", "ts", "seq", "known_at", "walls",
           "residency", "source")
SELECT = ("SELECT series_id, subject_class, subject_id, kind, value, unit, ts, seq, known_at, walls, residency, source"
          " FROM live.latest_value WHERE series_id = %s")


def live_unavailable() -> IfpError:
    return IfpError(503, "live_db_unavailable", LIVE_UNAVAILABLE_MESSAGE)


def walls_literal(walls) -> str:
    """The token's walls as a text[] literal: '{}' for "no wall", '{"M-EU-001"}' otherwise.
    Bound as a parameter of set_config, never pasted into the query text."""
    quoted = []
    for wall in sorted(set(walls or [])):
        if not isinstance(wall, str) or not wall:
            raise ValueError("a wall is a non-empty text")
        quoted.append('"' + wall.replace("\\", "\\\\").replace('"', '\\"') + '"')
    return "{" + ",".join(quoted) + "}"


# ------------------------------------------------------------------ live-db


class LiveDb:
    """live-db as live_reader. One short connection per request (the store is small and the
    query API's reads of it are few); a statement limit of QUERY_TIMEOUT_SECONDS."""

    def __init__(self, *, host: str, dbname: str, password: str, port: int = 5432, timeout_seconds: int = 20):
        self.host, self.dbname, self.port = host, dbname, port
        self._password = password
        self.timeout_seconds = timeout_seconds

    async def _connect(self):
        import psycopg

        return await psycopg.AsyncConnection.connect(
            host=self.host, port=self.port, dbname=self.dbname, user="live_reader", password=self._password,
            connect_timeout=5, autocommit=True, application_name="query-api",
            options=f"-c statement_timeout={self.timeout_seconds * 1000} -c default_transaction_read_only=on")

    async def latest(self, series: str, walls) -> dict | None:
        """The row of `series` that row-level security shows under the session's walls, or None.
        live-db down, the sign-in refused or the table missing: 503 live_db_unavailable."""
        import psycopg

        try:
            async with await self._connect() as connection:
                async with connection.transaction():
                    await connection.execute("SELECT set_config('ifp.walls', %s, true)", (walls_literal(walls),))
                    cursor = await connection.execute(SELECT, (series,))
                    rows = await cursor.fetchall()
        except psycopg.Error as exc:
            log_event("live_db_refused", "warning", error=type(exc).__name__, sqlstate=getattr(exc, "sqlstate", None))
            raise live_unavailable() from None
        if not rows:
            return None
        if len(rows) != 1:  # series_id is the primary key
            raise live_unavailable()
        return dict(zip(COLUMNS, rows[0]))

    async def ping(self) -> bool:
        import psycopg

        try:
            async with await self._connect() as connection:
                await connection.execute("SELECT 1")
            return True
        except psycopg.Error:
            return False


def live_db_of(rt) -> LiveDb:
    """The runtime's reader of live-db; made from the settings at first use (tests set rt.live_db)."""
    if getattr(rt, "live_db", None) is None:
        settings = rt.settings
        rt.live_db = LiveDb(host=settings.live_db_host, dbname=settings.live_db_name,
                            password=settings.ifp_pw_live_reader.get_secret_value(),
                            timeout_seconds=settings.query_timeout_seconds)
    return rt.live_db


# ------------------------------------------------------------------ the fact (pure)


def live_decimal(value) -> str:
    """A numeric(20,8) value without trailing zeros, but with at least two decimal places
    (api/query-api.md 6.2): 48.20000000 -> "48.20", 0.12500000 -> "0.125", 100 -> "100.00"."""
    number = value if isinstance(value, decimal.Decimal) else decimal.Decimal(str(value))
    if not number.is_finite():
        raise ValueError("not a finite decimal")
    number = number.normalize()
    if number.as_tuple().exponent > -2:
        number = number.quantize(decimal.Decimal("0.01"))
    text = format(number, "f")
    return text[1:] if text.startswith("-0.") and decimal.Decimal(text) == 0 else text


def _utc(moment) -> str:
    if isinstance(moment, str):
        return shaping.utc_timestamp(moment)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return ts(moment)


def live_fact(row: dict, *, envelope_id: str, stamps: dict, fresh_seconds: int, at: datetime.datetime) -> dict:
    """The one fact of 6.3. owner, quality_score and synthetic come from the build's source stamp
    of the row's product, or are null if the build has none."""
    value = live_decimal(row["value"])
    event_time = _utc(row["ts"])
    known_at = _utc(row["known_at"])
    known = row["known_at"] if isinstance(row["known_at"], datetime.datetime) else \
        datetime.datetime.fromisoformat(known_at.replace("Z", "+00:00"))
    if known.tzinfo is None:
        known = known.replace(tzinfo=datetime.timezone.utc)
    stamp = shaping.stamp_of(stamps, row["source"])
    words = [row["series_id"], "is", value] + ([row["unit"]] if row["unit"] else []) + ["as of", event_time, "(live)."]
    return {
        "fact_id": f"{envelope_id}:1",
        "statement": " ".join(words),
        "subject": {"class": "ifp:" + row["subject_class"], "id": row["subject_id"], "label": row["series_id"]},
        "values": {"series": row["series_id"], "ts": event_time, "value": value, "unit": row["unit"],
                   "kind": row["kind"], "seq": int(row["seq"])},
        "provenance": {
            "data_product": row["source"],
            "owner": stamp.get("owner"),
            "valid_from": event_time[:10],
            "valid_to": None,
            "known_at": known_at,
            "quality_score": stamp.get("quality_score"),
            "freshness_ok": (at - known) <= datetime.timedelta(seconds=fresh_seconds),
            "synthetic": bool(stamp["synthetic"]) if "synthetic" in stamp else None,
        },
        "live": True,
    }


# ------------------------------------------------------------------ the operation


@dataclass
class Steps:
    """The steps of app/api.py this operation shares with the template operations."""

    resolve: Callable[..., Awaitable[dict]]          # 9
    check_labels: Callable[..., None]                # 9: the registry's build is the session's
    check_age: Callable[..., None]                   # 10
    ask_policy: Callable[..., Awaitable[str]]        # 11
    alarm: Callable[..., IfpError]                   # 12: the build-identity alarm


async def run_latest_value(rt, steps: Steps, *, caller, session, token: str, contract: str, raw: bytes, body,
                           parsed: bool, surface: str, started: float) -> dict:
    """Steps 6 to 16 on either surface (api.py `perform`: REST, or the MCP tool latest_value);
    the body as the surface parsed it."""
    from app import api  # noqa: PLC0415 - the shared helpers of the REST surface (api imports this module)

    settings, generated = rt.settings, rt.generated
    opened = await rt.audit.opened(                                                           # 6
        "query.opened", session_token=token, ids={"operation": f"{contract}/{OPERATION}"},
        fields={"surface": surface, "caller": caller.identity, "instance": INSTANCE},
        payloads=[api.parameters_payload(raw, body, parsed)])
    state: dict = {"build_id": None, "decision_id": None}
    try:
        if not parsed:
            raise shaping.validation_failed()
        parameters = shaping.check_parameters(                                                # 7
            body, generated.request_schemas[(contract, OPERATION)], generated.components[contract], None)
        if session.tp.get("mode") != "latest":                                                # 8
            raise IfpError(409, "live_needs_latest", LIVE_NEEDS_LATEST_MESSAGE)
        try:
            async with asyncio.timeout(settings.query_timeout_seconds):
                # The contract's engine: a switched contract's build has a Neo4j slot and no Ontop
                # slot, and latest_value uses neither (it reads live-db and the build's tables).
                resolved = await steps.resolve(session, rt.engines.get(contract, "ontop"))     # 9
                build = resolved["build"]
                state["build_id"] = build["build_id"]
                steps.check_labels(build, session)
                creds = clients.read_credentials(settings.build_creds_dir, build["build_id"])
                steps.check_age(build, generated.contracts[contract], session)                # 10
                try:
                    state["decision_id"] = await steps.ask_policy(caller, session, contract, OPERATION, "platform",
                                                                  build)                     # 11
                except IfpError as error:
                    state["decision_id"] = getattr(error, "decision_id", None)
                    raise
                expected = (build["build_id"], session.projection, session.wall_scope, session.region)
                build_facts = await rt.build_db.read(creds, generated.probe["sql"])          # 12
                if build_facts.identity != [expected]:
                    raise steps.alarm(build["build_id"], session, "sql")
                row = await live_db_of(rt).latest(parameters["series"], session.walls)      # 13
        except TimeoutError:
            raise IfpError(504, "query_timeout", clients.TIMEOUT_MESSAGE) from None
        if row is not None and not session.sees(row["walls"] or []):
            log_event("live_wall_alarm", "error", ids={"build_id": build["build_id"], "session_id": session.sid})
            row = None
        if row is not None and row["subject_id"] in shaping.restricted_ids(resolved["restricted_entities"]):
            row = None                                                                        # 14, not counted
        envelope_id = ids.new_id("env")
        facts = [] if row is None else [live_fact(row, envelope_id=envelope_id, stamps=build_facts.stamps,
                                                  fresh_seconds=settings.live_fresh_seconds, at=now())]
        withheld = build_facts.items_outside_view
        if withheld is None:
            withheld = int(build.get("items_outside_view") or 0)
        notice = bool(resolved["standing_restriction_notice"])
        envelope = sign_envelope({                                                            # 15
            "envelope_id": envelope_id, "kind": "live", "cell": settings.ifp_cell, "region": settings.ifp_region,
            "signer": INSTANCE, "issued_at": ts(now()), "session_id": session.sid, "run_id": session.run,
            "audit_ref": opened,
            "operation": {"contract": contract, "name": OPERATION, "template_version": "platform", "surface": surface},
            "build": {"build_id": build["build_id"], "manifest_ref": "sha256:" + build["manifest_sha256"],
                      "projection": build["projection"], "wall_scope": build["wall_scope"],
                      "synthetic": build["synthetic"], "resident": build["resident"],
                      "built_at": build["published_at"]},
            "time_pair": {"mode": build["time_mode"], "as_of": build["as_of"], "known_at": build["known_at"]},
            "versions": generated.versions(contract),
            "facts": [dict(fact, marks=[], provenance=dict(fact["provenance"], walls=None)) for fact in facts],
            "withheld": {"items_outside_view": withheld, "standing_restriction_notice": notice},
            "truncated": False,
            "origin": None,
            "completion": None,   # from branch 45 (tokens.md 4.3): no slot, no traversal
            "engine": None,
        })
    except Exception as exc:
        error = exc if isinstance(exc, IfpError) else IfpError(500, "internal_error", INTERNAL_MESSAGE)
        if error is not exc:
            log_event("internal_error", "error", ids={"build_id": state["build_id"]}, exception=type(exc).__name__)
        try:
            await rt.audit.closed(opened, "query.closed", outcome=api._outcome(error), reason_code=error.code,
                                  ids={"build_id": state["build_id"], "decision_id": state["decision_id"]},
                                  fields=api._closed_fields(kind="live", template_version="platform", started=started))
        except IfpError:
            pass  # the refusal stands; the opened event without its pair is found by verify
        error.audit_ref = opened
        raise error from None
    await rt.audit.closed(                                                                    # 16
        opened, "query.closed", ids={"build_id": state["build_id"], "decision_id": state["decision_id"]},
        fields=api._closed_fields(envelope_id=envelope_id, kind="live", fact_count=len(facts), truncated=False,
                                  template_version="platform", started=started, notice=notice),
        payloads=[{"kind": "envelope", "json": envelope, "subjects": []}])
    return envelope

