"""audit-service: the single writer of the audit trail of one cell.

docs/contracts/api/audit-service.md. app/main.py makes the application with create();
the image starts it with: python -m ifp_common.serve app.main:app
(exactly one worker: the chain has one writer).

Start-up, before /healthz answers:
    1. the four key files and public/keys.json are read (a missing or unusable file stops
       the process with one plain line);
    2. the migrations are applied as audit_owner (while audit-db is down: tried again after
       1 s, doubling to 10 s);
    3. the last 1,000 events of the chain are verified; a broken tail is logged and shown by
       /readyz (chain_tail: false), and the service still starts;
    4. its own release.loaded event is appended.
Then two tasks start: anchoring (app/anchoring.py), and the one that removes destroyed keys
from the files of the database server when that could not be done at the erasure itself
(scrub_loop below; it also runs once at every start that finds a destroyed key).
"""

from __future__ import annotations

import asyncio
import contextlib
import os

import psycopg
from fastapi import FastAPI

from ifp_common import migrate, release, walls
from ifp_common.app import create_app
from ifp_common.errors import IfpError
from ifp_common.logging import log_event

from app import validation
from app.anchoring import Anchorer, Keeper
from app.api import install_routes
from app.config import Settings, load_settings
from app.servicekeys import ServiceKeys, load_service_keys
from app.store import PostgresStore
from app.trail import Trail

MIGRATIONS_FOLDER = "/app/migrations"
# Not the key of the chain lock (7801, app/store.py). The migration helper asks for its lock
# without waiting in the queue and looks again every half second; with the chain lock's key a
# second instance that starts while others write without pause found the lock taken every
# time it looked (measured by the review: 147 seconds). README.md, "Choices".
MIGRATION_LOCK_KEY = 78010
SCRUB_RETRY_SECONDS = 30.0
SCRUB_ATTEMPTS = 20
SCHEMA = "aud"
OWNER_ROLE = "audit_owner"
FIRST_WAIT_SECONDS = 1.0
LONGEST_WAIT_SECONDS = 10.0


class StartFailed(SystemExit):
    """Stops the process with one plain line."""


class OwnAudit:
    """What ifp_common.deps uses to audit a refused credential: here the event is appended
    directly, in the name of audit-service itself."""

    def __init__(self, trail: Trail):
        self._trail = trail

    async def event(self, event_type: str, *, outcome: str = "ok", reason_code: str | None = None,
                    fields: dict | None = None, **_ignored) -> str:
        receipt = await asyncio.to_thread(
            self._trail.own_event, event_type, fields=fields, outcome=outcome, reason_code=reason_code)
        return receipt["event_id"]


def release_fields(path: str = release.DEFAULT_PATH) -> dict:
    """The fields of this image's release.loaded event. An image built without a release
    fingerprint says so with nulls; the event is written all the same."""
    empty = {"release": None, "ontology_version": None, "compiler_version": None, "parts": {},
             "contract_versions": {}}
    if not os.path.exists(path):
        log_event("release_file_missing", "warning")
        return empty
    try:
        document = release.load_release(path)
        fields = {name: document[name] for name in empty}
        validation.check_fields(fields, 1024 * 1024)
        return fields
    except (OSError, ValueError, IfpError):
        log_event("release_file_unusable", "error")
        return empty


def _wait_for_database(settings: Settings) -> None:
    """Returns when audit_owner can sign in. Tried again after 1 s, doubling to 10 s."""
    import time

    wait = FIRST_WAIT_SECONDS
    while True:
        try:
            psycopg.connect(
                host=settings.audit_db_host, port=settings.audit_db_port, dbname=settings.audit_db_name,
                user=OWNER_ROLE, password=settings.ifp_pw_audit_owner.get_secret_value(), connect_timeout=3,
                application_name="audit-service-start",
            ).close()
            return
        except psycopg.OperationalError as error:
            refused = getattr(error, "sqlstate", None) in ("28P01", "28000") or "authentication failed" in str(error)
            log_event("audit_db_sign_in_refused" if refused else "audit_db_waiting", "warning",
                      retry_in_seconds=int(wait))
            time.sleep(wait)
            wait = min(LONGEST_WAIT_SECONDS, wait * 2)


def migrate_database(settings: Settings, folder: str = MIGRATIONS_FOLDER) -> list[str]:
    _wait_for_database(settings)
    try:
        return migrate.apply_migrations(
            host=settings.audit_db_host, port=settings.audit_db_port, dbname=settings.audit_db_name,
            user=OWNER_ROLE, password=settings.ifp_pw_audit_owner.get_secret_value(), folder=folder,
            lock_key=MIGRATION_LOCK_KEY, schema=SCHEMA,
        )
    except migrate.MigrationError as error:
        log_event("migrations_failed", "error")
        raise StartFailed(f"audit-service cannot start: {error}") from None


async def scrub_loop(trail: Trail, *, sleep=asyncio.sleep) -> None:
    """While the trail says a scrub is due (Trail.scrub_due), try it again every 30 seconds,
    at most 20 times in a row. A scrub that worked, or a new start, begins the count again."""
    attempts = 0
    while True:
        if not trail.scrub_due:
            attempts = 0
        elif attempts < SCRUB_ATTEMPTS:
            attempts += 1
            await asyncio.to_thread(trail.scrub)
            if trail.scrub_due and attempts == SCRUB_ATTEMPTS:
                log_event("erasure_scrub_given_up", "error", attempts=attempts)
        await sleep(SCRUB_RETRY_SECONDS)


def build_app(settings: Settings, keys: ServiceKeys, store, keeper, *, before_start=None,
              release_path: str = release.DEFAULT_PATH, wall_scopes=None, run_anchoring: bool = True) -> FastAPI:
    """The application on a store and a client of audit-anchor.

    `before_start` runs first in the start-up (the migrations). `wall_scopes`: the registered
    wall scopes session tokens are checked against; None means the policy data of the image
    (/app/generated/policy/data.json). `run_anchoring` false: no background task at all (tests).
    """
    trail = Trail(store, keys, settings, wall_scopes=wall_scopes)
    anchorer = Anchorer(trail, keeper, settings)
    state = {"chain_tail": False}

    async def audit_db() -> bool:
        return await asyncio.to_thread(trail.ping)

    async def anchor() -> bool:
        return anchorer.ok

    async def chain_tail() -> bool:
        return state["chain_tail"]

    app = create_app(settings, ready_checks={"audit_db": audit_db, "anchor": anchor, "chain_tail": chain_tail})
    app.state.keyset = keys.keyset
    app.state.trail = trail
    app.state.anchorer = anchorer
    app.state.audit = OwnAudit(trail)
    if wall_scopes is not None:
        app.state.wall_scopes = wall_scopes
    install_routes(app, trail, settings)

    inner = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def lifespan(application: FastAPI):
        if before_start is not None:
            await asyncio.to_thread(before_start)                                      # step 2
        state["chain_tail"] = await asyncio.to_thread(trail.verify_tail)               # step 3
        await asyncio.to_thread(trail.own_event, "release.loaded", fields=release_fields(release_path))   # step 4
        tasks = []
        if run_anchoring:
            # A key destroyed before this start may still be in the server's files (the
            # process ended before the scrub, or the scrub could not finish): once now.
            trail.scrub_due = await asyncio.to_thread(trail.destroyed_keys_exist)
            tasks = [asyncio.create_task(anchorer.run()), asyncio.create_task(scrub_loop(trail))]
        try:
            async with inner(application):
                yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            with contextlib.suppress(Exception):
                await keeper.aclose()
            with contextlib.suppress(Exception):
                store.close()

    app.router.lifespan_context = lifespan
    return app


def create() -> FastAPI:
    settings = load_settings()
    keys = load_service_keys(settings.ifp_keys_dir)                                    # step 1
    try:
        if not walls.default_scopes().ids():
            log_event("policy_data_has_no_wall_scope", "warning")
    except IfpError:
        # The service starts and writes events; every session token is refused until the
        # image holds policy data (ifp_common.session).
        log_event("policy_data_missing", "error")
    store = PostgresStore(
        host=settings.audit_db_host, port=settings.audit_db_port, dbname=settings.audit_db_name,
        password=settings.ifp_pw_audit_writer.get_secret_value(),
    )
    return build_app(settings, keys, store, Keeper(settings.anchor_url),
                     before_start=lambda: migrate_database(settings))
