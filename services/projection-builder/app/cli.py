"""The command line of projection-builder (api/projection-builder.md, 14).

    docker compose exec projection-builder-<cell> python -m app.cli <command>

    rebuild --projection P --scope S   queue a standing rebuild (reason manual)      0 queued; 1 refused
    rebuild --all                      queue every standing build of the policy data  0
    rollback --projection P --scope S  make the previous build live again             0 done; 1 not possible
    expire --build B                   end a live requested build now, retire it      0 done; 1 not such a build
    refresh                            the refresh of standing builds, once           0
    reconcile                          the reconciliation, once                       0
    status                             the claimed request, its step, the slot files  0

It runs in the container next to the worker, with the same settings, keys and generated files.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import json
import sys

from ifp_common.logging import setup_logging

from app import files, generated, graph, store
from app.clients import Refused, Unavailable
from app.config import load_settings
from app.worker import BuildFailed, Worker, new_password, status_snapshot


def _worker() -> Worker:
    settings = load_settings()
    return Worker(settings, generated.load())


async def _rebuild(worker: Worker, projection: str | None, scope: str | None, everything: bool) -> int:
    pairs = worker.gen.standing_builds(worker.cell) if everything else [(projection, scope)]
    code = 0
    for p, s in pairs:
        answer = await worker._queue(p, s, "manual", only_if_no_live_build=False)
        if answer is None:
            print(f"{p} {s}: refused by the registry")
            code = 1
        else:
            print(f"{p} {s}: queued {answer['request_id']}{' (already queued)' if answer.get('existing') else ''}")
    return 0 if everything else code


async def _rollback(worker: Worker, projection: str, scope: str) -> int:
    """Reserve a slot for the previous build, write its files, wait for the slot, run the
    structural tests, publish with rollback: true."""
    previous = await worker.registry.builds(status="previous", kind="standing", projection=projection,
                                            wall_scope=scope)
    if not previous:
        print("no previous build")
        return 1
    build = await worker.registry.build(previous[0]["build_id"])
    creds = files.read_credentials(worker.settings, build["build_id"])
    if creds is None or not build.get("manifest"):
        print("the previous build has no credential file or manifest")
        return 1
    if build.get("slot_no") is not None:
        await worker.empty_slot(int(build["slot_no"]))  # its old slot still drains: release it first
    ctx = store.Ctx(build_id=build["build_id"], request_id=build.get("request_id") or "", projection=projection,
                    wall_scope=scope, walls=build["walls"], region=build["region"], kind=build["kind"],
                    time_mode=build["time_mode"], as_of=datetime.date.fromisoformat(build["as_of"]),
                    known_at=datetime.datetime.fromisoformat(build["known_at"].replace("Z", "+00:00")),
                    cutoff=datetime.datetime.fromisoformat(build["cutoff"].replace("Z", "+00:00")))
    try:
        reserved = await worker.registry.reserve_slot(ctx.build_id)
    except Refused as refused:
        print(f"no slot: {refused.code}")
        return 1
    slot_no, generation = int(reserved["slot_no"]), int(reserved["generation"])
    password = creds["db"]["password"]
    contract = worker.gen.contract_of(projection)
    plan = worker.gen.plans.get(projection)
    try:
        worker._write_credentials(ctx, slot_no, password)
        # A full reload (api/projection-builder.md 6a): the kept schema is exported again.
        export = await worker.load_graph(ctx, plan, contract, slot_no, generation, password)
        await worker.run_tests(ctx, slot_no, password, build["manifest"], "structural", export=export)
        await worker.registry.publish(ctx.build_id, build["manifest"], build["manifest_sha256"], rollback=True)
    except (BuildFailed, Refused, Unavailable) as exc:
        print(f"rollback not done: {getattr(exc, 'code', type(exc).__name__)}")
        await worker.empty_slot(slot_no)
        return 1
    print(f"{ctx.build_id} is live again on slot {slot_no}")
    return 0


async def _expire(worker: Worker, build_id: str) -> int:
    try:
        await worker.registry.expire(build_id)
    except Refused as refused:
        print(f"not a live requested build ({refused.code})")
        return 1
    for build in await worker.registry.due_for_retire():
        await worker.retire(build)
    print(f"{build_id} expired and retired")
    return 0


def _status(worker: Worker) -> int:
    print(json.dumps(status_snapshot(), sort_keys=True))
    count = 10
    for slot_no in range(1, count + 1):
        document = graph.read_assignment(worker.settings, slot_no)
        if document is None:
            print(f"neo4j-slot-{slot_no:02d}  no file")
        else:
            print(f"neo4j-slot-{slot_no:02d}  {document.get('state')}  generation {document.get('generation')}  "
                  f"{document.get('build_id') or ''}  {document.get('wall_scope') or ''}")
    return 0


async def _main(args) -> int:
    worker = _worker()
    try:
        if args.command == "rebuild":
            return await _rebuild(worker, args.projection, args.scope, args.all)
        if args.command == "rollback":
            return await _rollback(worker, args.projection, args.scope)
        if args.command == "expire":
            return await _expire(worker, args.build)
        if args.command == "refresh":
            for item in await worker.refresh():
                print(" ".join(item))
            return 0
        if args.command == "reconcile":
            print(json.dumps(await worker.reconcile(), sort_keys=True))
            return 0
        return _status(worker)
    finally:
        await worker.aclose()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    rebuild = sub.add_parser("rebuild")
    rebuild.add_argument("--projection")
    rebuild.add_argument("--scope")
    rebuild.add_argument("--all", action="store_true")
    rollback = sub.add_parser("rollback")
    rollback.add_argument("--projection", required=True)
    rollback.add_argument("--scope", required=True)
    expire = sub.add_parser("expire")
    expire.add_argument("--build", required=True)
    sub.add_parser("refresh")
    sub.add_parser("reconcile")
    sub.add_parser("status")
    args = parser.parse_args(argv)
    if args.command == "rebuild" and not args.all and not (args.projection and args.scope):
        parser.error("rebuild needs --projection and --scope, or --all")
    setup_logging()
    try:
        return asyncio.run(_main(args))
    except (Unavailable, store.DatabaseDown) as exc:
        print(f"a dependency cannot be reached: {getattr(exc, 'callee', getattr(exc, 'database', ''))}",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["main", "new_password"]
