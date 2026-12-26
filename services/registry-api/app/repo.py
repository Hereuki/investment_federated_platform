"""The state of the registry and every change of it, as SQL on one connection.

Each function runs inside the transaction of its caller (app.db.Database.transaction) and
raises IfpError for a refusal; the caller's block then rolls everything back. No function
here writes an audit event or commits.

How concurrent changes are kept apart (isolation READ COMMITTED):
- a change of a build starts with SELECT ... FOR UPDATE on the build's row, so two changes of
  one build happen one after the other, and the second sees what the first did;
- a claim takes a transaction-level advisory lock, so two claims never look at the queue at
  the same moment;
- an idle slot is taken with FOR UPDATE SKIP LOCKED, so two reservations never take one slot;
- the Neo4j pool (drawing 07, from branch 44) is the rows of reg.slot with pool 'neo4j' and
  follows the same rules as the Ontop pool (until branch 54); a build that goes to both pools
  locks its Ontop slot row before its Neo4j slot row;
- restriction changes lock the one row of reg.cell_state;
- the unique indexes of the migration hold whatever this code does: one live standing build
  per projection and scope, one build per slot, one claimed request, one open request per key.

Lock order: advisory lock, then the row of the build the change is about, then its request
row, then its slot row. Only a switch takes a second build: after its own build and slot it
locks the live build it replaces, and then that build's slot. No two changes can wait for each
other in a circle: every change locks a build row before that build's slot row, and the build
a switch locks second is live, so it is never the own build of another switch (a build is
switched from `testing` or `previous`).
"""

from __future__ import annotations

import datetime

import psycopg
from psycopg.types.json import Jsonb

import hashlib

from ifp_common import ids
from ifp_common.errors import NOT_FOUND_MESSAGE, IfpError
from ifp_common.walls import WallScope

from app.manifest import ManifestFacts
from app.policy import Policy

ENGINE_POOLS = {"ontop": ("ontop",), "both": ("ontop", "neo4j"), "neo4j": ("neo4j",)}

# Transaction-level advisory locks: (LOCK_SPACE, n). The migration lock is the single key 7802.
LOCK_SPACE = 7802
LOCK_CLAIM = 1
LOCK_REQUESTER = 2  # second key: hashtext(requested_by)

BUILD_COLUMNS = (
    "b.build_id, b.projection, b.wall_scope, b.walls, b.region, b.kind, b.time_mode, b.as_of, b.known_at, "
    "b.cutoff, b.status, b.slot_no, b.manifest_sha256, b.synthetic, b.resident, b.items_outside_view, "
    "b.sources_left_out, b.request_id, b.created_at, b.published_at, b.live_at, b.retired_at, b.expires_at, "
    "b.failure_code, b.graph_slot_no"
)
# The two pools (drawing 07): the build column that names the build's slot of each pool.
POOLS = {"ontop": "slot_no", "neo4j": "graph_slot_no"}
REQUEST_SELECT = (
    "SELECT r.request_id, r.projection, r.wall_scope, r.kind, r.time_mode, r.as_of, r.known_at, r.requested_by, "
    "r.reason, r.requested_at, r.status, r.claimed_at, r.finished_at, r.build_id, r.refusal_code, "
    "b.status AS build_status, b.failure_code AS failure_code "
    "FROM reg.build_request r LEFT JOIN reg.build b ON b.build_id = r.build_id "
)
DAY = datetime.timedelta(hours=24)


def not_found() -> IfpError:
    return IfpError(404, "not_found", NOT_FOUND_MESSAGE)


def conflict(code: str, message: str) -> IfpError:
    return IfpError(409, code, message)


BUILD_STATE_MESSAGE = "The build is not in a state that allows this step."
SLOT_STATE_MESSAGE = "The slot is not in a state that allows this step."


def derived_id(prefix: str, *parts: str) -> str:
    """An id that is the same when the same change is tried again: prefix + 32 hex of the
    SHA-256 over the parts. Used where the registry writes the audit event of a new row
    (a restriction, a request by a service): a call that is repeated after its transaction
    was rolled back makes the same row, so its event is the same event (app.api.audited)."""
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
    return f"{prefix}_{digest[:32]}"


async def _one(conn, query: str, params=()) -> dict | None:
    cursor = await conn.execute(query, params)
    return await cursor.fetchone()


async def _all(conn, query: str, params=()) -> list[dict]:
    cursor = await conn.execute(query, params)
    return await cursor.fetchall()


async def _lock_build(conn, build_id: str) -> dict:
    row = await _one(conn, f"SELECT {BUILD_COLUMNS} FROM reg.build b WHERE b.build_id = %s FOR UPDATE", (build_id,))
    if row is None:
        raise not_found()
    return row


async def _build(conn, build_id: str) -> dict:
    return await _one(conn, f"SELECT {BUILD_COLUMNS} FROM reg.build b WHERE b.build_id = %s", (build_id,))


async def _request(conn, request_id: str) -> dict | None:
    return await _one(conn, REQUEST_SELECT + "WHERE r.request_id = %s", (request_id,))


# ------------------------------------------------------------------ reads


async def live_builds(conn, scope_id: str) -> list[dict]:
    """The live standing builds whose wall scope EQUALS scope_id (5.1)."""
    return await _all(
        conn,
        f"SELECT {BUILD_COLUMNS} FROM reg.build b "
        "WHERE b.status = 'live' AND b.kind = 'standing' AND b.wall_scope = %s ORDER BY b.projection",
        (scope_id,),
    )


async def resolve(conn, projection: str, scope_id: str, time_pair: dict, now: datetime.datetime) -> dict | None:
    """The build to answer from (5.2), in ONE statement: a reader sees the build that is live
    at the moment of its snapshot - the old one or the new one, never none during a switch."""
    if time_pair["mode"] == "latest":
        return await _one(
            conn,
            f"SELECT {BUILD_COLUMNS} FROM reg.build b "
            "WHERE b.status = 'live' AND b.kind = 'standing' AND b.time_mode = 'latest' "
            "AND b.projection = %s AND b.wall_scope = %s",
            (projection, scope_id),
        )
    return await _one(
        conn,
        f"SELECT {BUILD_COLUMNS} FROM reg.build b "
        "WHERE b.status = 'live' AND b.kind = 'requested' AND b.time_mode = 'fixed' "
        "AND b.projection = %s AND b.wall_scope = %s AND b.as_of = %s AND b.known_at = %s AND b.expires_at > %s "
        "ORDER BY b.live_at DESC, b.build_id DESC LIMIT 1",
        (projection, scope_id, time_pair["as_of"], time_pair["known_at"], now),
    )


async def last_restriction_change(conn) -> datetime.datetime | None:
    row = await _one(conn, "SELECT last_restriction_change_at FROM reg.cell_state")
    return row["last_restriction_change_at"] if row else None


async def restrictions(conn, *, with_removed: bool) -> list[dict]:
    return await _all(
        conn,
        "SELECT restriction_id, entities, reason_code, added_at, added_by, add_approved_by, removed_at, "
        "removed_by, remove_approved_by FROM reg.restriction "
        + ("" if with_removed else "WHERE removed_at IS NULL ")
        + "ORDER BY added_at, restriction_id",
    )


def _wall_filter(scope: WallScope | None) -> tuple[str, list]:
    """The wall rule of section 4 as SQL: the build's walls are all among the walls of the
    scope. No scope (the builder) and the all-walls scope see every build."""
    if scope is None or scope.all_walls:
        return "", []
    return " AND b.walls <@ %s::text[]", [sorted(scope.walls)]


async def list_builds(conn, *, scope: WallScope | None, statuses: list[str], projection: str | None,
                      kind: str | None, limit: int, after: tuple[datetime.datetime, str] | None) -> list[dict]:
    """Builds, newest first, at most limit + 1 (the extra one says that a next page exists)."""
    where, params = _wall_filter(scope)
    if statuses:
        where += " AND b.status = ANY(%s)"
        params.append(statuses)
    if projection is not None:
        where += " AND b.projection = %s"
        params.append(projection)
    if kind is not None:
        where += " AND b.kind = %s"
        params.append(kind)
    if after is not None:
        where += " AND (b.created_at, b.build_id) < (%s, %s)"
        params.extend(after)
    params.append(limit + 1)
    return await _all(
        conn,
        f"SELECT {BUILD_COLUMNS} FROM reg.build b WHERE true{where} "
        "ORDER BY b.created_at DESC, b.build_id DESC LIMIT %s",
        params,
    )


async def get_build(conn, build_id: str, scope: WallScope | None) -> dict | None:
    """One build with its manifest; None if unknown or outside the wall filter."""
    where, params = _wall_filter(scope)
    return await _one(
        conn,
        f"SELECT {BUILD_COLUMNS}, b.manifest FROM reg.build b WHERE b.build_id = %s{where}",
        [build_id, *params],
    )


async def slots(conn, pool: str | None = None) -> list[dict]:
    """Every slot (of one pool, or of both), with the walls of the build it serves (for the wall
    filter). Ordered by pool (ontop first, until branch 54), then number."""
    where, params = ("WHERE s.pool = %s ", [pool]) if pool else ("", [])
    return await _all(
        conn,
        "SELECT s.pool, s.slot_no, s.state, s.build_id, s.generation, s.updated_at, b.walls AS build_walls "
        f"FROM reg.slot s LEFT JOIN reg.build b ON b.build_id = s.build_id {where}"
        "ORDER BY s.pool = 'neo4j', s.slot_no",
        params,
    )


async def get_request(conn, request_id: str) -> dict | None:
    return await _request(conn, request_id)


async def list_requests(conn, *, statuses: list[str], kind: str | None, requested_by: str | None,
                        projection: str | None, wall_scope: str | None, as_of: datetime.date | None,
                        known_at: datetime.datetime | None, limit: int,
                        after: tuple[datetime.datetime, str] | None) -> list[dict]:
    where, params = "", []
    for column, value in (("r.kind", kind), ("r.requested_by", requested_by), ("r.projection", projection),
                          ("r.wall_scope", wall_scope), ("r.as_of", as_of), ("r.known_at", known_at)):
        if value is not None:
            where += f" AND {column} = %s"
            params.append(value)
    if statuses:
        where += " AND r.status = ANY(%s)"
        params.append(statuses)
    if after is not None:
        where += " AND (r.requested_at, r.request_id) < (%s, %s)"
        params.extend(after)
    params.append(limit + 1)
    return await _all(
        conn,
        REQUEST_SELECT + f"WHERE true{where} ORDER BY r.requested_at DESC, r.request_id DESC LIMIT %s",
        params,
    )


async def tables(conn) -> dict:
    """What the command line prints: every build, slot and unfinished request."""
    return {
        "builds": await _all(conn, f"SELECT {BUILD_COLUMNS} FROM reg.build b ORDER BY b.created_at, b.build_id"),
        "slots": await slots(conn),
        "queue": await _all(conn, REQUEST_SELECT + "WHERE r.status IN ('queued', 'claimed') "
                                                   "ORDER BY r.requested_at, r.request_id"),
    }


# ------------------------------------------------------------------ the queue


async def _idle_slots(conn, pool: str = "ontop") -> int:
    return (await _one(conn, "SELECT count(*) AS n FROM reg.slot WHERE pool = %s AND state = 'idle'", (pool,)))["n"]


async def _idle_in_pools(conn, engines) -> int:
    """The idle slots a build of these engines can count on: the fewest of its pools."""
    return min([await _idle_slots(conn, pool) for pool in engines] or [0])


async def _requested_since(conn, requested_by: str, since: datetime.datetime, *, without: str | None = None) -> int:
    """Requests of kind requested by this requester after `since`."""
    row = await _one(
        conn,
        "SELECT count(*) AS n FROM reg.build_request "
        "WHERE kind = 'requested' AND requested_by = %s AND requested_at > %s AND request_id IS DISTINCT FROM %s",
        (requested_by, since, without),
    )
    return row["n"]


async def queue_request(conn, *, projection: str, wall_scope: str, kind: str, time_mode: str,
                        as_of: datetime.date | None, known_at: datetime.datetime | None, requested_by: str,
                        reason: str, only_if_no_live_build: bool, rebuild_if_older_than_seconds: int | None,
                        cap_per_day: int, now: datetime.datetime,
                        engines: tuple[str, ...] = ("ontop",)) -> tuple[dict, bool]:
    """Put a build in the queue (5.6). Returns (request, existing): existing is True when no
    row was made because an open request, or the live build's request, answers the call.
    The requested-build rule holds per pool: every pool the build goes to has 2 idle slots."""
    if kind == "standing":
        if only_if_no_live_build:
            live = await _one(
                conn,
                "SELECT b.request_id, b.published_at FROM reg.build b "
                "WHERE b.status = 'live' AND b.kind = 'standing' AND b.time_mode = 'latest' "
                "AND b.projection = %s AND b.wall_scope = %s",
                (projection, wall_scope),
            )
            if live is not None and live["request_id"] is not None:
                too_old = (
                    rebuild_if_older_than_seconds is not None
                    and live["published_at"] < now - datetime.timedelta(seconds=rebuild_if_older_than_seconds)
                )
                if not too_old:
                    return await _request(conn, live["request_id"]), True
    else:
        # One person's requests are counted one after the other.
        await conn.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", (LOCK_SPACE + LOCK_REQUESTER, requested_by))

    open_request = await _one(
        conn,
        REQUEST_SELECT + "WHERE r.status IN ('queued', 'claimed') AND r.projection = %s AND r.wall_scope = %s "
        "AND r.kind = %s AND r.as_of IS NOT DISTINCT FROM %s AND r.known_at IS NOT DISTINCT FROM %s",
        (projection, wall_scope, kind, as_of, known_at),
    )
    if open_request is not None:
        return open_request, True

    if kind == "requested":
        live = await _one(
            conn,
            "SELECT b.request_id FROM reg.build b WHERE b.status = 'live' AND b.kind = 'requested' "
            "AND b.projection = %s AND b.wall_scope = %s AND b.as_of = %s AND b.known_at = %s AND b.expires_at > %s "
            "ORDER BY b.live_at DESC LIMIT 1",
            (projection, wall_scope, as_of, known_at, now),
        )
        if live is not None and live["request_id"] is not None:
            return await _request(conn, live["request_id"]), True
        # The two early refusals: no row is made.
        if await _requested_since(conn, requested_by, now - DAY) >= cap_per_day:
            raise IfpError(429, "queue_cap_reached",
                           "This person has asked for the daily number of views for an earlier date already.")
        if await _idle_in_pools(conn, engines) < 2:
            raise IfpError(503, "no_free_slot", "No slot is free for a view for an earlier date. Try again later.")

    if kind == "standing":
        # The registry writes the audit event of this row (5.6). The id is derived from what is
        # asked for and from how many requests for the same build came before (rows are never
        # deleted), so a repeat of a call whose transaction was rolled back makes the same id.
        earlier = await _one(
            conn,
            "SELECT count(*) AS n FROM reg.build_request WHERE projection = %s AND wall_scope = %s AND kind = %s",
            (projection, wall_scope, kind),
        )
        request_id = derived_id("req", "build_request", projection, wall_scope, kind, str(earlier["n"]))
    else:
        request_id = ids.new_id("req")
    made = await _one(
        conn,
        "INSERT INTO reg.build_request (request_id, projection, wall_scope, time_mode, as_of, known_at, kind, "
        "requested_by, reason, requested_at, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued') "
        "ON CONFLICT DO NOTHING RETURNING request_id",
        (request_id, projection, wall_scope, time_mode, as_of, known_at, kind, requested_by, reason, now),
    )
    if made is None:
        # Another call queued the same build while this one waited for it: that one answers.
        open_request = await _one(
            conn,
            REQUEST_SELECT + "WHERE r.status IN ('queued', 'claimed') AND r.projection = %s AND r.wall_scope = %s "
            "AND r.kind = %s AND r.as_of IS NOT DISTINCT FROM %s AND r.known_at IS NOT DISTINCT FROM %s",
            (projection, wall_scope, kind, as_of, known_at),
        )
        if open_request is None:
            raise conflict("build_state_conflict", "The same build was queued and finished at this moment. Ask again.")
        return open_request, True
    return await _request(conn, request_id), False


async def claim(conn, policy: Policy, now: datetime.datetime, engine_of=lambda projection: "ontop") -> dict | None:
    """The builder takes the next request (5.8). None when the queue is empty. engine_of:
    projection -> its engine (ontop, both, neo4j); the answer names it, and free_slots counts the
    idle slots of the pools it publishes to."""
    await conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (LOCK_SPACE, LOCK_CLAIM))
    resumed = True
    request = await _one(conn, REQUEST_SELECT + "WHERE r.status = 'claimed' ORDER BY r.claimed_at LIMIT 1")
    if request is None:
        resumed = False
        while True:
            queued = await _one(
                conn,
                "SELECT request_id, wall_scope FROM reg.build_request WHERE status = 'queued' "
                "ORDER BY (kind = 'standing') DESC, requested_at, request_id LIMIT 1 FOR UPDATE",
            )
            if queued is None:
                return None
            scope = policy.scope(queued["wall_scope"])
            if scope is None or scope.all_walls:
                # Queued under other policy data (another image): there is nothing to build it for.
                await conn.execute(
                    "UPDATE reg.build_request SET status = 'refused', refusal_code = 'unknown_scope', "
                    "finished_at = %s WHERE request_id = %s",
                    (now, queued["request_id"]),
                )
                continue
            break
        build_id = ids.new_id("b")
        await conn.execute(
            "INSERT INTO reg.build (build_id, projection, wall_scope, walls, region, kind, time_mode, as_of, "
            "known_at, status, request_id, created_at) "
            "SELECT %s, projection, wall_scope, %s::text[], %s, kind, time_mode, as_of, known_at, 'building', "
            "request_id, %s FROM reg.build_request WHERE request_id = %s",
            (build_id, sorted(scope.walls), scope.region, now, queued["request_id"]),
        )
        await conn.execute(
            "UPDATE reg.build_request SET status = 'claimed', claimed_at = %s, build_id = %s WHERE request_id = %s",
            (now, build_id, queued["request_id"]),
        )
        request = await _request(conn, queued["request_id"])
    build = await _build(conn, request["build_id"])
    requested_today = 0
    if request["kind"] == "requested":
        requested_today = await _requested_since(conn, request["requested_by"], now - DAY,
                                                 without=request["request_id"])
    engine = engine_of(build["projection"])
    free = min([await _idle_slots(conn, pool) for pool in ENGINE_POOLS[engine]])
    return {
        "request": request,
        "build_id": build["build_id"],
        "walls": sorted(build["walls"]),
        "region": build["region"],
        "engine": engine,
        "state": {"free_slots": free, "requested_today": requested_today, "engine": engine},
        "resumed": resumed,
    }


async def refuse(conn, request_id: str, refusal_code: str, now: datetime.datetime) -> dict:
    """The policy engine said no (5.9): the request is refused, its build failed and retired."""
    seen = await _one(conn, "SELECT status, build_id FROM reg.build_request WHERE request_id = %s", (request_id,))
    if seen is None:
        raise not_found()
    if seen["status"] != "claimed":
        raise conflict("request_not_claimed", "The request is not claimed.")
    build = await _lock_build(conn, seen["build_id"])
    locked = await _one(conn, "SELECT status FROM reg.build_request WHERE request_id = %s FOR UPDATE", (request_id,))
    if locked["status"] != "claimed":
        raise conflict("request_not_claimed", "The request is not claimed.")
    if build["status"] != "building":
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    await conn.execute(
        "UPDATE reg.build SET status = 'failed', failure_code = %s, retired_at = %s WHERE build_id = %s",
        (refusal_code, now, build["build_id"]),
    )
    await conn.execute(
        "UPDATE reg.build_request SET status = 'refused', refusal_code = %s, finished_at = %s WHERE request_id = %s",
        (refusal_code, now, request_id),
    )
    return await _request(conn, request_id)


# ------------------------------------------------------------------ slots


async def reserve_slot(conn, build_id: str, now: datetime.datetime, pool: str = "ontop",
                       engines_of=lambda projection: ("ontop",)) -> dict:
    """Give the build the idle slot with the lowest number of one pool (5.10). A build of two
    pools reserves one after the other: the first moves it to testing, the second finds it there.
    `engines_of`: projection -> the pools it publishes to (REGISTRY_ENGINE_<PROJECTION>)."""
    build = await _lock_build(conn, build_id)
    column = POOLS[pool]
    if pool not in engines_of(build["projection"]):
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    first = build["status"] == "building"
    second = build["status"] == "testing" and build[column] is None
    rollback = build["status"] == "previous" and build[column] is None
    if not (first or second or rollback):
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    # SKIP LOCKED: a slot another reservation is taking at this moment is not looked at, so
    # two reservations get two slots, and neither waits for the other.
    slot = await _one(
        conn,
        "SELECT slot_no FROM reg.slot WHERE pool = %s AND state = 'idle' ORDER BY slot_no LIMIT 1 "
        "FOR UPDATE SKIP LOCKED",
        (pool,),
    )
    if slot is None:
        raise conflict("no_free_slot", "No slot is free. Try again later.")
    taken = await _one(
        conn,
        "UPDATE reg.slot SET state = 'assigned', build_id = %s, generation = generation + 1, updated_at = %s "
        "WHERE pool = %s AND slot_no = %s AND state = 'idle' RETURNING slot_no, generation",
        (build_id, now, pool, slot["slot_no"]),
    )
    await conn.execute(
        f"UPDATE reg.build SET {column} = %s, "
        "status = CASE WHEN status = 'building' THEN 'testing' ELSE status END WHERE build_id = %s",
        (taken["slot_no"], build_id),
    )
    return {**taken, "pool": pool}


async def release_slot(conn, slot_no: int, now: datetime.datetime, pool: str = "ontop") -> dict:
    """A slot becomes idle (5.13): a drained slot, or a slot that was reserved for a rollback
    that is not carried out (state `assigned`, its build `previous`).

    The slot of a build that answers questions is never released: a live standing build, or a
    live requested build that has not expired, keeps its slot whatever the slot's state is.
    The build row is locked before the slot row, like everywhere else.
    """
    column = POOLS[pool]
    seen = await _one(conn, "SELECT state, build_id FROM reg.slot WHERE pool = %s AND slot_no = %s", (pool, slot_no))
    if seen is None:
        raise not_found()
    if seen["build_id"] is None:
        raise conflict("slot_state_conflict", SLOT_STATE_MESSAGE)  # idle already
    build = await _lock_build(conn, seen["build_id"])
    slot = await _one(conn, "SELECT slot_no, state, build_id FROM reg.slot WHERE pool = %s AND slot_no = %s FOR UPDATE",
                      (pool, slot_no))
    if slot["build_id"] != build["build_id"]:
        # Released (and maybe taken by another build) while this call waited for the build row.
        raise conflict("slot_state_conflict", SLOT_STATE_MESSAGE)
    answers_questions = build["status"] == "live" and (build["kind"] == "standing" or build["expires_at"] > now)
    rollback_given_up = slot["state"] == "assigned" and build["status"] == "previous"
    if answers_questions or not (slot["state"] == "draining" or rollback_given_up):
        raise conflict("slot_state_conflict", SLOT_STATE_MESSAGE)
    if rollback_given_up:
        # The tables know one way to idle: through draining. No question was ever sent to this
        # slot for this build (the build was not live), so there is nothing to wait for.
        await conn.execute("UPDATE reg.slot SET state = 'draining', updated_at = %s WHERE pool = %s AND slot_no = %s",
                           (now, pool, slot_no))
    await conn.execute(
        f"UPDATE reg.build SET {column} = NULL WHERE build_id = %s AND {column} = %s", (build["build_id"], slot_no)
    )
    return await _one(
        conn,
        "UPDATE reg.slot SET state = 'idle', build_id = NULL, generation = generation + 1, updated_at = %s "
        "WHERE pool = %s AND slot_no = %s RETURNING slot_no, generation",
        (now, pool, slot_no),
    )


async def _drain_slot_of(conn, build: dict, now: datetime.datetime) -> None:
    """The build's slot in each pool starts to drain (the Ontop row first, as everywhere)."""
    for pool, column in POOLS.items():
        if build.get(column) is not None:
            await conn.execute(
                "UPDATE reg.slot SET state = 'draining', updated_at = %s "
                "WHERE pool = %s AND slot_no = %s AND build_id = %s AND state = 'assigned'",
                (now, pool, build[column], build["build_id"]),
            )


# ------------------------------------------------------------------ builds


async def lock_build_for_publish(conn, build_id: str, *, rollback: bool, engines_of=lambda projection: ("ontop",)) -> dict:
    """The build row, locked, if it may be published now: testing, or - for a rollback - a
    previous build that has a reserved slot. A build that never reached its tests is refused.

    "A reserved slot" is a slot in state `assigned` that names this build. The slot a previous
    build still holds while it drains is not one: the builder is about to release it, and a
    build made live on it would lose its slot. The row returned carries "slot_generation".
    """
    build = await _lock_build(conn, build_id)
    if build["status"] != ("previous" if rollback else "testing"):
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    # Every pool of the build holds a reserved slot for it (drawing 07: both while its agent
    # switches); a build of the Neo4j pool has its complete membership record.
    generations = []
    engines = engines_of(build["projection"])
    for pool in ("ontop", "neo4j"):
        if pool not in engines:
            continue
        column = POOLS[pool]
        slot = None
        if build[column] is not None:
            slot = await _one(
                conn,
                "SELECT state, generation FROM reg.slot WHERE pool = %s AND slot_no = %s AND build_id = %s FOR UPDATE",
                (pool, build[column], build_id),
            )
        if slot is None or slot["state"] != "assigned":
            raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
        generations.append(slot["generation"])
    membership_count = None
    if build["graph_slot_no"] is not None:
        record = await _one(conn, "SELECT count FROM reg.build_member_set WHERE build_id = %s", (build_id,))
        if record is None:
            raise conflict("membership_missing", "The build has no membership record.")
        membership_count = record["count"]
    # One number for one pool (as before); "<ontop>/<neo4j>" for two.
    generation = generations[0] if len(generations) == 1 else "/".join(str(g) for g in generations)
    return {**build, "slot_generation": generation, "membership_count": membership_count}


async def switch(conn, build: dict, manifest: dict, sha256: str, facts: ManifestFacts, *, ttl_hours: int,
                 now: datetime.datetime) -> tuple[dict, dict | None]:
    """Make the locked build live (5.11). Returns (the build, what it replaced or None).

    The old build is set to previous and the new one to live in this one transaction; until
    it commits every reader still gets the old build.
    """
    replaced = None
    if build["kind"] == "standing":
        old = await _one(
            conn,
            "SELECT build_id, slot_no, graph_slot_no FROM reg.build WHERE status = 'live' AND time_mode = 'latest' "
            "AND projection = %s AND wall_scope = %s AND build_id <> %s FOR UPDATE",
            (build["projection"], build["wall_scope"], build["build_id"]),
        )
        if old is not None:
            await conn.execute("UPDATE reg.build SET status = 'previous' WHERE build_id = %s", (old["build_id"],))
            await _drain_slot_of(conn, old, now)
            replaced = {"build_id": old["build_id"], "slot_no": old["slot_no"],
                        "graph_slot_no": old["graph_slot_no"]}
    expires_at = now + datetime.timedelta(hours=ttl_hours) if build["kind"] == "requested" else None
    try:
        await conn.execute(
            "UPDATE reg.build SET status = 'live', as_of = %s, known_at = %s, cutoff = %s, synthetic = %s, "
            "resident = %s, items_outside_view = %s, sources_left_out = %s, manifest = %s, manifest_sha256 = %s, "
            "published_at = %s, live_at = %s, expires_at = %s WHERE build_id = %s",
            (facts.as_of, facts.known_at, facts.cutoff, facts.synthetic, facts.resident, facts.items_outside_view,
             Jsonb(facts.sources_left_out), Jsonb(manifest), sha256, facts.published_at, now, expires_at,
             build["build_id"]),
        )
    except psycopg.errors.UniqueViolation:
        # Another build of the same projection and scope went live at this very moment.
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE) from None
    if build["request_id"] is not None:
        await conn.execute(
            "UPDATE reg.build_request SET status = 'done', finished_at = %s WHERE request_id = %s AND status = 'claimed'",
            (now, build["request_id"]),
        )
    return await _build(conn, build["build_id"]), replaced


async def fail(conn, build_id: str, failure_code: str, now: datetime.datetime) -> dict:
    """The build failed (5.12). The live build is not touched. Safe to repeat."""
    build = await _lock_build(conn, build_id)
    if build["status"] == "failed":
        return build
    if build["status"] not in ("building", "testing"):
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    await conn.execute(
        "UPDATE reg.build SET status = 'failed', failure_code = %s WHERE build_id = %s", (failure_code, build_id)
    )
    await _drain_slot_of(conn, build, now)
    if build["request_id"] is not None:
        await conn.execute(
            "UPDATE reg.build_request SET status = 'failed', finished_at = %s "
            "WHERE request_id = %s AND status = 'claimed'",
            (now, build["request_id"]),
        )
    return await _build(conn, build_id)


async def expire(conn, build_id: str, now: datetime.datetime) -> dict:
    """End the life of a live requested build now (5.14)."""
    build = await _lock_build(conn, build_id)
    if build["status"] != "live" or build["kind"] != "requested":
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    await conn.execute(
        "UPDATE reg.build SET expires_at = LEAST(expires_at, %s) WHERE build_id = %s", (now, build_id)
    )
    return await _build(conn, build_id)


async def due_for_retire(conn, now: datetime.datetime) -> list[dict]:
    """What the builder must remove (5.14). The slot of an expired requested build is set to
    draining here."""
    await conn.execute(
        "UPDATE reg.slot s SET state = 'draining', updated_at = %s FROM reg.build b "
        "WHERE s.build_id = b.build_id AND s.state = 'assigned' AND b.status = 'live' "
        "AND b.kind = 'requested' AND b.expires_at <= %s",
        (now, now),
    )
    return await _all(
        conn,
        f"SELECT {BUILD_COLUMNS} FROM reg.build b WHERE "
        "(b.status = 'failed' AND b.retired_at IS NULL) "
        "OR (b.status = 'previous' AND EXISTS (SELECT 1 FROM reg.build n WHERE n.status = 'previous' "
        "    AND n.projection = b.projection AND n.wall_scope = b.wall_scope "
        "    AND (n.live_at, n.build_id) > (b.live_at, b.build_id))) "
        "OR (b.status = 'live' AND b.kind = 'requested' AND b.expires_at <= %s) "
        "ORDER BY b.created_at, b.build_id",
        (now,),
    )


async def retire(conn, build_id: str, now: datetime.datetime) -> dict:
    """The builder removed the build's files and schema (5.14). Safe to repeat."""
    build = await _lock_build(conn, build_id)
    if build["status"] == "retired" or (build["status"] == "failed" and build["retired_at"] is not None):
        return build
    if build["status"] == "live" and (build["kind"] == "standing" or build["expires_at"] > now):
        raise conflict("build_is_live", "The build is live.")
    if build["status"] in ("building", "testing"):
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    if build["slot_no"] is not None or build["graph_slot_no"] is not None:
        raise conflict("slot_state_conflict", "The build still holds a slot.")
    await conn.execute(
        "UPDATE reg.build SET retired_at = %s, status = CASE WHEN status = 'failed' THEN 'failed' ELSE 'retired' END "
        "WHERE build_id = %s",
        (now, build_id),
    )
    return await _build(conn, build_id)


# ------------------------------------------------------------------ restrictions


async def _lock_restrictions(conn) -> None:
    """One restriction change at a time: the one row of reg.cell_state is locked."""
    row = await _one(conn, "SELECT one_row FROM reg.cell_state FOR UPDATE")
    if row is None:
        raise RuntimeError("reg.cell_state has no row; the start makes it")


async def _approval_unused(conn, approval_id: str) -> None:
    used = await _one(
        conn,
        "SELECT 1 AS used FROM reg.restriction WHERE add_approval_id = %s OR remove_approval_id = %s LIMIT 1",
        (approval_id, approval_id),
    )
    if used is not None:
        raise conflict("approval_already_used", "This approval was used already.")


async def _restriction(conn, restriction_id: str) -> dict | None:
    return await _one(
        conn,
        "SELECT restriction_id, entities, reason_code, added_at, added_by, add_approved_by, removed_at, "
        "removed_by, remove_approved_by FROM reg.restriction WHERE restriction_id = %s",
        (restriction_id,),
    )


async def _touch_restrictions(conn, now: datetime.datetime) -> None:
    await conn.execute(
        "UPDATE reg.cell_state SET last_restriction_change_at = "
        "GREATEST(%s, COALESCE(last_restriction_change_at, %s))",
        (now, now),
    )


async def add_restriction(conn, *, entities: list[dict], reason_code: str, approval_id: str, requested_by: str,
                          approved_by: str, now: datetime.datetime) -> dict:
    await _lock_restrictions(conn)
    await _approval_unused(conn, approval_id)
    # One approval adds one restriction, so the id is derived from the approval: a call that is
    # repeated after its transaction was rolled back makes the same row and the same event.
    restriction_id = derived_id("rst", "restriction", approval_id)
    await conn.execute(
        "INSERT INTO reg.restriction (restriction_id, entities, reason_code, added_at, added_by, add_approved_by, "
        "add_approval_id) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (restriction_id, Jsonb(entities), reason_code, now, requested_by, approved_by, approval_id),
    )
    await _touch_restrictions(conn, now)
    return await _restriction(conn, restriction_id)


async def remove_restriction(conn, *, restriction_id: str, approval_id: str, requested_by: str, approved_by: str,
                             now: datetime.datetime) -> dict:
    await _lock_restrictions(conn)
    await _approval_unused(conn, approval_id)
    restriction = await _restriction(conn, restriction_id)
    if restriction is None:
        raise not_found()
    if restriction["removed_at"] is not None:
        raise conflict("restriction_not_active", "The restriction is not in force any more.")
    await conn.execute(
        "UPDATE reg.restriction SET removed_at = %s, removed_by = %s, remove_approved_by = %s, "
        "remove_approval_id = %s WHERE restriction_id = %s",
        (now, requested_by, approved_by, approval_id, restriction_id),
    )
    await _touch_restrictions(conn, now)
    return await _restriction(conn, restriction_id)


# ------------------------------------------------------------------ the membership record (drawing 07)


def membership_sha256(entity_ids: list[str]) -> str:
    """SHA-256 of the ids joined by one line feed, UTF-8 (5.16)."""
    return hashlib.sha256("\n".join(entity_ids).encode("utf-8")).hexdigest()


async def write_membership(conn, build_id: str, entity_ids: list[str], count: int, sha256: str,
                           now: datetime.datetime) -> dict:
    """5.16: write the build's entity ids once. The same ids again: 200, nothing changes."""
    if entity_ids != sorted(set(entity_ids)) or count != len(entity_ids) or sha256 != membership_sha256(entity_ids):
        raise IfpError(422, "membership_mismatch", "The ids are not sorted and unique, or the count or hash does not match.")
    build = await _lock_build(conn, build_id)
    recorded = await _one(conn, "SELECT count, sha256 FROM reg.build_member_set WHERE build_id = %s", (build_id,))
    if recorded is not None:
        if recorded["sha256"] == sha256 and recorded["count"] == count:
            return {"build_id": build_id, "count": count, "sha256": sha256}
        raise conflict("membership_already_recorded", "The membership record of this build was written before.")
    if build["status"] not in ("building", "testing"):
        raise conflict("build_state_conflict", BUILD_STATE_MESSAGE)
    if entity_ids:
        await conn.execute(
            "INSERT INTO reg.build_membership (build_id, entity_id) SELECT %s, unnest(%s::text[])",
            (build_id, entity_ids),
        )
    await conn.execute(
        "INSERT INTO reg.build_member_set (build_id, count, sha256, recorded_at) VALUES (%s, %s, %s, %s)",
        (build_id, count, sha256, now),
    )
    return {"build_id": build_id, "count": count, "sha256": sha256}


async def restricted_membership(conn, build_ids: list[str]) -> dict[str, bool | None]:
    """5.17: for each build, True if its membership record holds an entity of a restriction in
    force, False if not, None if it has no record."""
    rows = await _all(
        conn,
        "SELECT s.build_id, EXISTS ("
        "  SELECT 1 FROM reg.restriction r, jsonb_array_elements(r.entities) AS e, reg.build_membership m "
        "  WHERE r.removed_at IS NULL AND m.build_id = s.build_id AND m.entity_id = e->>'id') AS holds "
        "FROM reg.build_member_set s WHERE s.build_id = ANY(%s)",
        (list(build_ids),),
    )
    found = {row["build_id"]: bool(row["holds"]) for row in rows}
    return {build_id: found.get(build_id) for build_id in build_ids}
