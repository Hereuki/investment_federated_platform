"""ingest-batch: EP1. python -m app.cli run [--product ID] | status   (api/ingest.md, A5 and A12).

Exit codes: 0 every found file is loaded or was loaded before; 1 a batch failed; 2 the generated
files are faulty or a migration failed; 3 a dependency was not reachable in time, or the audit
service refused an opened event.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import sys
import time

import psycopg

from ifp_common.audit import AuditClient
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.ids import new_id
from ifp_common.logging import log_event, setup_logging
from ifp_common.migrate import apply_migrations

from app.config import Settings, load_settings
from app.generated import Generated, PlanError, object_order, product_order
from app.load import BatchDefect, Loader, file_sha256, product_check

EXIT_OK, EXIT_BATCH_FAILED, EXIT_GENERATED, EXIT_UNREACHABLE = 0, 1, 2, 3
MIGRATION_LOCK = 7810


class Unreachable(Exception):
    pass


class Catalog:
    """Registration in catalog-api. A catalog that answers 501 not_implemented is the skeleton
    stub of the demo branch: it is logged once and left out for the rest of the run."""

    def __init__(self, settings: Settings):
        self.client = service_client("catalog-api", settings.catalog_url)
        self.built = True

    async def call(self, method: str, path: str, body: dict) -> bool:
        if not self.built:
            return False
        response = await self.client.request(method, path, json=body)
        if response.status_code == 501:
            self.built = False
            log_event("catalog_not_built", "warning", path=path)
            return False
        if response.status_code >= 300:
            raise IfpError(response.status_code, "catalog_refused", "The catalog refused the call.")
        return True


def _connect(settings: Settings, user: str, password: str) -> psycopg.Connection:
    return psycopg.connect(host=settings.record_db_host, port=settings.record_db_port,
                           dbname=settings.record_db_name, user=user, password=password,
                           application_name="ingest-batch", connect_timeout=10)


def _connect_waiting(settings: Settings, deadline: float) -> psycopg.Connection:
    while True:
        try:
            return _connect(settings, "ingest_writer", settings.ifp_pw_ingest_writer.get_secret_value())
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise Unreachable("record-db") from None
            time.sleep(2)


def _landing_folders(settings: Settings) -> dict:
    found = {}
    for root in settings.landing_dirs.split(":"):
        if not os.path.isdir(root):
            log_event("landing_root_missing", "warning", root=root)
            continue
        for name in sorted(os.listdir(root)):
            folder = os.path.join(root, name)
            if os.path.isdir(folder) and name not in found:
                found[name] = folder
    return found


def _manifest(folder: str) -> dict | None:
    try:
        with open(os.path.join(folder, "_manifest.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("complete") is True else None


def _catalog_body(entry: dict, settings: Settings, walls: dict) -> dict:
    body = dict(entry)
    kind = entry["residency"]["kind"]
    body["residency"] = "GLOBAL" if kind == "global" else settings.ifp_region
    rule = dict(entry["wall_rule"])
    if rule["kind"] == "column":
        rule["walls"] = sorted(w for w, info in walls.items() if info["kind"] == rule["wall_key"])
    body["wall_rule"] = rule
    return body


async def run(settings: Settings, only: str | None = None) -> int:
    started_run = time.monotonic()
    deadline = started_run + settings.ingest_wait_seconds
    try:
        gen = Generated.load(settings.ingest_generated_dir, settings.ifp_cell)
        order = product_order(gen.plans)
        objects = {pid: object_order(plan) for pid, plan in gen.plans.items()}
    except PlanError as exc:
        print(f"ingest-batch: {exc}", file=sys.stderr)
        return EXIT_GENERATED

    # 1 and 2: wait, then release.loaded must be accepted.
    audit = AuditClient(settings.audit_url)
    while True:
        try:
            await audit.release_loaded(gen.release)
            break
        except IfpError:
            if time.monotonic() > deadline:
                print("ingest-batch: audit-service did not accept release.loaded in time", file=sys.stderr)
                return EXIT_UNREACHABLE
            await asyncio.sleep(2)

    # 3: migrations and this cell's walls, as record_owner; that connection is closed before any read.
    owner_pw = settings.ifp_pw_record_owner.get_secret_value()
    try:
        applied = apply_migrations(host=settings.record_db_host, port=settings.record_db_port,
                                   dbname=settings.record_db_name, user="record_owner", password=owner_pw,
                                   folder=gen.migrations, lock_key=MIGRATION_LOCK, schema="ctl",
                                   connect_wait_seconds=max(1, deadline - time.monotonic()))
    except psycopg.OperationalError:
        print("ingest-batch: record-db was not reachable in time", file=sys.stderr)
        return EXIT_UNREACHABLE
    except Exception as exc:  # MigrationError or a failed file
        print(f"ingest-batch: a migration failed ({type(exc).__name__})", file=sys.stderr)
        return EXIT_GENERATED
    log_event("migrations_applied", files=applied)
    with _connect(settings, "record_owner", owner_pw) as owner, owner.cursor() as cur:
        for wid, wall in sorted(gen.walls.items()):
            cur.execute("INSERT INTO ctl.wall (wall_id, kind, label) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                        (wid, wall["kind"], wall["label"]))

    try:
        conn = _connect_waiting(settings, deadline)
    except Unreachable:
        return EXIT_UNREACHABLE
    # 4: control tables, as ingest_writer.
    with conn.transaction(), conn.cursor() as cur:
        for pid in sorted(gen.plans):
            plan = gen.plans[pid]
            cur.execute("INSERT INTO ctl.data_product (product_id, family, synthetic, records_availability, "
                        "contract_version) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                        (pid, plan["family"], plan["synthetic"], plan["records_availability"],
                         plan["contract_version"]))

    # 5: catalog.
    catalog = Catalog(settings)
    entries = {e["product"]: e for e in gen.catalog["products"]}
    refused = set()
    try:
        if await catalog.call("PUT", "/v1/owners", {"owners": gen.catalog["owners"]}):
            for pid in order:
                if pid in entries:
                    try:
                        await catalog.call("PUT", f"/v1/products/{pid}", _catalog_body(entries[pid], settings, gen.walls))
                    except IfpError:
                        refused.add(pid)
    except IfpError:
        print("ingest-batch: catalog-api was not reachable", file=sys.stderr)
        return EXIT_UNREACHABLE

    loader = Loader(conn, gen.walls, settings.ifp_region)
    folders = _landing_folders(settings)
    failed = 0
    totals = {"files": 0, "rows_accepted": 0, "rows_rejected": 0}
    for pid in order:
        if only and pid != only:
            continue
        plan = gen.plans[pid]
        folder = folders.get(pid)
        if folder is None:
            log_event("landing_missing", product=pid)
            continue
        manifest = _manifest(folder)
        if manifest is None:
            log_event("landing_incomplete", product=pid)
            continue
        listed = {f["name"]: f for f in manifest.get("files") or []}
        mismatch = (manifest.get("product") != pid or manifest.get("contract_version") != plan["contract_version"]
                    or manifest.get("cell") not in (None, settings.ifp_cell))
        forced = product_check(plan, gen.plans, entries.get(pid))
        product_result = {"accepted": 0, "rejected": 0, "score_passed": 0, "last_batch": None, "known_at": None}
        for name in objects[pid]:
            obj = plan["objects"][name]
            path = os.path.join(folder, obj["file"])
            if obj["file"] not in listed or not os.path.isfile(path):
                log_event("landing_file_missing", product=pid, file=obj["file"])
                continue
            sha = file_sha256(path)
            if loader.already_loaded(pid, obj["file"], sha):
                continue
            batch_id = new_id("bat")
            started = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
            failure = None
            if mismatch:
                failure = "manifest_mismatch"
            elif sha != listed[obj["file"]].get("sha256"):
                failure = "file_hash_mismatch"
            elif pid in refused:
                failure = "catalog_refused"
            if failure:
                loader.open_batch(batch_id, pid, obj["file"], sha, started, status="failed")
                log_event("batch_failed", "error", product=pid, file=obj["file"], reason=failure)
                failed += 1
                continue
            loader.open_batch(batch_id, pid, obj["file"], sha, started)
            try:
                opened = await audit.opened("ingest.batch.opened", fields={
                    "batch_id": batch_id, "product_id": pid, "landing_file": obj["file"], "file_sha256": sha,
                    "contract_version": plan["contract_version"]})
            except IfpError:
                loader.fail_batch(batch_id)
                print("ingest-batch: audit-service refused ingest.batch.opened", file=sys.stderr)
                return EXIT_UNREACHABLE
            try:
                checks = [c for c in gen.checks.get(pid, []) if c["object"] == name]
                result = loader.load_file(plan, obj, checks, path, batch_id, started, forced)
            except (BatchDefect, psycopg.Error, OSError) as exc:
                loader.fail_batch(batch_id)
                failed += 1
                log_event("batch_failed", "error", product=pid, file=obj["file"], reason=type(exc).__name__)
                await audit.closed(opened, "ingest.batch.closed", outcome="error", reason_code="batch_failed",
                                   fields={"batch_id": batch_id, "status": "failed"})
                continue
            await audit.closed(opened, "ingest.batch.closed", fields={
                "batch_id": batch_id, "status": "done", "rows_read": result.rows_read,
                "rows_accepted": result.rows_accepted, "rows_rejected": result.rows_rejected,
                "rejects_by_reason": dict(sorted(result.rejects.items())), "quality_score": result.quality()})
            log_event("batch_done", product=pid, file=obj["file"], rows_read=result.rows_read,
                      rows_accepted=result.rows_accepted, rows_rejected=result.rows_rejected,
                      rows_duplicate=result.rows_duplicate,
                      rejects_by_reason=[f"{k}:{v}" for k, v in sorted(result.rejects.items())])
            totals["files"] += 1
            totals["rows_accepted"] += result.rows_accepted
            totals["rows_rejected"] += result.rows_rejected
            product_result["accepted"] += result.rows_accepted
            product_result["rejected"] += result.rows_rejected
            product_result["score_passed"] += result.score_passed
            product_result["last_batch"] = batch_id
            if result.last_known_at and (product_result["known_at"] is None or
                                         result.last_known_at > product_result["known_at"]):
                product_result["known_at"] = result.last_known_at
        if product_result["last_batch"]:
            score = (f"{product_result['score_passed'] / product_result['accepted']:.3f}"
                     if product_result["accepted"] else None)
            log_event("product_loaded", product=pid, rows_accepted=product_result["accepted"],
                      rows_rejected=product_result["rejected"], quality_score=score)
            try:
                if score is not None:
                    await catalog.call("POST", f"/v1/products/{pid}/quality", {
                        "score": score, "checks_passed": product_result["score_passed"],
                        "checks_failed": product_result["accepted"] - product_result["score_passed"],
                        "target": entries.get(pid, {}).get("quality_target"), "batch_id": product_result["last_batch"]})
                await catalog.call("PUT", f"/v1/products/{pid}/freshness", {
                    "last_loaded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "last_known_at": product_result["known_at"].strftime("%Y-%m-%dT%H:%M:%SZ")
                    if product_result["known_at"] else None})
            except IfpError:
                log_event("catalog_report_failed", "warning", product=pid)
    conn.close()
    await audit.aclose()
    log_event("run_done", failed_batches=failed, seconds=round(time.monotonic() - started_run, 1), **totals)
    return EXIT_BATCH_FAILED if failed else EXIT_OK


def status(settings: Settings) -> int:
    with _connect(settings, "ingest_writer", settings.ifp_pw_ingest_writer.get_secret_value()) as conn:
        rows = conn.execute("SELECT product_id, count(*), sum(rows_read), sum(rows_accepted), sum(rows_rejected), "
                            "max(finished_at) FROM ctl.ingest_batch WHERE status = 'done' GROUP BY product_id "
                            "ORDER BY product_id").fetchall()
    for pid, batches, read, accepted, rejected, last in rows:
        print(f"{pid} batches={batches} read={read} accepted={accepted} rejected={rejected} last={last}")
    return EXIT_OK


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    parser.add_argument("command", choices=("run", "status"))
    parser.add_argument("--product", default=None)
    args = parser.parse_args(argv)
    settings = load_settings()
    setup_logging()
    if args.command == "status":
        return status(settings)
    return asyncio.run(run(settings, args.product))


if __name__ == "__main__":
    sys.exit(main())
