"""The queue worker: the protocol of api/projection-builder.md, sections 4 to 10.

One loop, one build at a time:

    1  housekeeping: retire what is due, release slots that have drained
    2  claim the next request (204: sleep, refresh standing builds when due, go to 1)
    3  ask the policy engine; 4 refuse on "no"
    5  audit build.started (must be written before any row is read); 6 lineage START
    7  select, weight, augment and analyse, embed, publish (stamp, count, manifest)
    8  lock, reserve a Neo4j slot, write the credential file (section 6a): export the staging
       tables as r_<hex> sorted by id (5n), send the membership record (6n), write the
       assignment (7n), wait for load step 7 (8n), delete the export (9n), run S1 to S6 and
       S1n to S8n, and for a standing build the question tests (section 7) through the slot
    9  switch; audit build.published; lineage COMPLETE; drain the replaced slot
    10 on a failure after step 5: clean up, fail, audit build.failed, lineage FAIL

Dependencies that are down: before the schema exists the worker waits (1 s, doubling to 10 s);
once it exists the schema is dropped and the request is built again, at most
BUILDER_MAX_ATTEMPTS times, then the build fails with dependency_unavailable. A test phase that
loses session-service or the slot is tried again on the same locked build (the slot already
holds it), with the same limit. The registry and audit-service are always waited for.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import pathlib
import re
import secrets
import time

from ifp_common import clock
from ifp_common.audit import AuditClient
from ifp_common.errors import IfpError
from ifp_common.logging import log_event
from ifp_common.questions import fill_cell, holds_here, matches
from ifp_common.templates import bind, restore

from app import files, graph, manifest as manifest_module, pipeline, store
from app.algolock import SLOT_LIMIT_MARGIN_SECONDS, AlgorithmLock
from app.clients import Catalog, Embedding, EmbeddingCallerError, GraphSlots, Opa, Refused, Registry, Sessions, Unavailable
from app.failures import FAIL_STEPS, BuildFailed, Retry  # noqa: F401 (re-exported for the tests)

WAIT_START, WAIT_MAX = 1.0, 10.0
# Template kinds that run with a deny list (api/neo4j-supervisor.md 6.1, check 10): the field is
# required for them and refused for a look-up. The builder reads no restriction, so it is [].
DENY_KINDS = ("traversal", "algorithm")


def _end_confirmed(response) -> bool:
    """The supervisor confirmed that the Neo4j transaction ended: any error answer of the run, or a
    200 with ended_confirmed true (api/query-api.md 4.4, step 2; api/neo4j-supervisor.md)."""
    if response.status_code != 200:
        return True
    try:
        return response.json().get("ended_confirmed") is True
    except (ValueError, AttributeError):
        return False


def status_path() -> pathlib.Path:
    """Where the worker writes what it is doing, for the command `status`."""
    return pathlib.Path(os.environ.get("BUILDER_STATUS_FILE", "/tmp/projection-builder.status.json"))



# S5n (api/projection-builder.md 7): the refusals of another Neo4j slot that admit nothing.
S5N_REFUSALS = frozenset({(403, "slot_assignment_mismatch"), (503, "slot_idle"), (503, "slot_loading"),
                          (503, "slot_not_ready"),
                          # Another slot serving another build of the same scope (a standing build
                          # beside a requested one: same projection, wall scope and region) passes
                          # the assignment check (6) and refuses at its identity check (7) of
                          # api/neo4j-supervisor.md: it admits nothing either.
                          (409, "build_identity_mismatch")})

class Stopping(Exception):
    """The service is stopping."""


def new_password() -> str:
    """32 random bytes as base64url, 43 characters (tokens.md, 6)."""
    return secrets.token_urlsafe(32)


def _parse_ts(value) -> datetime.datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value
    return datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def extract(plan: dict, data, gateway=None) -> bool:
    """Relationship extraction by a model (decision D9): designed and switched off. With the
    flag off (every shipped plan) the step is skipped. With it on, the step hands the chunk
    texts to the gateway's local route; the builder has no such route in this release, so a
    build with the flag on and no gateway fails rather than run without it."""
    if not plan.get("extraction", {}).get("enabled"):
        return False
    if gateway is None:
        raise BuildFailed("internal_error", "augment")
    gateway.local_route(plan["projection"], data)
    return True


class Worker:
    def __init__(self, settings, generated, *, registry=None, catalog=None, opa=None, sessions=None,
                 embedding=None, audit=None, db=store, sleep=asyncio.sleep, gateway=None,
                 graph_slots=None, algorithm_lock=None):
        self.settings = settings
        self.gen = generated
        self.cell = settings.ifp_cell
        self.region = settings.ifp_region
        self.registry = registry or Registry(settings.registry_url)
        self.catalog = catalog or Catalog(settings.catalog_url)
        self.opa = opa or Opa(settings.opa_url)
        self.sessions = sessions or Sessions(settings.session_url)
        self.graph = graph_slots or GraphSlots(settings.slot_url_template)
        # The cell's algorithm lock for the algorithm questions (app/algolock.py): waited for up to
        # the longest a person's algorithm can hold it.
        budget = int(generated.policy.get("caps", {}).get("graph_budget_seconds", graph.RUN_TIMEOUT_SECONDS))
        self.algolock = algorithm_lock or AlgorithmLock(
            settings, wait_seconds=budget + SLOT_LIMIT_MARGIN_SECONDS, sleep=sleep)
        self.embedding = embedding or Embedding(settings.embedding_url)
        self.audit = audit or AuditClient(settings.audit_url)
        self.db = db
        self.sleep = sleep
        self.gateway = gateway
        self.stopping = False
        self.release_recorded = False
        self.drains: dict[int, float] = {}
        self.state: dict = {"step": "starting", "request_id": None, "build_id": None}

    # ------------------------------------------------------------------ small helpers

    def _status(self, step: str, ctx=None) -> None:
        self.state = {"step": step, "request_id": ctx.request_id if ctx else None,
                      "build_id": ctx.build_id if ctx else None, "since": clock.ts(clock.now())}
        try:
            files.write_atomic(status_path(), self.state)
        except OSError:
            pass

    async def _in_thread(self, fn, *args, **kw):
        return await asyncio.to_thread(fn, *args, **kw)

    async def wait_for(self, what: str, call, *, ids: dict | None = None):
        """Call until it is answered: 1 s, doubling to 10 s (before a schema exists, and for the
        registry and audit-service, which are always waited for)."""
        delay = WAIT_START
        while True:
            if self.stopping:
                raise Stopping()
            try:
                return await call()
            except (Unavailable, store.DatabaseDown, IfpError) as exc:
                if isinstance(exc, IfpError) and exc.status != 503:
                    raise
                log_event("waiting", "warning", ids=ids, dependency=what,
                          callee=getattr(exc, "callee", getattr(exc, "database", getattr(exc, "code", None))))
                await self.sleep(delay)
                delay = min(delay * 2, WAIT_MAX)

    async def _audit(self, event_type: str, **kw) -> str:
        return await self.wait_for("audit", lambda: self.audit.event(event_type, **kw), ids=kw.get("ids"))

    async def _lineage(self, ctx, event_type: str, inputs: list[str]) -> None:
        """Lineage is recorded with up to three tries; a catalog that stays away is logged."""
        for attempt in range(3):
            try:
                await self.catalog.lineage(self.cell, event_type, clock.ts(clock.now()), ctx.build_id, ctx.projection,
                                           ctx.wall_scope, ctx.walls, inputs)
                return
            except (Unavailable, Refused) as exc:
                if isinstance(exc, Refused):
                    break
                await self.sleep(WAIT_START * (attempt + 1))
        log_event("lineage_not_recorded", "error", ids={"build_id": ctx.build_id}, lineage_event=event_type)

    # ------------------------------------------------------------------ the loop

    async def start(self) -> bool:
        """release.loaded before the first claim, then the reconciliation. False: the
        reconciliation could not run yet (it is tried again when the queue is empty)."""
        await self.wait_for("audit", lambda: self.audit.release_loaded(self.gen.release))
        self.release_recorded = True
        try:
            await self.reconcile()
            return True
        except (Unavailable, Refused, store.DatabaseDown) as exc:
            log_event("reconcile_postponed", "warning", reason=type(exc).__name__)
            return False

    async def run(self) -> None:
        try:
            reconciled = await self.start()
            next_refresh = time.monotonic()
            next_reconcile = time.monotonic() + (3600 if reconciled else 0)
            delay = WAIT_START
            while not self.stopping:
                try:
                    await self.housekeeping()
                    self._status("claiming")
                    claim = await self.registry.claim()
                    delay = WAIT_START
                except (Unavailable, Refused, store.DatabaseDown) as exc:
                    log_event("registry_waiting", "warning", reason=type(exc).__name__,
                              callee=getattr(exc, "callee", None))
                    await self.sleep(delay)
                    delay = min(delay * 2, WAIT_MAX)
                    continue
                except Stopping:
                    raise
                except Exception as exc:  # a defect of housekeeping must not end the loop either
                    log_event("worker_defect", "error", exception=type(exc).__name__, step="housekeeping")
                    await self.sleep(WAIT_MAX)
                    continue
                if claim is None:
                    self._status("idle")
                    now = time.monotonic()
                    try:
                        if now >= next_refresh:
                            next_refresh = now + self.settings.builder_refresh_seconds
                            await self.refresh()
                        if now >= next_reconcile:
                            next_reconcile = now + 3600
                            await self.reconcile()
                    except (Unavailable, Refused, store.DatabaseDown) as exc:
                        log_event("refresh_postponed", "warning", reason=type(exc).__name__)
                    except Stopping:
                        raise
                    except Exception as exc:
                        log_event("worker_defect", "error", exception=type(exc).__name__, step="refresh")
                    await self.sleep(self.settings.builder_poll_seconds)
                    continue
                try:
                    await self.handle(claim)
                except Stopping:
                    raise
                except Exception as exc:  # a defect must not end the loop: the claim is resumed next round
                    log_event("worker_defect", "error", exception=type(exc).__name__,
                              build_id=claim.get("build_id"))
                    await self.sleep(WAIT_MAX)
        except Stopping:
            return

    # ------------------------------------------------------------------ one request

    def context(self, claim: dict) -> store.Ctx:
        request = claim["request"]
        now = clock.now().replace(microsecond=0)
        if request["time_mode"] == "fixed":
            as_of = datetime.date.fromisoformat(request["as_of"])
            known_at = _parse_ts(request["known_at"])
        else:
            as_of = self.settings.ifp_demo_date or now.date()
            known_at = now
        ctx = store.Ctx(build_id=claim["build_id"], request_id=request["request_id"],
                        projection=request["projection"], wall_scope=request["wall_scope"],
                        walls=sorted(claim["walls"]), region=claim["region"], kind=request["kind"],
                        time_mode=request["time_mode"], as_of=as_of, known_at=known_at, cutoff=now,
                        requested_by=request.get("requested_by", ""), reason=request.get("reason"))
        ctx.check()
        return ctx

    def policy_input(self, claim: dict, plan: dict | None) -> dict:
        request = claim["request"]
        return {
            "cell": self.cell, "region": self.region, "caller": "projection-builder",
            "request": {k: request.get(k) for k in ("request_id", "kind", "projection", "wall_scope", "time_mode",
                                                     "as_of", "known_at", "requested_by")},
            "spec": {"row_cap": int(plan["row_cap"]) if plan else 0},
            "state": {"free_slots": int(claim.get("state", {}).get("free_slots", 0)),
                      "requested_today": int(claim.get("state", {}).get("requested_today", 0))},
        }

    async def handle(self, claim: dict) -> None:
        ctx = self.context(claim)
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        log_event("build_claimed", ids=ids, request_id=ctx.request_id, resumed=bool(claim.get("resumed")))
        self._status("policy", ctx)
        if claim.get("resumed") and not await self.resume(ctx):
            return
        plan = self.gen.plans.get(ctx.projection)
        allow, deny, decision_id = await self.wait_for("policy", lambda: self.opa.build_decision(
            self.policy_input(claim, plan)), ids=ids)
        if not allow or plan is None:
            code = deny[0] if deny else "policy_denied"
            log_event("policy_denied", "warning", ids=dict(ids, decision_id=decision_id), deny=deny)
            await self.wait_for("registry", lambda: self.registry.refuse(ctx.request_id, code, decision_id), ids=ids)
            await self._audit("build.failed", outcome="refused", reason_code=code,
                              ids=dict(ids, decision_id=decision_id),
                              fields={"request_id": ctx.request_id, "projection": ctx.projection, "step": "policy",
                                      "publish_tests_failed": 0})
            return
        # Step 5: no row is read before build.started is written.
        self._status("started", ctx)
        await self._audit("build.started", ids=dict(ids, decision_id=decision_id), fields={
            "request_id": ctx.request_id, "projection": ctx.projection, "kind": ctx.kind,
            "time_mode": ctx.time_mode, "as_of": ctx.as_of.isoformat(), "known_at": clock.ts(ctx.known_at),
            "cutoff": clock.ts(ctx.cutoff), "spec_version": plan["version"]})
        await self._lineage(ctx, "START", plan["sources"])
        started = time.monotonic()
        attempts = self.settings.builder_max_attempts
        for attempt in range(1, attempts + 1):
            try:
                await self.build(ctx, plan, decision_id, started)
                return
            except Retry as retry:
                log_event("build_retry", "warning", ids=ids, dependency=retry.dependency, step=retry.step,
                          attempt=attempt)
                await self.wait_for("serving_db", lambda: self._in_thread(self.db.drop, self.settings, ctx.build_id),
                                    ids=ids)
                if attempt == attempts:
                    await self.fail(ctx, BuildFailed("dependency_unavailable", retry.step), decision_id)
                    return
                await self.sleep(min(WAIT_START * 2 ** (attempt - 1), WAIT_MAX))
            except BuildFailed as failed:
                await self.fail(ctx, failed, decision_id, slot_no=getattr(failed, "slot_no", None))
                return
            except Stopping:
                raise
            except Exception as exc:  # a defect: the build fails, the loop goes on
                log_event("build_internal_error", "error", ids=ids, exception=type(exc).__name__)
                await self.fail(ctx, BuildFailed("internal_error", self.state.get("step") or "publish"), decision_id,
                                slot_no=getattr(exc, "slot_no", None))
                return

    async def resume(self, ctx: store.Ctx) -> bool:
        """A claimed request after a restart: drop what is half made. True: build it again."""
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        build = await self.wait_for("registry", lambda: self.registry.build(ctx.build_id), ids=ids)
        dropped = await self.wait_for("serving_db", lambda: self._in_thread(self.db.drop, self.settings, ctx.build_id),
                                      ids=ids)
        files.remove_credentials(self.settings, ctx.build_id)
        log_event("build_resumed", "warning", ids=ids, dropped=dropped, status=build.get("status"))
        if build.get("status") == "building":
            return True
        # The build had reached its tests (it holds a slot): it cannot be made again under the
        # same id. It fails; a standing build is asked for again at once.
        await self.fail(ctx, BuildFailed("internal_error", "test"), None, slot_no=build.get("slot_no"))
        if ctx.kind == "standing":
            await self._queue(ctx.projection, ctx.wall_scope, "repair", only_if_no_live_build=True)
        return False

    # ------------------------------------------------------------------ the build

    async def build(self, ctx: store.Ctx, plan: dict, decision_id: str, started: float) -> None:
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        settings = self.settings
        # Step 1.1: source stamps (before the schema exists: wait for the catalog).
        self._status("select", ctx)
        try:
            items = await self.wait_for("catalog", lambda: self.catalog.source_stamps(plan["sources"]), ids=ids)
        except Refused as refused:
            if refused.code == "source_not_registered" or refused.status == 422:
                raise BuildFailed("source_not_registered", "select") from None
            raise BuildFailed("internal_error", "select") from None
        by_product, used, left_out = pipeline.sources(plan, items, ctx.time_mode)
        ctx.sources = used
        # Step 1.3: the schema (from here on a dependency that fails drops it).
        await self.wait_for("serving_db", lambda: self._in_thread(self.db.drop, settings, ctx.build_id), ids=ids)
        await self.wait_for("serving_db", lambda: self._in_thread(self.db.create_schema, settings, plan, ctx.build_id,
                                                                    ctx.walls), ids=ids)
        try:
            selection = await self._in_thread(self.db.select, settings, plan, ctx)
        except store.DatabaseDown as down:
            raise Retry(down.database, "select") from None
        self._status("augment", ctx)
        analysed = pipeline.analyse(plan, selection, ctx.region, ids)
        if extract(plan, analysed.data, self.gateway):
            log_event("extraction_ran", ids=ids)
        # Step 4: vectors.
        self._status("embed", ctx)
        await self.embed(analysed.chunks, ids)
        # Step 5.
        self._status("publish", ctx)
        tests_mode = "full" if ctx.kind == "standing" else "structural"
        tests = self.question_tests(ctx) if tests_mode == "full" else []
        planned = self.planned_tests(tests)
        contract = self.gen.contract_of(ctx.projection)
        contents = pipeline.compose(ctx=ctx, plan=plan, gen=self.gen, row_cap=settings.build_row_cap,
                                    selection=selection, analysed=analysed, by_product=by_product, used=used,
                                    left_out=left_out, items=items, tests_mode=tests_mode, tests_planned=planned,
                                    ids=ids)
        document, sha, counts = contents.manifest, contents.manifest_sha256, contents.manifest["row_counts"]
        try:
            await self._in_thread(self.db.write, settings, plan, ctx, contents)
            password = new_password()
            await self._in_thread(self.db.lock, settings, ctx.build_id, password)
        except store.DatabaseDown as down:
            raise Retry(down.database, "publish") from None
        log_event("build_locked", ids=ids, rows=store.capped(counts), items_outside_view=selection.items_outside_view,
                  synthetic=document["synthetic"])
        # Sections 6 and 6a: the build's Neo4j slot.
        slot_no = None
        try:
            slot_no, generation = await self.reserve(ctx)
            self._write_credentials(ctx, slot_no, password)
            export = await self.load_graph(ctx, plan, contract, slot_no, generation, password)
            await self.run_tests(ctx, slot_no, password, document, tests_mode, export=export, tests=tests)
            await self.switch(ctx, document, sha, slot_no, started, counts, left_out, used)
        except BuildFailed as failed:
            failed.slot_no = slot_no
            raise
        except Exception as exc:
            exc.slot_no = slot_no
            raise

    def planned_tests(self, tests: list[dict] | tuple = ()) -> int:
        """The publish tests of a build: S1 to S6 on staging, S1n to S8n through its Neo4j slot,
        and the question tests of a standing build (section 7)."""
        return len(manifest_module.STRUCTURAL_TESTS) + len(graph.NEO4J_TESTS) + len(tests)

    async def embed(self, chunks: list[dict], ids: dict) -> None:
        batch = self.settings.builder_embed_batch
        for start in range(0, len(chunks), batch):
            part = chunks[start:start + batch]
            try:
                vectors = await self.embedding.embed([c["text"] for c in part])
            except EmbeddingCallerError:
                raise BuildFailed("dependency_unavailable", "embed") from None
            except Unavailable:
                raise Retry("embedding", "embed") from None
            pipeline.check_vectors(part, vectors, ids)

    async def reserve(self, ctx: store.Ctx) -> tuple[int, int]:
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        try:
            reserved = await self.wait_for("registry", lambda: self.registry.reserve_slot(ctx.build_id), ids=ids)
        except Refused as refused:
            raise BuildFailed(refused.code if refused.code in ("no_free_slot", "build_state_conflict")
                              else "no_free_slot", "publish") from None
        return int(reserved["slot_no"]), int(reserved["generation"])

    def _write_credentials(self, ctx: store.Ctx, slot_no: int, password: str) -> None:
        try:
            files.write_credentials(self.settings, ctx.build_id, slot_no, password)
        except OSError as exc:
            log_event("slot_file_not_written", "error", ids={"build_id": ctx.build_id}, exception=type(exc).__name__)
            raise BuildFailed("slot_not_ready", "publish") from None

    # ------------------------------------------------------------------ section 6a: the Neo4j slot

    async def load_graph(self, ctx: store.Ctx, plan: dict, contract: str, slot_no: int, generation: int,
                         reader_password: str) -> dict:
        """Section 6a, 5n to 9n. Returns the export manifest (for S3n)."""
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        self._status("export", ctx)
        export = graph.export_plan(plan, self.settings.generated_dir)
        try:
            tables, identity = await self._in_thread(self.db.export_rows, self.settings, graph.tables_of(export), ctx,
                                                     reader_password)
        except store.DatabaseDown:
            raise BuildFailed("dependency_unavailable", "publish") from None
        try:
            manifest = await self._in_thread(graph.write_export, self.settings, export, slot_no, tables, identity)
        except graph.DecimalOutOfRange:
            graph.remove_export(self.settings, slot_no)
            raise BuildFailed("decimal_out_of_range", "publish") from None
        except (OSError, ValueError) as exc:
            graph.remove_export(self.settings, slot_no)
            log_event("slot_file_not_written", "error", ids=ids, slot_no=slot_no,
                      exception=type(exc).__name__)
            raise BuildFailed("slot_not_ready", "publish") from None
        log_event("graph_export_written", ids=ids, slot_no=slot_no, files=len(manifest["files"]),
                  rows=sum(entry["rows"] for entry in manifest["files"]), derived_plan=manifest["derived_plan"],
                  unscaled=len(manifest["unscaled"]))
        try:
            await self.send_membership(ctx, graph.entity_ids(export, tables))
            graph.write_assignment(self.settings, graph.assignment(
                slot_no=slot_no, generation=generation, build_id=ctx.build_id, projection=ctx.projection,
                contract=contract, wall_scope=ctx.wall_scope, region=ctx.region,
                time_pair={"as_of": ctx.as_of.isoformat(), "known_at": clock.ts(ctx.known_at)},
                manifest_sha256=manifest["manifest_sha256"], password=new_password()))
        except OSError as exc:
            graph.remove_export(self.settings, slot_no)
            log_event("slot_file_not_written", "error", ids=ids, slot_no=slot_no,
                      exception=type(exc).__name__)
            raise BuildFailed("slot_not_ready", "publish") from None
        except BaseException:
            graph.remove_export(self.settings, slot_no)
            raise
        try:
            await self.wait_graph(ctx, slot_no, generation)
        finally:
            graph.remove_export(self.settings, slot_no)  # 9n: after step 7, or on failure
        return manifest

    async def wait_graph(self, ctx: store.Ctx, slot_no: int, generation: int) -> None:
        """8n: poll the slot's status route until load step 7 for this generation and build."""
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        self._status("load", ctx)
        deadline = time.monotonic() + self.settings.builder_slot_ready_timeout_seconds
        last = None
        while True:
            try:
                last = await self.graph.status(slot_no)
                mine = last.get("generation") == generation and last.get("build_id") == ctx.build_id
                if mine and last.get("state") == "ready":
                    log_event("slot_ready", ids=ids, slot_no=slot_no, generation=generation)
                    return
                if (mine and last.get("state") in ("assignment_invalid", "failed")) or (
                        last.get("generation") == generation and last.get("state") == "assignment_invalid"):
                    log_event("slot_not_ready", "error", ids=ids, slot_no=slot_no,
                              state=last.get("state"), reason=last.get("reason"), load_step=last.get("load_step"))
                    raise BuildFailed("slot_load_failed", "publish")
            except Unavailable:
                pass
            if time.monotonic() >= deadline:
                log_event("slot_not_ready", "error", ids=ids, slot_no=slot_no,
                          state=(last or {}).get("state"), reason="timeout")
                raise BuildFailed("slot_not_ready", "publish")
            await self.sleep(1)

    async def send_membership(self, ctx: store.Ctx, entity_ids: list[str]) -> None:
        """6n: the build's entity ids to the registry, once (registry-api.md 5.16)."""
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        try:
            await self.wait_for("registry", lambda: self.registry.membership(
                ctx.build_id, entity_ids, graph.membership_sha256(entity_ids)), ids=ids)
        except Refused as refused:
            log_event("membership_refused", "error", ids=ids, code=refused.code)
            raise BuildFailed("internal_error", "publish") from None
        log_event("membership_sent", ids=ids, count=len(entity_ids))

    # ------------------------------------------------------------------ section 7: publish tests

    def question_tests(self, ctx: store.Ctx) -> list[dict]:
        """The entries of the agent's test form that hold for this cell and scope (section 7):
        `time: latest`, used as a publish test, this cell in `cells`, the scope's slug in
        `scopes`; {cell} and {CELL} filled. A requested build has none."""
        if ctx.kind != "standing":
            return []
        contract = self.gen.contract_of(ctx.projection)
        agent = self.gen.policy["contracts"][contract]["caller"].get("agent", contract)
        form = self.gen.tests.get(agent, {"questions": []})
        slug = self.gen.scope(ctx.wall_scope)["slug"]
        out = []
        for entry in form["questions"]:
            if entry.get("time", "latest") != "latest" or "publish_test" not in entry.get("use", ["publish_test"]):
                continue
            if holds_here(entry, self.cell, slug):
                out.append(fill_cell(entry, self.cell))
        return out

    async def question_failures(self, ctx: store.Ctx, slot_no: int, token: str, tests: list[dict],
                                reader_password: str | None = None) -> list[str]:
        """Section 7, the question tests: each entry's compiled template through the build's slot
        (POST /v1/run with the build-test session), one after the other. The parameters are
        bound as the query API binds them (ifp_common.templates.bind: decimals as scaled
        integers); a traversal or an algorithm carries `deny` [] (the builder reads no
        restriction), a look-up none; the time limit is the slot's own (a look-up
        graph.RUN_TIMEOUT_SECONDS, a traversal or algorithm caps.graph_budget_seconds). The rows
        are restored (ifp_common.templates.restore) and compared with
        ifp_common.questions.matches; a marker of `must_not_contain` anywhere in the raw answer
        fails too. A refusal (4xx, 502 neo4j_error, 504) fails the question; a slot that does not
        answer or answers 503 is Unavailable (the test phase is tried again). An algorithm
        question holds the cell's algorithm lock (app/algolock.py, as the build's reader with
        `reader_password`) from before the call until the supervisor confirmed the end; a lock
        that stays busy is Unavailable too. Look-ups and traversals take no lock. Returns the ids
        of the failed questions; no expected or returned value is ever logged."""
        contract = self.gen.contract_of(ctx.projection)
        budget = int(self.gen.policy.get("caps", {}).get("graph_budget_seconds", graph.RUN_TIMEOUT_SECONDS))
        failed: list[str] = []
        for entry in tests:
            expect = entry["expect"]
            template = self.gen.templates.get((contract, expect["operation"]))
            if template is None or "neo4j" not in (template.get("engines") or []):
                failed.append(entry["id"])
                continue
            try:
                parameters = bind(template, expect.get("parameters") or {})
            except (ValueError, TypeError):
                failed.append(entry["id"])
                continue
            heavy = template.get("kind", "graph") in DENY_KINDS
            timeout = budget if heavy else graph.RUN_TIMEOUT_SECONDS
            held = None
            if template.get("kind") == "algorithm":
                held = await self.algolock.acquire(ctx.build_id, "r_" + ctx.build_id[2:], reader_password or "")
            started = self.algolock.clock()
            try:
                response = await self.graph.run(slot_no, token, f"{contract}/{expect['operation']}", parameters,
                                                ctx.build_id, timeout, deny=[] if heavy else None)
            except BaseException:
                if held is not None:      # no answer: kept until the slot's own limits have passed
                    await held.release(confirmed=False, hold_until=started + timeout + SLOT_LIMIT_MARGIN_SECONDS)
                raise
            if held is not None:
                await held.release(confirmed=_end_confirmed(response),
                                   hold_until=started + timeout + SLOT_LIMIT_MARGIN_SECONDS)
            if response.status_code >= 500 and response.status_code not in (502, 504):
                raise Unavailable(GraphSlots.name(slot_no), response.status_code)
            if response.status_code != 200:
                failed.append(entry["id"])
                continue
            try:
                body = response.json()
                rows = restore(template, body["columns"], body["rows"])
                limit = (template.get("result") or {}).get("limit")
                if limit is not None:     # as the query API cuts them (api/query-api.md 5.1)
                    rows = rows[:int(limit)]
            except (ValueError, KeyError, TypeError):
                failed.append(entry["id"])
                continue
            problems = matches(entry, rows, template)
            raw = response.text
            for number, marker in enumerate(expect.get("must_not_contain") or [], start=1):
                if marker and marker in raw and f"must_not_contain {number}" not in problems:
                    problems.append(f"must_not_contain {number}")
            if problems:
                failed.append(entry["id"])
        if failed:
            log_event("question_tests_failed", "error", ids={"build_id": ctx.build_id}, failed=failed,
                      slot_no=slot_no)
        return failed

    def platform_values(self, ctx: store.Ctx, build_id: str | None = None) -> dict:
        return {"_build_id": build_id or ctx.build_id, "_projection": ctx.projection,
                "_wall_scope": ctx.wall_scope, "_region": ctx.region}

    async def run_tests(self, ctx: store.Ctx, slot_no: int, password: str, document: dict, tests_mode: str, *,
                        export: dict | None = None, tests: list[dict] | None = None) -> None:
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        self._status("test", ctx)
        attempts = self.settings.builder_max_attempts
        for attempt in range(1, attempts + 1):
            try:
                failed = await self._tests_once(ctx, slot_no, password, document, export=export,
                                                tests=tests if tests_mode == "full" else [])
                break
            except (Unavailable, store.DatabaseDown) as exc:
                log_event("test_retry", "warning", ids=ids, attempt=attempt,
                          dependency=getattr(exc, "callee", getattr(exc, "database", None)))
                if attempt == attempts:
                    raise BuildFailed("dependency_unavailable", "test") from None
                await self.sleep(min(WAIT_START * 2 ** (attempt - 1), WAIT_MAX))
        if failed:
            log_event("publish_test_failed", "error", ids=ids, failed=failed)
            raise BuildFailed("publish_test_failed", "test", tests_failed=len(failed), failed_tests=failed)
        log_event("publish_tests_passed", ids=ids, mode=tests_mode,
                  passed=document["publish_tests"]["passed"])

    async def _tests_once(self, ctx, slot_no, password, document, *, export=None, tests=None) -> list[str]:
        failed = await self._in_thread(self.db.structural_db, self.settings, ctx, ctx.walls,
                                       document["row_counts"], password)
        try:
            token, sid = await self.sessions.build_test(ctx.projection, ctx.wall_scope, self.time_pair(ctx))
        except Refused as refused:
            log_event("build_test_session_refused", "error", ids={"build_id": ctx.build_id}, code=refused.code)
            raise BuildFailed("publish_test_failed", "test", tests_failed=1, failed_tests=["session"]) from None
        try:
            failed.extend(await self.graph_tests(ctx, slot_no, token, export))
            if tests:
                failed.extend(await self.question_failures(ctx, slot_no, token, tests, reader_password=password))
        finally:
            try:
                await self.sessions.close(sid)
            except (Unavailable, Refused):
                log_event("build_test_session_not_closed", "warning", ids={"build_id": ctx.build_id})
        return failed

    async def _run(self, slot_no: int, token: str, template_id: str, parameters: dict, build_id: str):
        response = await self.graph.run(slot_no, token, template_id, parameters, build_id, graph.RUN_TIMEOUT_SECONDS)
        if response.status_code >= 500 and response.status_code not in (502, 504):
            raise Unavailable(GraphSlots.name(slot_no), response.status_code)
        return response

    async def graph_tests(self, ctx: store.Ctx, slot_no: int, token: str, manifest: dict) -> list[str]:
        """S1n to S8n through the slot supervisor with the platform templates (section 7, "The
        Neo4j form"); no deny. Returns the ids of the failed tests."""
        failed: list[str] = []
        b = ctx.build_id

        def rows(response) -> list[dict] | None:
            if response.status_code != 200:
                return None
            try:
                return graph.rows_of(response.json())
            except ValueError:
                return None

        def zero(found: list[dict] | None) -> bool:
            return found is not None and len(found) == 1 and list(found[0].values()) == [0]

        if not zero(rows(await self._run(slot_no, token, graph.T_WALLS, {"walls": sorted(ctx.walls)}, b))):
            failed.append("S1n")
        if not zero(rows(await self._run(slot_no, token, graph.T_RESIDENCY, {"region": ctx.region}, b))):
            failed.append("S2n")
        counts = rows(await self._run(slot_no, token, graph.T_COUNTS, {}, b))
        found = {k: v for k, v in graph.found_counts(counts or []).items() if v}
        want = {k: v for k, v in graph.expected_counts(manifest).items() if v}
        if counts is None or found != want or found.get(("label", "Build")) != 1:
            failed.append("S3n")
        node = rows(await self._run(slot_no, token, graph.T_BUILD_NODE, {}, b))
        want_node = {"buildId": b, "projection": ctx.projection, "wallScope": ctx.wall_scope, "region": ctx.region,
                     "asOf": ctx.as_of.isoformat(), "knownAt": clock.ts(ctx.known_at)}
        if node is None or len(node) != 1 or {k: _moment(node[0].get(k)) for k in want_node} != want_node:
            failed.append("S4n")
        # S5n: this build's session on another Neo4j slot of the pool (another slot may be loading a
        # build of its own at the same moment: 503 slot_loading is a refusal too).
        for other_slot in await self._other_graph_slots(slot_no):
            try:
                answer = await self.graph.run(other_slot, token, graph.T_BUILD_NODE, {}, b, graph.RUN_TIMEOUT_SECONDS)
            except Unavailable:
                continue  # nothing answered: nothing was admitted
            # Every refusal that admits nothing (api/neo4j-supervisor.md 5, 6): the slot serves another
            # build, or it is idle, loading another build, failed, draining or has an invalid file.
            if (answer.status_code, graph.code_of(answer)) not in S5N_REFUSALS:
                failed.append("S5n")
                break
        write = await self._run(slot_no, token, graph.T_WRITE, {}, b)
        try:
            refused = write.status_code == 200 and write.json().get("write_refused") is True
        except ValueError:
            refused = False
        if not refused:
            failed.append("S6n")
        if node is None or len(node) != 1:
            failed.append("S7n")
        other = await self._run(slot_no, token, graph.T_BUILD_NODE, {}, "b_" + secrets.token_hex(16))
        text = await self.graph.send_text(slot_no, token, b, "MATCH (n) DETACH DELETE n")
        if (other.status_code, graph.code_of(other)) != (409, "build_identity_mismatch") or \
                (text.status_code, graph.code_of(text)) != (422, "cypher_not_accepted"):
            failed.append("S8n")
        if failed:
            log_event("graph_publish_tests_failed", "error", ids={"build_id": b}, failed=failed, slot_no=slot_no)
        return failed

    async def _other_graph_slots(self, slot_no: int) -> list[int]:  # noqa: D401
        try:
            return [int(s["slot_no"]) for s in await self.registry.slots() if int(s["slot_no"]) != slot_no]
        except (Unavailable, Refused):
            return []

    def time_pair(self, ctx: store.Ctx) -> dict:
        if ctx.time_mode == "fixed":
            return {"mode": "fixed", "as_of": ctx.as_of.isoformat(), "known_at": clock.ts(ctx.known_at)}
        return {"mode": "latest"}

    # ------------------------------------------------------------------ section 8: switch, fail

    async def switch(self, ctx, document, sha, slot_no, started, counts, left_out, used) -> None:
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        self._status("switch", ctx)
        try:
            answer = await self.wait_for("registry", lambda: self.registry.publish(ctx.build_id, document, sha),
                                         ids=ids)
        except Refused as refused:
            raise BuildFailed(refused.code or "internal_error", "publish") from None
        await self._audit("build.published", ids=ids, fields={
            "projection": ctx.projection, "slot_no": slot_no, "manifest_sha256": sha,
            "rows_total": store.capped(counts), "items_outside_view": document["items_outside_view"],
            "synthetic": document["synthetic"], "resident": document["resident"],
            "publish_tests_mode": document["publish_tests"]["mode"],
            "publish_tests_passed": document["publish_tests"]["passed"], "publish_tests_failed": 0,
            "sources_left_out": left_out, "duration_ms": int((time.monotonic() - started) * 1000)})
        await self._lineage(ctx, "COMPLETE", used)
        replaced = answer.get("replaced")
        if replaced and replaced.get("slot_no") is not None:
            self.drains[int(replaced["slot_no"])] = time.monotonic() + self.settings.slot_drain_seconds
        log_event("build_live", ids=ids, slot_no=slot_no,
                  replaced=(replaced or {}).get("build_id"))
        self._status("live", ctx)

    async def fail(self, ctx, failed: BuildFailed, decision_id, slot_no: int | None = None) -> None:
        """Clean-up after a failure, in the order of section 8; each step is safe to repeat."""
        ids = {"build_id": ctx.build_id, "wall_scope": ctx.wall_scope}
        log_event("build_failed", "error", ids=ids, code=failed.code, step=failed.step,
                  failed_tests=failed.failed_tests)
        self._status("failing", ctx)
        try:
            answer = await self.wait_for("registry", lambda: self.registry.fail(ctx.build_id, failed.code,
                                                                                 failed.step), ids=ids)
            if slot_no is None and answer.get("slot_no") is not None:
                slot_no = int(answer["slot_no"])
        except Refused as refused:
            log_event("fail_not_recorded", "error", ids=ids, code=refused.code)
        if slot_no is not None:
            await self.empty_slot(slot_no)
        files.remove_credentials(self.settings, ctx.build_id)
        await self.wait_for("serving_db", lambda: self._in_thread(self.db.drop, self.settings, ctx.build_id), ids=ids)
        try:
            await self.wait_for("registry", lambda: self.registry.retire(ctx.build_id), ids=ids)
        except Refused as refused:
            log_event("retire_refused", "error", ids=ids, code=refused.code)
        await self._audit("build.failed", outcome="error", reason_code=failed.code,
                          ids=dict(ids, decision_id=decision_id),
                          fields={"request_id": ctx.request_id, "projection": ctx.projection, "step": failed.step,
                                  "publish_tests_failed": failed.tests_failed})
        await self._lineage(ctx, "FAIL", ctx.sources or self.gen.plans.get(ctx.projection, {}).get("sources", []))
        self._status("failed", ctx)

    async def empty_slot(self, slot_no: int) -> None:
        """Release a slot at the registry and write its idle file with the new generation; its
        export/ goes too (the supervisor deletes its data volume, transaction logs and log files
        when it reads the idle file)."""
        try:
            graph.remove_export(self.settings, slot_no)
        except OSError as exc:
            log_event("export_not_removed", "error", slot_no=slot_no, exception=type(exc).__name__)
        try:
            released = await self.wait_for("registry", lambda: self.registry.release(slot_no))
        except Refused as refused:
            log_event("slot_release_refused", "warning", slot_no=slot_no, code=refused.code)
            return
        try:
            graph.write_idle(self.settings, slot_no, int(released["generation"]))
        except OSError as exc:
            log_event("slot_file_not_written", "error", slot_no=slot_no, exception=type(exc).__name__)
        self.drains.pop(slot_no, None)

    # ------------------------------------------------------------------ section 9: housekeeping

    async def housekeeping(self) -> None:
        now = time.monotonic()
        for slot_no, due in sorted(self.drains.items()):
            if due <= now:
                await self.empty_slot(slot_no)
        if not self.drains:
            await self._drained_slots()
        for build in await self.registry.due_for_retire():
            await self.retire(build)

    async def _drained_slots(self) -> None:
        """Slots left draining by an earlier run of the builder (it forgot its timers)."""
        for slot in await self.registry.slots():
            if slot.get("state") != "draining":
                continue
            changed = _parse_ts(slot.get("updated_at"))
            if changed is None or (clock.now() - changed).total_seconds() >= self.settings.slot_drain_seconds:
                await self.empty_slot(int(slot["slot_no"]))

    async def retire(self, build: dict) -> None:
        build_id = build["build_id"]
        ids = {"build_id": build_id, "wall_scope": build.get("wall_scope")}
        if build.get("status") == "failed":
            reason = "failed"
        elif build.get("status") == "previous":
            reason = "replaced"
        else:
            reason = "expired"
        slot_no = build.get("slot_no")
        if slot_no is not None:
            await self.empty_slot(int(slot_no))
        files.remove_credentials(self.settings, build_id)
        await self.wait_for("serving_db", lambda: self._in_thread(self.db.drop, self.settings, build_id), ids=ids)
        try:
            await self.registry.retire(build_id)
        except Refused as refused:
            log_event("retire_refused", "warning", ids=ids, code=refused.code)
            return
        await self._audit("build.retired", ids=ids, fields={"projection": build.get("projection"),
                                                             "slot_no": slot_no, "reason": reason})
        log_event("build_retired", ids=ids, reason=reason)

    async def _queue(self, projection: str, wall_scope: str, reason: str, *, only_if_no_live_build: bool,
                     requested_by: str = "service:projection-builder") -> dict | None:
        body = {"projection": projection, "wall_scope": wall_scope, "kind": "standing", "time_mode": "latest",
                "as_of": None, "known_at": None, "requested_by": requested_by, "reason": reason,
                "only_if_no_live_build": only_if_no_live_build,
                "rebuild_if_older_than_seconds": int(self.settings.standing_rebuild_after_hours * 3600)}
        try:
            answer = await self.registry.request_build(body)
        except Refused as refused:
            log_event("rebuild_refused", "warning", projection=projection, wall_scope=wall_scope, code=refused.code)
            return None
        log_event("rebuild_queued", projection=projection, wall_scope=wall_scope, reason=reason,
                  request_id=answer.get("request_id"), existing=answer.get("existing"))
        return answer

    async def refresh(self) -> list[tuple[str, str, str]]:
        """Section 9: ask for the rebuild of standing builds that are missing, old or behind
        their sources. Returns (projection, scope, reason) of what was asked for."""
        asked = []
        threshold = self.settings.standing_rebuild_after_hours * 3600
        for projection, wall_scope in self.gen.standing_builds(self.cell):
            if wall_scope not in self.gen.policy.get("wall_scopes", {}):
                continue
            live = await self.registry.builds(status="live", kind="standing", projection=projection,
                                              wall_scope=wall_scope)
            if not live:
                # Only a pair that was built before is repaired: the first build is first-builds'.
                known = await self.registry.builds(projection=projection, wall_scope=wall_scope, kind="standing",
                                                   limit=1, all_pages=False)
                if known:
                    await self._queue(projection, wall_scope, "repair", only_if_no_live_build=True)
                    asked.append((projection, wall_scope, "repair"))
                continue
            build = live[0]
            published = _parse_ts(build.get("published_at"))
            if published is not None and (clock.now() - published).total_seconds() > threshold:
                await self._queue(projection, wall_scope, "age", only_if_no_live_build=True)
                asked.append((projection, wall_scope, "age"))
                continue
            plan = self.gen.plans.get(projection)
            if plan is None:
                continue
            try:
                stamps = await self.catalog.source_stamps(plan["sources"])
            except (Unavailable, Refused):
                continue
            cutoff = _parse_ts(build.get("cutoff"))
            newest = [_parse_ts(s.get("last_loaded_at")) for s in stamps if s.get("last_loaded_at")]
            if cutoff is not None and newest and max(newest) > cutoff:
                await self._queue(projection, wall_scope, "new_data", only_if_no_live_build=False)
                asked.append((projection, wall_scope, "new_data"))
        return asked

    async def reconcile(self) -> dict:
        """Section 9: compare what exists on serving-db and on the volumes with the registry."""
        done = {"dropped": [], "credentials_removed": [], "slots_idled": [], "exports_removed": []}
        builds = {b["build_id"]: b for b in await self.registry.builds()}
        claimed = {b["build_id"] for b in builds.values() if b.get("status") in ("building", "testing")}
        for item in await self._in_thread(self.db.list_builds, self.settings):
            build = builds.get(item["build_id"])
            if build is None or build.get("status") == "retired" or (build.get("status") == "failed"
                                                                      and build.get("retired_at")):
                await self._in_thread(self.db.drop, self.settings, item["build_id"])
                done["dropped"].append(item["build_id"])
                if build is None or build.get("status") == "retired":
                    await self._audit("build.retired", ids={"build_id": item["build_id"],
                                                            "wall_scope": (build or {}).get("wall_scope")},
                                      fields={"projection": (build or {}).get("projection"), "slot_no": None,
                                              "reason": "orphan"})
            elif not item["locked"] and item["build_id"] in claimed and build.get("status") == "building":
                pass  # the claim is resumed by the loop, which drops it then
        keep = {bid for bid, b in builds.items() if b.get("status") in ("live", "testing", "previous")}
        for build_id in files.credential_files(self.settings):
            if build_id not in keep:
                files.remove_credentials(self.settings, build_id)
                done["credentials_removed"].append(build_id)
        await self.reconcile_slots(builds, done)
        log_event("reconciled", **{k: len(v) for k, v in done.items()})
        return done

    async def reconcile_slots(self, builds: dict, done: dict) -> None:
        """Section 9: a stray export/ is deleted. An idle slot gets its idle file. A slot file is
        never rewritten for a build (that would start a load without an export): the slot is
        written idle, live_build_unservable is logged, and a standing rebuild is queued."""
        for slot in await self.registry.slots():
            slot_no = int(slot["slot_no"])
            on_disk = graph.read_assignment(self.settings, slot_no)
            build_id = slot.get("build_id")
            build = builds.get(build_id) or {}
            if build.get("status") not in ("building", "testing") and graph.export_exists(self.settings, slot_no):
                graph.remove_export(self.settings, slot_no)
                done["exports_removed"].append(slot_no)
            if slot.get("state") == "idle" or not build_id:
                if on_disk is None or on_disk.get("state") == "idle" and on_disk.get("generation") == slot["generation"]:
                    continue
                graph.write_idle(self.settings, slot_no, int(slot["generation"]))
                done["slots_idled"].append(slot_no)
                continue
            if (on_disk and on_disk.get("state") == "assigned" and on_disk.get("build_id") == build_id
                    and on_disk.get("generation") == slot["generation"]):
                continue
            if build.get("status") in ("building", "testing"):
                continue  # the claim is resumed by the loop, which fails it and frees the slot
            graph.write_idle(self.settings, slot_no, int(slot["generation"]))
            done["slots_idled"].append(slot_no)
            log_event("live_build_unservable", "error", ids={"build_id": build_id}, slot_no=slot_no)
            if build.get("kind") == "standing" and build.get("status") == "live":
                await self._queue(build["projection"], build["wall_scope"], "repair", only_if_no_live_build=False)

    async def aclose(self) -> None:
        for client in (self.registry, self.catalog, self.opa, self.sessions, self.graph, self.embedding, self.audit):
            try:
                await client.aclose()
            except Exception:
                pass


def _moment(value):
    """A value of the :Build node as compared with build_identity: a datetime as ...Z."""
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]00:00)", value):
        moment = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        return clock.ts(moment)
    return value


def status_snapshot() -> dict:
    try:
        with open(status_path(), encoding="utf-8") as handle:
            return json.loads(handle.read())
    except (OSError, ValueError):
        return {"step": "unknown"}
