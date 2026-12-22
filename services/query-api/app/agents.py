"""query-api-<cell> in mode agents: the REST surface of the graph templates, demo depth.

POST /v1/<contract>/<operation> runs the sequence of api/query-api.md, section 4, for a graph
template that is not an aggregate (the slice: risk/factor_exposure_changes). Platform
operations, aggregates, MCP, OpenAPI and the other paths of section 5 answer 501.
"""

from __future__ import annotations

import datetime
import json
import os
import time
import uuid
from decimal import Decimal

import psycopg
from fastapi import Depends, Request

from ifp_common.app import create_app
from ifp_common.assertion import Caller
from ifp_common.audit import AuditClient
from ifp_common.clock import now, ts
from ifp_common.deps import bearer_token, require_caller, require_session
from ifp_common.envelope import sign_envelope
from ifp_common.errors import IfpError
from ifp_common.http import ServiceClient, service_client
from ifp_common.ids import new_id
from ifp_common.keys import KeySet, own_private_key
from ifp_common.logging import log_event
from ifp_common.release import load_release
from ifp_common.session import SessionClaims
from ifp_common.stub import NOT_IMPLEMENTED_MESSAGE

from app import shaping

GENERATED = "/app/generated"
INSTANCE = "query-api"
BUILD_UNAVAILABLE = "The view for this session cannot be read now."


# ------------------------------------------------------------------ generated files


def _read(path: str) -> dict:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_generated(root: str = GENERATED) -> dict:
    """Contracts, compiled templates, the identity probe and the release fingerprint."""
    contracts, templates = {}, {}
    for name in sorted(os.listdir(os.path.join(root, "contracts"))):
        if name.endswith(".json"):
            contract = _read(os.path.join(root, "contracts", name))
            contracts[contract["contract"]] = contract
    for contract in contracts:
        folder = os.path.join(root, "templates", contract)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.endswith(".json"):
                template = _read(os.path.join(folder, name))
                if template.get("identity_check") is not True:
                    raise ValueError(f"template {contract}/{name} has no identity check")
                templates[(contract, template["operation"])] = template
    return {"contracts": contracts, "templates": templates,
            "probe": _read(os.path.join(root, "templates", "_platform", "identity_probe.json")),
            "release": load_release(os.path.join(root, "release.json"))}


# ------------------------------------------------------------------ the application


def create(settings):
    generated = load_generated()

    async def keys_ok() -> bool:
        try:
            KeySet.load()
            own_private_key("assertion")
            own_private_key("envelope")
            return True
        except Exception:
            return False

    async def generated_ok() -> bool:
        return bool(generated["templates"])

    app = create_app(settings, ready_checks={"keys": keys_ok, "generated": generated_ok})
    app.state.generated = generated
    app.state.session_client = service_client("session-service", settings.session_url)
    app.state.audit = AuditClient(settings.audit_url)
    registry = service_client("registry-api", settings.registry_url)
    opa = service_client("opa", settings.opa_url, timeout=2.0)
    slots: dict[str, ServiceClient] = {}

    def slot_client(slot_no: int, identity: str) -> ServiceClient:
        if identity not in slots:
            url = settings.slot_url_template.replace("{nn}", f"{slot_no:02d}")
            slots[identity] = service_client(identity, url, timeout=settings.query_timeout_seconds + 5)
        return slots[identity]

    # -------------------------------------------------------------- steps 9 to 13

    async def resolve(session: SessionClaims) -> dict:
        body = {"projection": session.projection, "wall_scope": session.wall_scope, "time_pair": session.tp}
        try:
            response = await registry.request("POST", "/v1/builds/resolve", json=body)
        except IfpError:
            raise IfpError(503, "registry_api_unavailable", "The registry cannot be reached.") from None
        if response.status_code == 404:
            if session.tp.get("mode") == "fixed":
                raise IfpError(409, "no_build_for_time_pair", "There is no view for this date; one can be requested.")
            raise IfpError(503, "build_unavailable", BUILD_UNAVAILABLE)
        if response.status_code != 200:
            raise IfpError(503, "registry_api_unavailable", "The registry cannot be reached.")
        answer = response.json()
        if not isinstance(answer.get("restricted_entities"), list):
            # Always a complete list for this caller (registry-api.md 5.2); null or missing
            # would let restricted facts through, so the request is not answered.
            raise IfpError(503, "registry_api_unavailable", "The registry cannot be reached.")
        if answer["build"].get("slot_no") is None:
            raise IfpError(503, "build_unavailable", BUILD_UNAVAILABLE)
        return answer

    def credentials(build_id: str) -> dict:
        try:
            creds = _read(os.path.join(settings.build_creds_dir, build_id + ".json"))
            if creds.get("build_id") != build_id:
                raise ValueError("credential file of another build")
            return creds
        except (OSError, ValueError, KeyError):
            log_event("build_creds_missing", "error", ids={"build_id": build_id})
            raise IfpError(503, "build_unavailable", BUILD_UNAVAILABLE) from None

    def check_age(build: dict, contract: dict, session: SessionClaims) -> None:
        if session.tp.get("mode") != "latest":
            return
        published = datetime.datetime.fromisoformat(build["published_at"].replace("Z", "+00:00"))
        if now() - published > datetime.timedelta(hours=contract["guarantees"]["max_build_age_hours"]):
            raise IfpError(409, "build_too_stale", "The view is older than this agent allows.")

    async def ask_policy(caller: Caller, session: SessionClaims, contract: str, operation: str, build: dict) -> str:
        names = ("sid", "kind", "sub_type", "roles", "agent", "projection", "contract", "holder", "wall_scope",
                 "walls", "all_walls", "region", "purpose", "tp", "flags")
        opa_input = {
            "cell": settings.ifp_cell, "region": settings.ifp_region, "instance": INSTANCE, "caller": caller.identity,
            "session": {name: session.raw.get(name) for name in names},
            "request": {"contract": contract, "operation": operation, "kind": "template", "surface": "rest",
                        "all_walls": False},
            "build": {name: build.get(name) for name in ("build_id", "projection", "wall_scope", "region", "status",
                                                         "time_mode", "as_of", "known_at")},
        }
        try:
            response = await opa.request("POST", "/v1/data/ifp/query", json={"input": opa_input})
        except IfpError:
            raise IfpError(503, "policy_unavailable", "The policy engine cannot be reached.") from None
        answer = response.json() if response.status_code == 200 else {}
        decision_id = answer.get("decision_id")
        if not decision_id:
            decision_id = str(uuid.uuid4())
            log_event("decision_id_made", ids={"decision_id": decision_id})
        result = answer.get("result") if isinstance(answer.get("result"), dict) else {}
        if result.get("allow") is not True:
            log_event("policy_denied", ids={"decision_id": decision_id}, reasons=result.get("deny"))
            raise IfpError(403, "policy_denied", "The policy does not allow this request.")
        return decision_id

    def alarm(build_id: str, session: SessionClaims) -> IfpError:
        log_event("build_identity_alarm", "error", ids={"build_id": build_id, "session_id": session.sid})
        return IfpError(409, "build_identity_mismatch", "The view does not match this session.")

    async def sql_probe(creds: dict, expected: tuple, session: SessionClaims) -> dict:
        """Identity probe in SQL, as the build's reader; then the build's source stamps."""
        db = creds["db"]
        try:
            async with await psycopg.AsyncConnection.connect(
                host=db["host"], port=db.get("port", 5432), dbname=db["name"], user=db["user"],
                password=db["password"], connect_timeout=5, autocommit=True,
                options=f"-c search_path={db['schema']}",
            ) as conn:
                cursor = await conn.execute(generated["probe"]["sql"])
                rows = await cursor.fetchall()
                cursor = await conn.execute(
                    "SELECT data_product, owner, quality_score, freshness_ok, synthetic FROM source_stamp")
                stamps = await cursor.fetchall()
        except psycopg.Error:
            raise IfpError(503, "build_unavailable", BUILD_UNAVAILABLE) from None
        if [tuple(row) for row in rows] != [expected]:
            raise alarm(expected[0], session)
        return {row[0]: {"owner": row[1], "quality_score": None if row[2] is None else shaping.fixed(row[2], 3),
                         "freshness_ok": bool(row[3]), "synthetic": bool(row[4])} for row in stamps}

    async def sparql(build: dict, token: str, query: str) -> dict:
        client = slot_client(build["slot_no"], build["slot_identity"])
        body = {"query": query, "build_id": build["build_id"], "timeout_seconds": settings.query_timeout_seconds}
        try:
            response = await client.request("POST", "/v1/sparql", json=body, bearer=token)
        except IfpError:
            raise IfpError(503, "build_unavailable", BUILD_UNAVAILABLE) from None
        if response.status_code == 200:
            return response.json()
        try:
            code = response.json()["error"]["code"]
        except Exception:
            code = None
        if code == "build_identity_mismatch":
            raise IfpError(409, "build_identity_mismatch", "The view does not match this session.")
        if response.status_code == 504:
            raise IfpError(504, "query_timeout", "The operation took too long.")
        raise IfpError(503, "build_unavailable", BUILD_UNAVAILABLE)

    # -------------------------------------------------------------- the route

    async def refuse_call(request: Request, caller: Caller, error: IfpError) -> IfpError:
        """Steps 3 and 5 refused: call.refused (write or refuse)."""
        error.audit_ref = await app.state.audit.event(
            "call.refused", outcome="refused", reason_code=error.code,
            fields={"caller": caller.identity, "path": request.url.path, "method": request.method})
        return error

    @app.post("/v1/{contract}/{operation}")
    async def run_operation(contract: str, operation: str, request: Request,
                            caller: Caller = Depends(require_caller("agent-*")),
                            session: SessionClaims = Depends(require_session(INSTANCE, check_open=True))):
        started = time.monotonic()
        # Step 3: the session kind fits the instance.
        if session.kind != "agent":
            raise await refuse_call(request, caller, IfpError(403, "session_kind_not_allowed",
                                                              "This kind of session is not served here."))
        # Step 5: the contract of the token, an operation of it, served here.
        found = generated["contracts"].get(contract)
        if contract != session.contract or found is None or (
                operation not in [o["name"] for o in found["operations"]]
                and operation not in found["platform_operations"]):
            raise await refuse_call(request, caller, IfpError(404, "not_found", "Nothing was found at this address."))
        template = generated["templates"].get((contract, operation))
        if template is None or template.get("aggregate") or template.get("kind") != "graph":
            raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)

        # Step 6: query.opened, with the parameters as an encrypted payload.
        token, _ = bearer_token(request)
        raw = await request.body()
        try:
            body = json.loads(raw, parse_float=Decimal) if raw else None
        except ValueError:
            body = None
        audit = app.state.audit
        opened = await audit.opened(
            "query.opened", session_token=token, ids={"operation": f"{contract}/{operation}"},
            fields={"surface": "rest", "caller": caller.identity, "instance": INSTANCE},
            payloads=[{"kind": "parameters", "json": _plain(body)}])
        build_id = decision_id = None
        try:
            encoded = shaping.encode_parameters(template, body)  # step 7
            resolved = await resolve(session)  # step 9
            build = resolved["build"]
            build_id = build["build_id"]
            creds = credentials(build_id)
            check_age(build, found, session)  # step 10
            decision_id = await ask_policy(caller, session, contract, operation, build)  # step 11
            # Step 12: the identity probe, SQL then SPARQL ASK. Expected values: the build id
            # from the registry, the rest from the token.
            expected = (build_id, session.projection, session.wall_scope, session.region)
            if (build["projection"], build["wall_scope"], build["region"]) != expected[1:]:
                raise alarm(build_id, session)
            stamps = await sql_probe(creds, expected, session)
            platform = shaping.platform_values(*expected)
            ask = await sparql(build, token, shaping.fill(generated["probe"], {}, platform))
            if ask.get("boolean") is not True:
                raise alarm(build_id, session)
            # Step 13: run the template on the build's slot.
            result = await sparql(build, token, shaping.fill(template, encoded, platform))
            envelope_id = new_id("env")
            facts, truncated = shaping.shape_facts(template, result.get("results", {}).get("bindings", []),
                                                   envelope_id, stamps, build["synthetic"])
            facts = shaping.without_restricted(template, facts, resolved.get("restricted_entities"))  # step 14
            # Step 15: the envelope.
            release = generated["release"]
            envelope = sign_envelope({
                "envelope_id": envelope_id, "kind": "graph", "cell": settings.ifp_cell,
                "region": settings.ifp_region, "signer": INSTANCE, "issued_at": ts(now()),
                "session_id": session.sid, "run_id": session.run, "audit_ref": opened,
                "operation": {"contract": contract, "name": operation, "template_version": template["version"],
                              "surface": "rest"},
                "build": {"build_id": build_id, "manifest_ref": "sha256:" + build["manifest_sha256"],
                          "projection": session.projection, "wall_scope": session.wall_scope,
                          "synthetic": bool(build["synthetic"]), "resident": bool(build["resident"]),
                          "built_at": build["published_at"]},
                "time_pair": {"mode": build["time_mode"], "as_of": build["as_of"], "known_at": build["known_at"]},
                "versions": {"contract": found["version"], "ontology": release["ontology_version"],
                             "mapping": release["parts"]["mappings"], "policy": release["parts"]["policy"],
                             "release": release["release"]},
                "facts": facts,
                "withheld": {"items_outside_view": int(build.get("items_outside_view") or 0),
                             "standing_restriction_notice": bool(resolved.get("standing_restriction_notice"))},
                "truncated": truncated, "origin": None,
            })
        except Exception as exc:
            # Every failure after query.opened gets its query.closed, also a defect (500).
            error = exc if isinstance(exc, IfpError) else IfpError(
                500, "internal_error", "Something went wrong; the request was not answered.")
            if error is not exc:
                log_event("internal_error", "error", ids={"build_id": build_id}, error=type(exc).__name__)
            outcome = "error" if error.status >= 500 or error.code == "build_identity_mismatch" else "refused"
            await audit.closed(opened, "query.closed", outcome=outcome, reason_code=error.code, session=session,
                               ids={"build_id": build_id, "decision_id": decision_id},
                               fields={"envelope_id": None, "kind": "graph", "fact_count": 0, "truncated": False,
                                       "template_version": template["version"],
                                       "duration_ms": int((time.monotonic() - started) * 1000),
                                       "standing_restriction_notice": False})
            error.audit_ref = opened
            if error is exc:
                raise
            raise error from exc
        # Step 16: query.closed; only then is the envelope returned.
        await audit.closed(opened, "query.closed", session=session,
                           ids={"build_id": build_id, "decision_id": decision_id},
                           fields={"envelope_id": envelope["body"]["envelope_id"], "kind": "graph",
                                   "fact_count": len(facts), "truncated": truncated,
                                   "template_version": template["version"],
                                   "duration_ms": int((time.monotonic() - started) * 1000),
                                   "standing_restriction_notice": envelope["body"]["withheld"][
                                       "standing_restriction_notice"]},
                           payloads=[{"kind": "envelope", "json": envelope, "subjects": []}])
        return envelope

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   include_in_schema=False)
    async def not_built(path: str) -> None:
        raise IfpError(501, "not_implemented", NOT_IMPLEMENTED_MESSAGE)

    return app


def _plain(value):
    """The request body as the audit payload: decimals as text (no float may be signed)."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value
