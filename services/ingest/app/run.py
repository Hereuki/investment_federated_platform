"""One run of ingest-batch (docs/contracts/api/ingest.md, A5 to A13).

    code = asyncio.run(Run(options).main())

Exit codes (A12): 0 every found file is loaded or was loaded before (rejected rows are not an
error); 1 at least one batch failed; 2 the generated files are faulty or a migration failed,
nothing loaded; 3 a dependency was not reachable in time, or audit-service refused an event.
"""

from __future__ import annotations

import asyncio
import datetime
import decimal
import hashlib
import json
import os
import time
from dataclasses import dataclass, field

import httpx
import psycopg

from ifp_common import clock
from ifp_common.errors import IfpError
from ifp_common.ids import new_id
from ifp_common.logging import log_event
from ifp_common.migrate import MigrationError, connect_with_retry

from app import generated as generated_module
from app import store as store_module
from app.audit import Audit
from app.catalog import Catalog, CatalogDown, error_code, lineage_event, registration_body
from app.generated import Generated, GeneratedError, Plan, load_order, not_weaker
from app.rows import FilePipeline, split_lines

EXIT_OK, EXIT_BATCH_FAILED, EXIT_GENERATED, EXIT_UNREACHABLE = 0, 1, 2, 3
MANIFEST = "_manifest.json"
# The catalog's code for the same refusal as ingestion's own product check (A6).
CATALOG_CODE = {"weaker_wall_rule": "weaker_wall_rule", "missing_wall_tag": "public_approval_missing"}


class Stop(Exception):
    def __init__(self, code: int, why: str):
        super().__init__(why)
        self.code = code
        self.why = why


@dataclass
class Options:
    cell: str
    region: str
    db_host: str
    db_port: int
    db_name: str
    owner_password: str
    writer_password: str
    catalog_url: str
    audit_url: str
    landing_dirs: list
    wait_seconds: int = 600
    insert_rows: int = 1000
    generated_dir: str = generated_module.GENERATED_DIR
    product: str | None = None
    wall_stage: bool = True  # the test hook of ING-10; nothing else turns it off

    @classmethod
    def from_settings(cls, settings, product: str | None = None) -> "Options":
        return cls(cell=settings.ifp_cell, region=settings.ifp_region, db_host=settings.record_db_host,
                   db_port=settings.record_db_port, db_name=settings.record_db_name,
                   owner_password=settings.ifp_pw_record_owner.get_secret_value(),
                   writer_password=settings.ifp_pw_ingest_writer.get_secret_value(),
                   catalog_url=settings.catalog_url, audit_url=settings.audit_url,
                   landing_dirs=[d for d in settings.landing_dirs.split(":") if d],
                   wait_seconds=settings.ingest_wait_seconds, insert_rows=settings.ingest_insert_rows,
                   product=product)


@dataclass
class ProductTally:
    batches: int = 0
    rows_read: int = 0
    accepted: int = 0
    rejected: int = 0
    duplicate: int = 0
    score_passed: int = 0
    last_batch: str | None = None
    last_known_at: datetime.datetime | None = None
    failed: int = 0


@dataclass
class Summary:
    products: dict = field(default_factory=dict)
    failed_batches: int = 0
    reporting_failed: int = 0


def product_problem(plan: Plan, generated: Generated) -> tuple[str, str] | None:
    """A6: the checks of a product's wall rule, made before its first row is read."""
    for name in plan.lineage_inputs:
        if not not_weaker(plan.walls, generated.plans[name].walls):
            return "weaker_wall_rule", name
    entry = generated.products[plan.product]
    if plan.family == "internal" and plan.walls["kind"] == "none" and not entry.get("public_approved_by"):
        return "missing_wall_tag", "public_approved_by"
    return None


def score_text(passed: int, accepted: int) -> str:
    if accepted == 0:
        return "0.000"
    value = (decimal.Decimal(passed) / decimal.Decimal(accepted)).quantize(decimal.Decimal("0.001"),
                                                                           rounding=decimal.ROUND_HALF_UP)
    return f"{value:.3f}"


def _flat(counts: dict) -> list[str]:
    return [f"{key}={counts[key]}" for key in sorted(counts)]


class Run:
    def __init__(self, options: Options, *, audit: Audit | None = None, catalog: Catalog | None = None,
                 writer_factory=None, owner_step=None):
        self.o = options
        self.audit = audit
        self.catalog = catalog
        self._writer_factory = writer_factory or (lambda: store_module.Writer.connect(
            host=options.db_host, port=options.db_port, dbname=options.db_name, password=options.writer_password,
            wait_seconds=options.wait_seconds))
        self._owner_step = owner_step or self._real_owner_step
        self.writer = None
        self.generated: Generated | None = None
        self.summary = Summary()
        self.registered: set[str] = set()
        self.catalog_refused: set[str] = set()

    # ------------------------------------------------------------ the whole run

    async def main(self) -> int:
        started = time.monotonic()
        try:
            code = await self._main()
        except Stop as stop:
            log_event("ingest.stopped", "error", exit_code=stop.code, why=stop.why)
            code = stop.code
        finally:
            if self.writer is not None:
                try:
                    self.writer.close()
                except Exception:
                    pass
            for client in (self.audit, self.catalog):
                if client is not None:
                    try:
                        await client.aclose()
                    except Exception:
                        pass
        tallies = self.summary.products.values()
        log_event("ingest.run", "info" if code == 0 else "error", exit_code=code,
                  products=len(self.summary.products), batches=sum(t.batches for t in tallies),
                  rows_read=sum(t.rows_read for t in tallies), rows_accepted=sum(t.accepted for t in tallies),
                  rows_rejected=sum(t.rejected for t in tallies), rows_duplicate=sum(t.duplicate for t in tallies),
                  failed_batches=self.summary.failed_batches, seconds=round(time.monotonic() - started, 1))
        return code

    async def _main(self) -> int:
        try:
            self.generated = generated_module.load(self.o.generated_dir, cell=self.o.cell)
        except GeneratedError as exc:
            raise Stop(EXIT_GENERATED, str(exc)) from None
        if self.o.product is not None and self.o.product not in self.generated.plans:
            raise Stop(EXIT_GENERATED, f"{self.o.product} is not a data product of generated/ingest.")
        if self.audit is None:
            self.audit = Audit(self.o.audit_url, wait_seconds=self.o.wait_seconds)
        if self.catalog is None:
            self.catalog = Catalog(self.o.catalog_url, wait_seconds=self.o.wait_seconds)

        await self._wait_for_services()                                         # step 1
        try:                                                                    # step 2
            await self.audit.release_loaded(self.generated.release)
        except IfpError:
            raise Stop(EXIT_UNREACHABLE, "audit-service did not accept release.loaded") from None
        applied = self._owner_step()                                            # step 3
        log_event("ingest.migrations", applied=len(applied), walls=len(self.generated.walls))

        try:                                                                    # step 4
            self.writer = self._writer_factory()
        except MigrationError as exc:
            raise Stop(EXIT_UNREACHABLE, str(exc)) from None
        if not self.writer.take_run_lock(self.o.wait_seconds):
            raise Stop(EXIT_UNREACHABLE, "another ingest-batch run held the run lock for too long")
        self.writer.upsert_products(self.generated.plans)

        try:                                                                    # step 5
            await self._register()
        except CatalogDown as exc:
            raise Stop(EXIT_UNREACHABLE, str(exc)) from None

        self._log_unknown_folders()
        order = load_order(self.generated.plans)                                # step 7
        if self.o.product is not None:
            order = [self.o.product]
        skipped: set[str] = set()
        for pid in order:
            plan = self.generated.plans[pid]
            if plan.ingest_mode != "batch":
                continue  # a stream product has no landing folder
            if pid in skipped:
                log_event("ingest.product_skipped", "warning", product=pid, why="an_input_failed")
                continue
            tally = self.summary.products.setdefault(pid, ProductTally())
            await self._product(plan, tally)                                     # steps 6, 8, 9
            if tally.failed:
                skipped |= generated_module.dependants(self.generated.plans, pid)
            self._log_product(pid, tally)
        if self.summary.failed_batches or skipped & set(order) or self.summary.reporting_failed:
            return EXIT_BATCH_FAILED
        return EXIT_OK

    # ------------------------------------------------------------ steps 1 to 5

    async def _wait_for_services(self) -> None:
        deadline = time.monotonic() + self.o.wait_seconds
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            for name, url in (("catalog-api", self.o.catalog_url), ("audit-service", self.o.audit_url)):
                logged = False
                while True:
                    try:
                        if (await client.get(url.rstrip("/") + "/healthz")).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    if not logged:
                        log_event("ingest.waiting", "warning", dependency=name)
                        logged = True
                    if time.monotonic() > deadline:
                        raise Stop(EXIT_UNREACHABLE, f"{name} did not answer within {self.o.wait_seconds} seconds")
                    await asyncio.sleep(1.0)

    def _real_owner_step(self) -> list[str]:
        try:
            probe = connect_with_retry(host=self.o.db_host, port=self.o.db_port, dbname=self.o.db_name,
                                       user="record_owner", password=self.o.owner_password,
                                       wait_seconds=self.o.wait_seconds)
            probe.close()
        except MigrationError as exc:
            raise Stop(EXIT_UNREACHABLE, str(exc)) from None
        try:
            return store_module.owner_step(host=self.o.db_host, port=self.o.db_port, dbname=self.o.db_name,
                                           password=self.o.owner_password,
                                           migrations_dir=self.generated.migrations_dir, walls=self.generated.walls,
                                           wait_seconds=self.o.wait_seconds)
        except MigrationError as exc:
            raise Stop(EXIT_GENERATED, str(exc)) from None
        except psycopg.Error as exc:
            raise Stop(EXIT_GENERATED, f"the walls could not be registered ({exc.sqlstate})") from None

    async def _register(self) -> None:
        generated = self.generated
        for what, call in (("owners", self.catalog.put_owners), ("glossary", self.catalog.put_glossary)):
            response = await call(generated)
            if response.status_code != 200:
                raise Stop(EXIT_BATCH_FAILED, f"catalog-api refused the {what} ({error_code(response)}); nothing loaded")
        for pid in load_order(generated.plans):
            plan = generated.plans[pid]
            body = registration_body(plan, generated.products[pid], generated.walls, self.o.region)
            response = await self.catalog.register(pid, body)
            if response.status_code in (200, 201):
                self.registered.add(pid)
                continue
            problem = product_problem(plan, generated)
            code = error_code(response)
            if problem is not None and code == CATALOG_CODE[problem[0]]:
                log_event("ingest.catalog_refused_as_expected", "warning", product=pid, code=code)
            else:
                self.catalog_refused.add(pid)
                log_event("ingest.catalog_refused", "error", product=pid, status=response.status_code, code=code)

    def _log_unknown_folders(self) -> None:
        for root in self.o.landing_dirs:
            try:
                names = sorted(os.listdir(root))
            except OSError:
                log_event("ingest.landing_root_missing", "warning", root=root)
                continue
            for name in names:
                if os.path.isdir(os.path.join(root, name)) and name not in self.generated.plans:
                    log_event("landing_unknown_product", "warning", folder=name)

    # ------------------------------------------------------------ one product

    def _folder(self, pid: str) -> str | None:
        for root in self.o.landing_dirs:
            path = os.path.join(root, pid)
            if os.path.isdir(path):
                return path
        return None

    async def _product(self, plan: Plan, tally: ProductTally) -> None:
        pid = plan.product
        folder = self._folder(pid)
        if folder is None:
            log_event("landing_missing", "info", product=pid)
            return
        try:
            with open(os.path.join(folder, MANIFEST), "rb") as handle:
                manifest = json.loads(handle.read().decode("utf-8"))
        except FileNotFoundError:
            log_event("landing_incomplete", "warning", product=pid)
            return
        except (OSError, ValueError):
            manifest = None
        if not isinstance(manifest, dict) or manifest.get("complete") is not True:
            log_event("landing_incomplete", "warning", product=pid)
            return
        files = {item.get("name"): item for item in manifest.get("files") or [] if isinstance(item, dict)}
        mismatch = (manifest.get("product") != pid or manifest.get("contract_version") != plan.contract_version
                    or manifest.get("cell") not in (None, self.o.cell))
        problem = product_problem(plan, self.generated)
        for obj_name in plan.object_order():
            name = plan.objects[obj_name]["file"]
            if mismatch:
                await self._failed_batch(plan, name, "", "manifest_mismatch", tally)
                continue
            if name not in files:
                log_event("landing_file_missing", "warning", product=pid, file=name)
                continue
            try:
                with open(os.path.join(folder, name), "rb") as handle:
                    data = handle.read()
            except OSError:
                await self._failed_batch(plan, name, files[name].get("sha256") or "", "file_unreadable", tally)
                continue
            sha = hashlib.sha256(data).hexdigest()
            if sha != files[name].get("sha256"):
                await self._failed_batch(plan, name, sha, "file_hash_mismatch", tally)
                continue
            if self.writer.already_loaded(pid, name, sha):
                log_event("ingest.file_already_loaded", "info", product=pid, file=name)
                continue
            if pid in self.catalog_refused:
                await self._failed_batch(plan, name, sha, "catalog_refused", tally)
                continue
            await self._batch(plan, obj_name, name, sha, data, tally, problem)
        await self._report(plan, tally)

    async def _failed_batch(self, plan: Plan, name: str, sha: str, reason: str, tally: ProductTally) -> None:
        """A file that is a failed batch without being read (A4, A6)."""
        batch_id = new_id("bat")
        now = clock.now()
        self.writer.open_batch(batch_id, plan.product, name, sha or "-", now)
        opened = await self._opened(batch_id, plan, name, sha or "-")
        self.writer.fail_batch(batch_id, clock.now())
        await self._closed(opened, batch_id, "failed", 0, 0, 0, {}, None, reason)
        tally.batches += 1
        tally.failed += 1
        self.summary.failed_batches += 1
        log_event("ingest.batch", "error", product=plan.product, file=name, batch_id=batch_id, status="failed",
                  reason=reason)

    async def _opened(self, batch_id: str, plan: Plan, name: str, sha: str) -> str:
        try:
            return await self.audit.opened("ingest.batch.opened", fields={
                "batch_id": batch_id, "product_id": plan.product, "landing_file": name, "file_sha256": sha,
                "contract_version": plan.contract_version})
        except IfpError:
            self.writer.fail_batch(batch_id, clock.now())
            raise Stop(EXIT_UNREACHABLE, "audit-service did not accept ingest.batch.opened; the file was not read") from None

    async def _closed(self, opened: str, batch_id: str, status: str, read: int, accepted: int, rejected: int,
                      by_reason: dict, score: str | None, reason: str | None) -> None:
        try:
            await self.audit.closed(opened, "ingest.batch.closed", outcome="ok" if reason is None else "error",
                                    reason_code=reason, fields={
                                        "batch_id": batch_id, "status": status, "rows_read": read,
                                        "rows_accepted": accepted, "rows_rejected": rejected,
                                        "rejects_by_reason": dict(sorted(by_reason.items())), "quality_score": score})
        except IfpError:
            raise Stop(EXIT_UNREACHABLE, "audit-service did not accept ingest.batch.closed") from None

    async def _lineage(self, event_type: str, plan: Plan, name: str, batch_id: str) -> bool:
        if plan.product not in self.registered:
            return True
        event = lineage_event(event_type, cell=self.o.cell, plan=plan, landing_file=name, batch_id=batch_id,
                              event_time=clock.ts(clock.now()))
        try:
            response = await self.catalog.lineage(event)
        except CatalogDown:
            response = None
        if response is None or response.status_code not in (200, 201):
            log_event("ingest.lineage_refused", "error", product=plan.product, event_type=event_type,
                      status=None if response is None else response.status_code,
                      code=None if response is None else error_code(response))
            return False
        return True

    async def _batch(self, plan: Plan, obj_name: str, name: str, sha: str, data: bytes, tally: ProductTally,
                     problem: tuple | None) -> None:
        """A8: one landing file."""
        pid = plan.product
        batch_id = new_id("bat")
        started = clock.now()
        self.writer.open_batch(batch_id, pid, name, sha, started)                # 1
        opened = await self._opened(batch_id, plan, name, sha)                    # 2
        if not await self._lineage("START", plan, name, batch_id):                # 3
            self.summary.reporting_failed += 1
        lines = split_lines(data)
        try:                                                                      # 4, 5
            if problem is not None:
                result = self.writer.refuse_file(lines, batch_id=batch_id, product=pid,
                                                 target_table=plan.objects[obj_name]["writes"][0]["table"],
                                                 reason=problem[0], detail=problem[1])
            else:
                pipeline = FilePipeline(plan, obj_name, self.generated.checks[pid], cell=self.o.cell,
                                        region=self.o.region, walls=self.writer.registered_walls(), batch_id=batch_id,
                                        started=started, now=clock.now(), columns=self.writer.columns(),
                                        class_of_table=self.generated.class_of_table, wall_stage=self.o.wall_stage)
                result = self.writer.load_file(pipeline, lines, batch_id=batch_id, product=pid,
                                               chunk_rows=max(1, self.o.insert_rows))
        except Exception as exc:  # anything but a row: the batch fails, the run goes on
            await self._batch_failed(plan, name, batch_id, opened, exc, tally)
            return
        score = score_text(result.score_passed, result.rows_accepted)
        await self._closed(opened, batch_id, "done", result.rows_read, result.rows_accepted, result.rows_rejected,
                           result.rejects_by_reason, score, None)                 # 6
        if not await self._lineage("COMPLETE", plan, name, batch_id):
            self.summary.reporting_failed += 1
        tally.batches += 1
        tally.rows_read += result.rows_read
        tally.accepted += result.rows_accepted
        tally.rejected += result.rows_rejected
        tally.duplicate += result.rows_duplicate
        tally.score_passed += result.score_passed
        tally.last_batch = batch_id
        if result.last_known_at and (tally.last_known_at is None or result.last_known_at > tally.last_known_at):
            tally.last_known_at = result.last_known_at
        log_event("ingest.batch", product=pid, file=name, batch_id=batch_id, status="done", rows_read=result.rows_read,
                  rows_accepted=result.rows_accepted, rows_rejected=result.rows_rejected,
                  rows_duplicate=result.rows_duplicate, rejects_by_reason=_flat(result.rejects_by_reason))

    async def _batch_failed(self, plan: Plan, name: str, batch_id: str, opened: str, exc: Exception,
                            tally: ProductTally) -> None:
        reason = "batch_defect" if isinstance(exc, store_module.BatchDefect) else "database_error"
        log_event("ingest.batch", "error", product=plan.product, file=name, batch_id=batch_id, status="failed",
                  reason=reason, error=type(exc).__name__, sqlstate=getattr(exc, "sqlstate", None))
        try:
            self.writer.fail_batch(batch_id, clock.now())
        except psycopg.Error:
            # The connection is gone: a new one marks the batch, or the run stops.
            try:
                self.writer.close()
            except Exception:
                pass
            try:
                self.writer = self._writer_factory()
            except MigrationError as again:
                raise Stop(EXIT_UNREACHABLE, str(again)) from None
            if not self.writer.take_run_lock(self.o.wait_seconds):
                raise Stop(EXIT_UNREACHABLE, "the run lock could not be taken again")
            self.writer.fail_batch(batch_id, clock.now())
        await self._closed(opened, batch_id, "failed", 0, 0, 0, {}, None, reason)
        await self._lineage("FAIL", plan, name, batch_id)
        tally.batches += 1
        tally.failed += 1
        self.summary.failed_batches += 1

    async def _report(self, plan: Plan, tally: ProductTally) -> None:
        """A10: quality and freshness after a product with at least one new batch."""
        pid = plan.product
        if not tally.last_batch or pid not in self.registered:
            return
        now = clock.now()
        quality = {"measured_at": clock.ts(now), "batch_id": tally.last_batch,
                   "score": score_text(tally.score_passed, tally.accepted), "checks_passed": tally.score_passed,
                   "checks_failed": tally.accepted - tally.score_passed,
                   "target": self.generated.products[pid]["quality_target"]}
        calls = [("quality", self.catalog.quality(pid, quality))]
        if tally.last_known_at is not None:
            calls.append(("freshness", self.catalog.freshness(pid, {"last_loaded_at": clock.ts(now),
                                                                    "last_known_at": clock.ts(tally.last_known_at)})))
        for what, call in calls:
            try:
                response = await call
                if what == "quality" and response.status_code == 409 and error_code(response) == "already_recorded":
                    # a score of this product was recorded in the same second (two runs close
                    # together): measured_at is whole seconds, so take the next one
                    await asyncio.sleep(1.05)
                    quality["measured_at"] = clock.ts(clock.now())
                    response = await self.catalog.quality(pid, quality)
            except CatalogDown:
                response = None
            if response is None or response.status_code not in (200, 201):
                self.summary.reporting_failed += 1
                log_event("ingest.catalog_report_refused", "error", product=pid, what=what,
                          status=None if response is None else response.status_code,
                          code=None if response is None else error_code(response))

    def _log_product(self, pid: str, tally: ProductTally) -> None:
        log_event("ingest.product", product=pid, batches=tally.batches, rows_read=tally.rows_read,
                  rows_accepted=tally.accepted, rows_rejected=tally.rejected, rows_duplicate=tally.duplicate,
                  failed_batches=tally.failed,
                  quality_score=score_text(tally.score_passed, tally.accepted) if tally.last_batch else None)
