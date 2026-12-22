"""The queue worker (projection-builder.md, sections 4 to 8), demo depth.

One request at a time: claim at the registry, ask the policy engine, audit build.started,
select / weight / embed / write in a worker thread, lock, reserve a slot, write the
credential and assignment files, wait for the slot, run the publish tests, switch live.
On a failure: tell the registry, empty the slot, remove the files, drop the schema, retire,
audit build.failed.
"""

import asyncio
import datetime
import json
import os
import secrets

from ifp_common import clock
from ifp_common.audit import AuditClient
from ifp_common.errors import IfpError
from ifp_common.http import service_client
from ifp_common.logging import log_event, where

from app import build, checks
from app.build import BuildFailed, DependencyDown, Job
from app.questions import fill, fill_cell, holds_here, matches

STRUCTURAL_TESTS = 8  # S1 to S8


def _atomic_write(path: str, document: dict) -> None:
    """Temporary name in the same folder, flushed, mode 0440, renamed (tokens.md, 6)."""
    temporary = path + ".tmp"
    if os.path.exists(temporary):
        os.remove(temporary)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(document, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o440)
    os.replace(temporary, path)


class Worker:
    def __init__(self, settings, generated):
        self.settings = settings
        self.gen = generated
        self.registry = service_client("registry-api", settings.registry_url)
        self.opa = service_client("opa", settings.opa_url)
        self.session = service_client("session-service", settings.session_url)
        self.audit = AuditClient(settings.audit_url)
        self.status = {"claimed": None, "step": "idle"}

    # ------------------------------------------------------------------ helpers

    def _slot_file(self, slot_no: int) -> str:
        return os.path.join(self.settings.slots_dir, f"slot-{slot_no:02d}", "assignment.json")

    def _slot_client(self, slot_no: int):
        url = self.settings.slot_url_template.replace("{nn}", f"{slot_no:02d}")
        return service_client(f"ontop-slot-{slot_no:02d}", url)

    async def _registry(self, method: str, path: str, body: dict | None = None):
        response = await self.registry.request(method, path, json=body)
        return self.registry.pass_on(response)

    async def _audit_until_written(self, event_type: str, **kw) -> str:
        pause = 1
        while True:
            try:
                return await self.audit.event(event_type, **kw)
            except IfpError:
                log_event("audit_unavailable", "warning", event_type=event_type)
                await asyncio.sleep(pause)
                pause = min(pause * 2, 10)

    # ------------------------------------------------------------------ loop

    async def run(self) -> None:
        try:
            await self._audit_until_written("release.loaded", fields={
                "release": self.gen.release["release"], "ontology_version": self.gen.release["ontology_version"],
                "compiler_version": self.gen.release["compiler_version"], "parts": self.gen.release["parts"],
                "contract_versions": self.gen.release["contract_versions"]})
        except (KeyError, ValueError) as exc:
            log_event("release_not_recorded", "error", exception=type(exc).__name__)
        while True:
            try:
                response = await self.registry.request("POST", "/v1/build-requests/claim", json={})
            except IfpError:
                await asyncio.sleep(self.settings.builder_poll_seconds)
                continue
            if response.status_code == 204:
                await asyncio.sleep(self.settings.builder_poll_seconds)
                continue
            if response.status_code != 200:
                log_event("claim_refused", "warning", status=response.status_code)
                await asyncio.sleep(max(self.settings.builder_poll_seconds, 5))
                continue
            claim = response.json()
            self.status["claimed"] = claim["request"]["request_id"]
            try:
                await self.handle(claim)
            except Exception as exc:  # never let one request stop the loop
                log_event("request_crashed", "error", exception=type(exc).__name__, at=where(exc))
                await asyncio.sleep(5)
            self.status.update(claimed=None, step="idle")

    async def ask_policy(self, claim: dict, plan: dict | None) -> dict:
        request = claim["request"]
        body = {"input": {
            "cell": self.settings.ifp_cell, "region": self.settings.ifp_region, "caller": "projection-builder",
            "request": {k: request.get(k) for k in ("request_id", "kind", "projection", "wall_scope", "time_mode",
                                                     "as_of", "known_at", "requested_by")},
            "spec": {"row_cap": int(plan["row_cap"]) if plan else 0},
            "state": claim.get("state", {}),
        }}
        pause = 1
        while True:
            try:
                response = await self.opa.request("POST", "/v1/data/ifp/build", json=body)
                if response.status_code == 200:
                    answer = response.json()
                    return {"decision_id": answer.get("decision_id"), **(answer.get("result") or {})}
            except (IfpError, ValueError):
                pass
            log_event("policy_unavailable", "warning")
            await asyncio.sleep(pause)
            pause = min(pause * 2, 10)

    async def handle(self, claim: dict) -> None:
        request, build_id = claim["request"], claim["build_id"]
        projection, wall_scope = request["projection"], request["wall_scope"]
        ids = {"build_id": build_id, "wall_scope": wall_scope}
        if claim.get("resumed"):
            await asyncio.to_thread(self._drop_quietly, build_id)
        plan = self.gen.plans.get(projection)
        self.status["step"] = "policy"
        decision = await self.ask_policy(claim, plan)
        ids["decision_id"] = decision.get("decision_id")
        if not decision.get("allow"):
            code = (decision.get("deny") or ["policy_denied"])[0]
            await self._registry("POST", f"/v1/build-requests/{request['request_id']}/refuse",
                                 {"refusal_code": code, "decision_id": decision.get("decision_id")})
            await self._audit_until_written("build.failed", outcome="refused", reason_code=code, ids=ids,
                                            fields={"request_id": request["request_id"], "projection": projection,
                                                    "step": "policy", "publish_tests_failed": 0})
            log_event("build_refused", ids=ids, code=code)
            return
        job = self._job(claim, plan)
        await self._audit_until_written("build.started", ids=ids, fields={
            "request_id": job.request_id, "projection": projection, "kind": job.kind, "time_mode": job.time_mode,
            "as_of": job.as_of.isoformat(), "known_at": clock.ts(job.known_at), "cutoff": clock.ts(job.cutoff),
            "spec_version": plan.get("version") if plan else None})
        if plan is None:
            # No compiled plan for this projection in this release (demo branch: risk only).
            await self._fail(job, ids, "internal_error", "select", None)
            return
        started = clock.now()
        for attempt in range(1, self.settings.builder_max_attempts + 1):
            slot_no = None
            try:
                slot_no = await self._make(job, plan, ids)
                await self._switch(job, plan, ids, slot_no, started)
                return
            except DependencyDown as down:
                log_event("dependency_down", "warning", ids=ids, dependency=down.dependency, attempt=attempt)
                if slot_no is not None or getattr(down, "slot_no", None) is not None \
                        or attempt == self.settings.builder_max_attempts:
                    await self._fail(job, ids, "dependency_unavailable", down.step, getattr(down, "slot_no", None))
                    return
                await asyncio.to_thread(self._drop_quietly, job.build_id)
                job.locked = False
                await asyncio.sleep(min(2 ** attempt, 10))
            except BuildFailed as failed:
                await self._fail(job, ids, failed.code, failed.step, getattr(failed, "slot_no", None),
                                 getattr(failed, "tests_failed", 0))
                return
            except Exception as exc:
                log_event("build_internal_error", "error", ids=ids, exception=type(exc).__name__, at=where(exc))
                await self._fail(job, ids, "internal_error", self.status.get("step", "select"),
                                 getattr(exc, "slot_no", None))
                return

    def _job(self, claim: dict, plan: dict | None) -> Job:
        request = claim["request"]
        now = clock.now().replace(microsecond=0)
        if request.get("time_mode") == "fixed":
            as_of = datetime.date.fromisoformat(request["as_of"])
            known_at = datetime.datetime.fromisoformat(request["known_at"].replace("Z", "+00:00"))
            mode = "structural"
        else:
            demo = self.settings.ifp_demo_date
            as_of = datetime.date.fromisoformat(demo) if demo else now.date()
            known_at = now
            mode = "full"
        job = Job(build_id=claim["build_id"], request_id=request["request_id"], projection=request["projection"],
                  wall_scope=request["wall_scope"], walls=list(claim.get("walls") or []), region=claim["region"],
                  kind=request["kind"], time_mode=request["time_mode"], as_of=as_of, known_at=known_at, cutoff=now,
                  publish_tests_mode=mode)
        job.tests_planned = STRUCTURAL_TESTS + (len(self._question_entries(job)) if mode == "full" else 0)
        return job

    def _question_entries(self, job: Job) -> list:
        agent = self.gen.agent_of_projection(job.projection)
        slug = job.wall_scope.split("-", 1)[1]
        cell = self.settings.ifp_cell
        out = []
        for entry in self.gen.questions.get(agent, []):
            entry = fill_cell(entry, cell)
            if holds_here(entry, cell, slug):
                out.append(entry)
        return out

    # ------------------------------------------------------------------ the build

    async def _make(self, job: Job, plan: dict, ids: dict) -> int:
        settings = self.settings
        self.status["step"] = "select"
        data = await asyncio.to_thread(build.select, settings, plan, job)
        self.status["step"] = "weight"
        build.weigh(plan, data)
        self.status["step"] = "embed"
        chunk_rows = build.chunks(plan, data)
        vectors = await asyncio.to_thread(build.embed, settings, job, [c["text"] for c in chunk_rows])
        for row, vector in zip(chunk_rows, vectors):
            row["embedding"] = build.vector_text(vector)
        self.status["step"] = "publish"
        contract = self.gen.agent_of_projection(job.projection)
        await asyncio.to_thread(
            build.write, settings, plan, job, data, chunk_rows, self.gen.release,
            self.gen.contracts.get(contract, {}).get("version", "1.0.0"),
            self.gen.mapping_versions[job.projection], self.gen.policy_version)
        try:
            await asyncio.to_thread(build.lock, settings, job)
        except Exception:
            raise DependencyDown("serving_db", "publish") from None
        try:
            reserved = await self._registry("POST", f"/v1/builds/{job.build_id}/reserve-slot", {})
        except IfpError as exc:
            # 409 no_free_slot or build_state_conflict (registry-api.md, 5.10): a refusal, not an outage.
            if exc.status == 409:
                raise BuildFailed(exc.code if exc.code in ("no_free_slot", "build_state_conflict")
                                  else "no_free_slot", "publish") from None
            raise DependencyDown("registry", "publish") from None
        slot = reserved.json()
        slot_no, generation = int(slot["slot_no"]), int(slot["generation"])
        self.status.update(step="test", slot_no=slot_no)
        try:
            db = {"host": settings.serving_db_host, "port": settings.serving_db_port, "name": settings.serving_db_name,
                  "schema": job.build_id, "user": "r_" + job.build_id[2:], "password": job.password}
            _atomic_write(os.path.join(settings.build_creds_dir, f"{job.build_id}.json"),
                          {"version": 1, "build_id": job.build_id, "slot_no": slot_no, "db": db})
            _atomic_write(self._slot_file(slot_no), {
                "version": 1, "generation": generation, "slot_no": slot_no, "state": "assigned",
                "build_id": job.build_id, "projection": job.projection, "contract": contract,
                "wall_scope": job.wall_scope, "region": job.region, "mapping": job.projection, "db": db,
                "assigned_at": clock.ts(clock.now())})
        except OSError:
            raise _with_slot(BuildFailed("slot_not_ready", "publish"), slot_no) from None
        try:
            await self._wait_for_slot(job, slot_no, generation)
            failed = await asyncio.to_thread(checks.structural, settings, job)
            failed += await self._slot_tests(job, slot_no)
        except (BuildFailed, DependencyDown) as exc:
            raise _with_slot(exc, slot_no) from None
        except Exception as exc:
            raise _with_slot(exc, slot_no)
        if failed:
            log_event("publish_tests_failed", "error", ids=ids, tests=failed)
            error = BuildFailed("publish_test_failed", "test")
            error.tests_failed = len(failed)
            raise _with_slot(error, slot_no)
        return slot_no

    async def _wait_for_slot(self, job: Job, slot_no: int, generation: int) -> None:
        client = self._slot_client(slot_no)
        deadline = asyncio.get_running_loop().time() + self.settings.builder_slot_ready_timeout_seconds
        try:
            while asyncio.get_running_loop().time() < deadline:
                try:
                    response = await client.request("GET", "/v1/status")
                    if response.status_code == 200:
                        state = response.json()
                        if state.get("generation") == generation:
                            if state.get("state") == "ready" and state.get("build_id") == job.build_id:
                                return
                            if state.get("state") in ("assignment_invalid", "failed"):
                                log_event("slot_not_ready", "error", ids={"build_id": job.build_id},
                                          slot_no=slot_no, reason=state.get("reason"))
                                raise BuildFailed("slot_not_ready", "test")
                except IfpError:
                    pass
                await asyncio.sleep(1)
        finally:
            await client.aclose()
        raise BuildFailed("slot_not_ready", "test")

    async def _slot_tests(self, job: Job, slot_no: int) -> list[str]:
        """S7, S8 and the question tests, through the slot with a build-test session."""
        try:
            response = await self.session.request("POST", "/v1/build-test-sessions", json={
                "projection": job.projection, "wall_scope": job.wall_scope,
                "time_pair": {"mode": job.time_mode} if job.time_mode == "latest" else
                {"mode": "fixed", "as_of": job.as_of.isoformat(), "known_at": clock.ts(job.known_at)}})
            body = self.session.pass_on(response).json()
        except IfpError as exc:
            log_event("build_test_session_unavailable", "error", ids={"build_id": job.build_id},
                      status=exc.status, code=exc.code)
            raise DependencyDown("session_service", "test") from None
        token, sid = body["session_token"], body["session"]["sid"]
        client = self._slot_client(slot_no)
        failed: list[str] = []
        platform = {"_build_id": job.build_id, "_projection": job.projection,
                    "_wall_scope": job.wall_scope, "_region": job.region}

        async def run(query: str):
            answer = await client.request("POST", "/v1/sparql", bearer=token,
                                          json={"query": query, "build_id": job.build_id, "timeout_seconds": 20})
            if answer.status_code != 200:
                log_event("slot_query_refused", "warning", ids={"build_id": job.build_id},
                          status=answer.status_code)
                return None, ""
            return answer.json(), answer.text

        try:
            probe = self.gen.identity_probe
            result, _ = await run(fill(probe, {}, platform))
            if not (result and result.get("boolean") is True):
                failed.append("S7")
            other = dict(platform, _build_id="b_" + secrets.token_hex(16))
            result, _ = await run(fill(probe, {}, other))
            if not (result and result.get("boolean") is False):
                failed.append("S8")
            if job.publish_tests_mode == "full":
                contract = self.gen.agent_of_projection(job.projection)
                for entry in self._question_entries(job):
                    expect = entry["expect"]
                    template = self.gen.templates.get(contract, {}).get(expect["operation"])
                    if template is None:
                        failed.append(entry["id"])
                        continue
                    result, raw = await run(fill(template, expect.get("parameters") or {}, platform))
                    rows = (result or {}).get("results", {}).get("bindings", []) if result else None
                    problems = ["no_result"] if rows is None else matches(entry, rows, template, raw)
                    if problems:
                        log_event("question_test_failed", "error", ids={"build_id": job.build_id},
                                  test=entry["id"], problems=problems)
                        failed.append(entry["id"])
        finally:
            await client.aclose()
            try:
                await self.session.request("POST", f"/v1/sessions/{sid}/close", json={"reason": "work_done"})
            except IfpError:
                log_event("session_not_closed", "warning", ids={"build_id": job.build_id})
        return failed

    async def _switch(self, job: Job, plan: dict, ids: dict, slot_no: int, started) -> None:
        self.status["step"] = "switch"
        try:
            answer = (await self._registry("POST", f"/v1/builds/{job.build_id}/publish",
                                           {"manifest": job.manifest, "manifest_sha256": job.manifest_sha256})).json()
        except IfpError as exc:
            # A refusal of the registry (409, 422: registry-api.md, 5.11) keeps its own code;
            # only an outage is dependency_unavailable.
            if 400 <= exc.status < 500:
                raise _with_slot(BuildFailed(exc.code, "publish"), slot_no) from None
            raise _with_slot(DependencyDown("registry", "publish"), slot_no) from None
        elapsed = int((clock.now() - started).total_seconds() * 1000)
        await self._audit_until_written("build.published", ids={"build_id": job.build_id, "wall_scope": job.wall_scope},
                                        fields={"projection": job.projection, "slot_no": slot_no,
                                                "manifest_sha256": job.manifest_sha256,
                                                "rows_total": sum(job.row_counts.values()),
                                                "items_outside_view": job.manifest["items_outside_view"],
                                                "synthetic": job.manifest["synthetic"],
                                                "resident": job.manifest["resident"],
                                                "publish_tests_mode": job.publish_tests_mode,
                                                "publish_tests_passed": job.tests_planned,
                                                "publish_tests_failed": 0, "sources_left_out": [],
                                                "duration_ms": elapsed})
        log_event("build_live", ids={"build_id": job.build_id, "wall_scope": job.wall_scope}, slot_no=slot_no,
                  rows=sum(job.row_counts.values()))
        replaced = answer.get("replaced")
        if replaced and replaced.get("slot_no") is not None:
            asyncio.get_running_loop().create_task(self._drain(int(replaced["slot_no"])))

    async def _drain(self, slot_no: int) -> None:
        await asyncio.sleep(self.settings.slot_drain_seconds)
        await self._empty_slot(slot_no)

    async def _empty_slot(self, slot_no: int) -> None:
        try:
            released = (await self._registry("POST", f"/v1/slots/{slot_no}/release", {})).json()
            _atomic_write(self._slot_file(slot_no), {"version": 1, "generation": int(released["generation"]),
                                                     "slot_no": slot_no, "state": "idle"})
        except (IfpError, OSError, KeyError, ValueError):
            log_event("slot_not_emptied", "error", slot_no=slot_no)

    def _drop_quietly(self, build_id: str) -> None:
        try:
            build.drop(self.settings, build_id)
        except Exception as exc:
            log_event("drop_failed", "warning", ids={"build_id": build_id}, exception=type(exc).__name__)

    async def _fail(self, job: Job, ids: dict, code: str, step: str, slot_no: int | None,
                    tests_failed: int = 0) -> None:
        """Clean-up after a failure, in the order of section 8; each step is safe to repeat."""
        log_event("build_failed", "error", ids=ids, code=code, step=step)
        if step not in FAIL_STEPS:  # "switch" is the registry's publish step (registry-api.md, 5.12)
            step = "publish"
        try:
            failed = (await self._registry("POST", f"/v1/builds/{job.build_id}/fail",
                                           {"failure_code": code, "step": step})).json()
            if slot_no is None and failed.get("slot_no") is not None:
                slot_no = int(failed["slot_no"])  # a resumed build may hold a slot of an earlier try
        except (IfpError, ValueError, AttributeError) as exc:
            log_event("fail_not_recorded", "error", ids=ids, code=getattr(exc, "code", type(exc).__name__))
        if slot_no is not None:
            await self._empty_slot(slot_no)
        try:
            os.remove(os.path.join(self.settings.build_creds_dir, f"{job.build_id}.json"))
        except FileNotFoundError:
            pass
        except OSError:
            log_event("credential_file_not_removed", "error", ids=ids)
        await asyncio.to_thread(self._drop_quietly, job.build_id)
        try:
            await self._registry("POST", f"/v1/builds/{job.build_id}/retire", {})
        except IfpError as exc:
            log_event("retire_not_recorded", "warning", ids=ids, code=exc.code)
        await self._audit_until_written("build.failed", outcome="error", reason_code=code, ids=ids,
                                        fields={"request_id": job.request_id, "projection": job.projection,
                                                "step": step, "publish_tests_failed": tests_failed})


FAIL_STEPS = ("policy", "select", "weight", "augment", "embed", "publish", "test")


def _with_slot(exc: Exception, slot_no: int) -> Exception:
    exc.slot_no = slot_no
    return exc
