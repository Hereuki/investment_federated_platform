"""Stand-ins for the callees and the databases of the builder (test plan, "Test data").

Each records what it was asked, in order, into one shared journal, so a test can say "audit
build.started came before any row was read" or "the schema was dropped before the build was
retired".
"""

from __future__ import annotations

import csv
import datetime
import decimal
import hashlib
import io
import json
import types

import httpx

from ifp_common import clock
from ifp_common.errors import IfpError

from app import analysis, graph, store
from app.clients import EmbeddingCallerError, Refused, Unavailable

NOW = datetime.datetime(2026, 12, 21, 8, 40, 11, tzinfo=datetime.timezone.utc)
BUILD_ID = "b_" + "ab" * 16
REQUEST_ID = "req_" + "cd" * 16


class Journal(list):
    def names(self):
        return [entry[0] for entry in self]

    def index_of(self, name):
        return self.names().index(name)


def claim(projection="risk", wall_scope="eu-m001", walls=("M-EU-001",), kind="standing", time_mode="latest",
          as_of=None, known_at=None, resumed=False, free_slots=10, build_id=BUILD_ID):
    return {
        "request": {"request_id": REQUEST_ID, "projection": projection, "wall_scope": wall_scope, "kind": kind,
                    "time_mode": time_mode, "as_of": as_of, "known_at": known_at,
                    "requested_by": "service:first-builds" if kind == "standing" else "person:abc",
                    "reason": "first_start" if kind == "standing" else "question",
                    "requested_at": "2026-12-21T08:40:00Z"},
        "build_id": build_id, "walls": list(walls), "region": "EU",
        "state": {"free_slots": free_slots, "requested_today": 0}, "resumed": resumed,
    }


class FakeRegistry:
    def __init__(self, journal, *, claims=None, reserve=None, builds=None, slots=None, due=None, publish_error=None):
        self.j = journal
        self.claims = list(claims or [])
        self.reserve = reserve or {"slot_no": 1, "slot_identity": "neo4j-slot-01", "generation": 5}
        self.build_rows = builds or {}
        self.slot_rows = slots if slots is not None else [{"slot_no": 1, "state": "assigned"},
                                                           {"slot_no": 2, "state": "idle"}]
        self.records = []
        self.due = list(due or [])
        self.publish_error = publish_error
        self.requests = []
        self.replaced = None

    async def claim(self):
        self.j.append(("registry.claim",))
        return self.claims.pop(0) if self.claims else None

    async def refuse(self, request_id, code, decision_id):
        self.j.append(("registry.refuse", code))
        return {}

    async def build(self, build_id):
        self.j.append(("registry.build", build_id))
        return self.build_rows.get(build_id, {"build_id": build_id, "status": "building", "slot_no": None})

    async def builds(self, *, all_pages=True, **params):
        self.j.append(("registry.builds", tuple(sorted(params.items()))))
        out = []
        for b in self.build_rows.values():
            if all(b.get(k) == v for k, v in params.items() if k not in ("limit",)):
                out.append(b)
        return out

    async def slots(self):
        return list(self.slot_rows)

    async def reserve_slot(self, build_id):
        self.j.append(("registry.reserve_slot", build_id))
        if isinstance(self.reserve, Exception):
            raise self.reserve
        return dict(self.reserve)

    async def membership(self, build_id, entity_ids, sha256):
        self.j.append(("registry.membership", len(entity_ids)))
        self.records.append((list(entity_ids), sha256))
        return {"build_id": build_id, "count": len(entity_ids), "sha256": sha256}

    async def publish(self, build_id, manifest, sha256, rollback=False):
        self.j.append(("registry.publish", build_id, sha256))
        self.published = manifest
        if self.publish_error:
            raise self.publish_error
        return {"build": {"build_id": build_id, "status": "live"}, "replaced": self.replaced, "audit_ref": None}

    async def fail(self, build_id, code, step):
        self.j.append(("registry.fail", code, step))
        return {"build": {}, "slot_no": None}

    async def release(self, slot_no):
        self.j.append(("registry.release", slot_no))
        return {"slot_no": slot_no, "generation": 99}

    async def retire(self, build_id):
        self.j.append(("registry.retire", build_id))
        return {}

    async def expire(self, build_id):
        self.j.append(("registry.expire", build_id))
        return {}

    async def due_for_retire(self):
        items, self.due = self.due, []
        return items

    async def request_build(self, body):
        self.j.append(("registry.request_build", body["reason"], body["projection"], body["wall_scope"]))
        self.requests.append(body)
        return {"request_id": REQUEST_ID, "existing": False}

    async def aclose(self):
        pass


def stamp(product, synthetic=True, availability=True, loaded="2026-12-21T08:13:02Z"):
    return {"data_product": product, "owner": "owner-team", "quality_score": "1.000", "quality_target": "0.980",
            "freshness_target_seconds": 86400, "last_loaded_at": loaded, "freshness_ok": loaded is not None,
            "synthetic": synthetic, "records_availability": availability,
            "last_batch_id": "bat_" + "0" * 32, "walls": []}


class FakeCatalog:
    def __init__(self, journal, *, synthetic=None, missing=(), down=0, availability=None, loaded=None):
        self.j = journal
        self.synthetic = synthetic or {}
        self.availability = availability or {}
        self.missing = set(missing)
        self.down = down
        self.loaded = loaded

    async def source_stamps(self, products):
        self.j.append(("catalog.source_stamps",))
        if self.down:
            self.down -= 1
            raise Unavailable("catalog-api", 503)
        if self.missing & set(products):
            raise Refused("catalog-api", 422, "source_not_registered")
        return [stamp(p, self.synthetic.get(p, True), self.availability.get(p, True),
                      self.loaded or "2026-12-21T08:13:02Z") for p in products]

    async def lineage(self, cell, event_type, *args):
        self.j.append(("catalog.lineage", event_type))

    async def aclose(self):
        pass


class FakeOpa:
    def __init__(self, journal, *, allow=True, deny=(), down=0):
        self.j = journal
        self.allow, self.deny, self.down = allow, list(deny), down
        self.inputs = []

    async def build_decision(self, policy_input):
        self.j.append(("opa.build",))
        self.inputs.append(policy_input)
        if self.down:
            self.down -= 1
            raise Unavailable("opa")
        return self.allow, self.deny, "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d"

    async def aclose(self):
        pass


class FakeSessions:
    def __init__(self, journal, *, down=0):
        self.j = journal
        self.down = down

    async def build_test(self, projection, wall_scope, time_pair):
        self.j.append(("session.open", projection, wall_scope, json.dumps(time_pair, sort_keys=True)))
        if self.down:
            self.down -= 1
            raise Unavailable("session-service")
        return "token", "ses_" + "1" * 32

    async def close(self, sid):
        self.j.append(("session.close", sid))

    async def aclose(self):
        pass


def error(status, code):
    return status, {"error": {"code": code, "message": "x", "audit_ref": None}}


class FakeGraphSlots:
    """A Neo4j slot supervisor in slot mode that loads what the builder wrote (checking the
    export manifest's SHA-256) and answers the platform templates honestly; `answers` replaces
    single answers."""

    def __init__(self, journal, settings, *, state="ready", answers=None, others=error(403, "slot_assignment_mismatch")):
        self.j = journal
        self.settings = settings
        self.state = state
        self.answers = dict(answers or {})
        self.others = others
        self.loaded = None
        # question tests: (template id, bound parameters as canonical JSON) -> (status, body)
        self.questions: dict = {}
        self.denies: list = []          # (template id, the deny field or None) of every call

    def _load(self, slot_no, doc):
        """The supervisor's export check (neo4j-supervisor's assignment.check_export): the
        manifest `_manifest.json` hashes to `export.manifest_sha256`, its entries' `name` are
        exactly the other files of export/, and each file hashes to its entry's `sha256`."""
        folder = graph.export_folder(self.settings, slot_no)
        raw = (folder / "_manifest.json").read_bytes()
        assert hashlib.sha256(raw).hexdigest() == doc["export"]["manifest_sha256"]
        manifest = json.loads(raw)
        listed = {f["name"]: f["sha256"] for f in manifest["files"]}
        assert set(listed) == {p.name for p in folder.iterdir() if p.name != "_manifest.json"}
        for name, digest in listed.items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
        self.loaded = {"manifest": manifest,
                       "files": {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()}}

    async def status(self, slot_no):
        doc = graph.read_assignment(self.settings, slot_no) or {}
        self.j.append(("graph.status", slot_no))
        if doc.get("state") == "assigned" and self.loaded is None:
            self._load(slot_no, doc)
        return {"mode": "slot", "state": self.state, "load_step": 7 if self.state == "ready" else 1,
                "reason": None if self.state == "ready" else "load_failed",
                "generation": doc.get("generation"), "build_id": doc.get("build_id")}

    def _honest(self, template_id, doc):
        if template_id == graph.T_COUNTS:
            rows = [[("label" if e["kind"] == "nodes" else "type"), e.get("label") or e.get("type"), e["rows"]]
                    for e in self.loaded["manifest"]["files"]]
            return 200, {"columns": ["kind", "name", "n"], "rows": rows}
        if template_id in (graph.T_WALLS, graph.T_RESIDENCY):
            return 200, {"columns": ["n"], "rows": [[0]]}
        if template_id == graph.T_BUILD_NODE:
            build = list(csv.reader(io.StringIO(self.loaded["files"]["nodes_Build.csv"])))
            return 200, {"columns": build[0][:4] + ["asOf", "knownAt"], "rows": [build[1]]}
        if template_id == graph.T_WRITE:
            return 200, {"write_refused": True}
        return error(404, "template_not_found")

    async def run(self, slot_no, token, template_id, parameters, build_id, timeout, deny=None):
        self.j.append(("graph.run", slot_no, template_id))
        self.denies.append((template_id, deny, timeout))
        doc = graph.read_assignment(self.settings, slot_no) or {}
        key = (template_id, json.dumps(parameters, sort_keys=True))
        if doc.get("state") != "assigned":
            status, body = self.others
        elif build_id != doc.get("build_id"):
            status, body = error(409, "build_identity_mismatch")
        elif template_id in self.answers:
            status, body = self.answers[template_id]
        elif key in self.questions:
            status, body = self.questions[key]
        else:
            status, body = self._honest(template_id, doc)
        return httpx.Response(status, json=body)

    async def send_text(self, slot_no, token, build_id, text):
        self.j.append(("graph.send_text", slot_no))
        status, body = self.answers.get("_text", error(422, "cypher_not_accepted"))
        return httpx.Response(status, json=body)

    async def aclose(self):
        pass


class FakeEmbedding:
    def __init__(self, journal, *, dimensions=384, down=0, caller_error=False):
        self.j = journal
        self.dimensions = dimensions
        self.down = down
        self.caller_error = caller_error
        self.calls = 0

    async def embed(self, texts):
        self.calls += 1
        self.j.append(("embedding.embed", len(texts)))
        if self.caller_error:
            raise EmbeddingCallerError(422)
        if self.down:
            self.down -= 1
            raise Unavailable("embedding")
        return [[0.01] * self.dimensions for _ in texts]

    async def aclose(self):
        pass


class FakeAudit:
    def __init__(self, journal, *, down=0):
        self.j = journal
        self.down = down
        self.events = []

    async def event(self, event_type, **kw):
        if self.down:
            self.down -= 1
            raise IfpError(503, "audit_unavailable", "down")
        self.j.append(("audit", event_type, kw.get("outcome", "ok"), kw.get("reason_code")))
        self.events.append((event_type, kw))
        return "evt_" + "0" * 32

    async def release_loaded(self, release):
        return await self.event("release.loaded", fields={"release": release["release"]})

    async def aclose(self):
        pass


def small_selection(walls=("M-EU-001",)):
    """A tiny Risk build: one portfolio of the mandate, one holding, one instrument, one issuer."""
    tags = {"residency": "EU", "valid_from": datetime.date(2026, 12, 1), "valid_to": None,
            "known_at": NOW, "source": "internal.holdings"}
    g = dict(tags, residency="GLOBAL", walls=[], source="reference.security_master")
    w = dict(tags, walls=list(walls))
    data = analysis.Data()
    data.nodes = {
        "n_portfolio": {"PRT-EU-M001": dict(w, id="PRT-EU-M001", name="Portfolio M-EU-001", currency="EUR",
                                            nav_amount=decimal.Decimal("710001.11"))},
        "n_holding": {"HLD-1": dict(w, id="HLD-1", quantity=decimal.Decimal("100"),
                                    weight_pct=decimal.Decimal("4.50"))},
        "n_instrument": {"INS-GL-0001": dict(g, id="INS-GL-0001", name="Cobalt Semiconductors Inc ordinary shares",
                                             currency="USD", instrument_type="equity", isin=None)},
        "n_issuer": {"ISS-GL-0001": dict(g, id="ISS-GL-0001", name="Cobalt Semiconductors Inc", country_code="US",
                                         lei=None)},
        "n_fund": {}, "n_mandate": {}, "n_risk_factor": {}, "n_factor_exposure": {}, "n_benchmark": {},
        "n_macro_indicator": {},
    }
    data.edges = {
        "e_held_in": {("HLD-1", "PRT-EU-M001"): dict(w, src_id="HLD-1", dst_id="PRT-EU-M001")},
        "e_holds_instrument": {("HLD-1", "INS-GL-0001"): dict(w, src_id="HLD-1", dst_id="INS-GL-0001")},
        "e_issued_by": {("INS-GL-0001", "ISS-GL-0001"): dict(g, src_id="INS-GL-0001", dst_id="ISS-GL-0001")},
        "e_has_portfolio": {}, "e_has_mandate_portfolio": {}, "e_exposure_of": {}, "e_to_factor": {},
        "e_benchmarked_against": {}, "e_sensitive_to": {},
    }
    return store.Selection(data=data, items_outside_view=117, overlapping_versions=0)


class FakeDb:
    """The functions of app.store the worker calls, recorded."""

    DatabaseDown = store.DatabaseDown

    def __init__(self, journal, *, selection=None, select_down=0, structural=(), export_down=False, change=None):
        self.j = journal
        self.selection = selection or small_selection()
        self.select_down = select_down
        self.structural = list(structural)
        self.schemas = set()
        self.written = None
        self.export_down = export_down
        self.change = change  # a test hook: changes the exported rows after the staging checks

    def drop(self, settings, build_id):
        self.j.append(("db.drop", build_id))
        existed = build_id in self.schemas
        self.schemas.discard(build_id)
        return existed

    def create_schema(self, settings, plan, build_id, walls):
        self.j.append(("db.create_schema", build_id, tuple(walls)))
        self.schemas.add(build_id)

    def select(self, settings, plan, ctx, **kw):
        self.j.append(("db.select", ctx.build_id))
        if self.select_down:
            self.select_down -= 1
            raise store.DatabaseDown("record_db")
        import copy

        return copy.deepcopy(self.selection)

    def write(self, settings, plan, ctx, contents):
        self.j.append(("db.write", ctx.build_id))
        self.written = contents

    def lock(self, settings, build_id, password):
        self.j.append(("db.lock", build_id))
        self.password = password

    def list_builds(self, settings):
        return [{"build_id": b, "locked": True, "reader_exists": True} for b in sorted(self.schemas)]

    def structural_db(self, settings, ctx, walls, counts, password):
        self.j.append(("db.structural", ctx.build_id))
        return list(self.structural)

    def export_rows(self, settings, tables, ctx, password):
        """5n: the staging tables read as the build's reader."""
        self.j.append(("db.export_rows", ctx.build_id, password == self.password, tuple(sorted(tables))))
        if self.export_down:
            raise store.DatabaseDown("serving_db")
        data = self.written.data
        out = {}
        for table, columns in tables.items():
            source = data.nodes.get(table) if table.startswith("n_") else data.edges.get(table)
            out[table] = [{c: dict(r, weight=r.get("weight", 1.0)).get(c) for c in columns}
                          for _, r in sorted((source or {}).items())]
        if self.change:
            self.change(out)
        identity = {"build_id": ctx.build_id, "projection": ctx.projection, "wall_scope": ctx.wall_scope,
                    "region": ctx.region, "as_of": ctx.as_of, "known_at": ctx.known_at, "cutoff": ctx.cutoff,
                    "manifest_sha256": "f" * 64}
        return out, identity


class FakeLockDb:
    """The serving database as the builder's algorithm lock sees it (app/algolock.py): the real
    AlgorithmLock with this connection, this pg_try_advisory_xact_lock and a clock that its sleeps
    move. `busy_polls`: how many tries find the lock held by another; None: always held."""

    def __init__(self, journal, busy_polls=0):
        self.journal = journal
        self.busy_polls = busy_polls
        self.now = 0.0
        self.held = False

    def connect(self, settings, reader, password):
        self.journal.append(("lock.connect", reader))
        return object()

    def try_lock(self, connection, key):
        self.journal.append(("lock.try", key))
        if self.busy_polls is None:
            return False
        if self.busy_polls > 0:
            self.busy_polls -= 1
            return False
        self.held = True
        return True

    def end(self, connection):
        self.journal.append(("lock.end", self.held))
        self.held = False

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds
        self.journal.append(("lock.sleep", seconds))

    def lock(self, settings, wait_seconds=40):
        from app.algolock import AlgorithmLock

        return AlgorithmLock(settings, wait_seconds=wait_seconds, connect=self.connect, try_lock=self.try_lock,
                             end=self.end, sleep=self.sleep, clock=self.clock)


def worker(settings, gen, journal=None, **parts):
    from app.worker import Worker

    journal = journal if journal is not None else Journal()

    async def no_sleep(seconds):
        journal.append(("sleep", seconds))

    lockdb = parts.pop("lockdb", None) or FakeLockDb(journal)
    w = Worker(
        settings, gen,
        registry=parts.pop("registry", None) or FakeRegistry(journal),
        catalog=parts.pop("catalog", None) or FakeCatalog(journal),
        opa=parts.pop("opa", None) or FakeOpa(journal),
        sessions=parts.pop("sessions", None) or FakeSessions(journal),
        graph_slots=parts.pop("graph_slots", None) or FakeGraphSlots(journal, settings),
        embedding=parts.pop("embedding", None) or FakeEmbedding(journal),
        audit=parts.pop("audit", None) or FakeAudit(journal),
        db=parts.pop("db", None) or FakeDb(journal),
        algorithm_lock=parts.pop("algorithm_lock", None) or lockdb.lock(settings),
        sleep=no_sleep, **parts)
    w.journal = journal
    w.lockdb = lockdb
    clock.freeze(NOW)
    return w


def ns(**kw):
    return types.SimpleNamespace(**kw)


def honest_answers(w, c) -> dict:
    """What a slot serving a correct build answers to each question test of the claim, in the
    /v1/run form: the result columns (and the provenance columns) and one row per expected
    fact, padded to fact_count; decimals as scaled integers, entities as ids."""
    from ifp_common.decimals import to_scaled
    from ifp_common.questions import PROVENANCE_VARS
    from ifp_common.templates import bind

    ctx = w.context(c)
    contract = w.gen.contract_of(ctx.projection)
    out = {}
    for entry in w.question_tests(ctx):
        expect = entry["expect"]
        template = w.gen.templates[(contract, expect["operation"])]
        by_name = {col["name"]: col for col in template["result"]["columns"]}
        names = [col["var"] for col in template["result"]["columns"]] + list(PROVENANCE_VARS.values())
        rows = []
        for fact in expect.get("facts", []):
            row = dict.fromkeys(names)
            for name, value in fact.get("values", {}).items():
                col = by_name[name]
                row[col["var"]] = to_scaled(value, int(col.get("scale", 2))) if col["type"] == "decimal" \
                    else value if col["type"] in ("integer", "boolean") else str(value)
            for name, text in fact.get("contains", {}).items():
                row[by_name[name]["var"]] = "about " + text
            for key, value in fact.get("provenance", {}).items():
                row[PROVENANCE_VARS[key]] = value
            rows.append([row[n] for n in names])
        count = expect.get("fact_count", len(rows))
        while len(rows) < count:
            rows.append([None] * len(names))
        key = (f"{contract}/{expect['operation']}", json.dumps(bind(template, expect.get("parameters", {})),
                                                               sort_keys=True))
        out[key] = (200, {"columns": names, "rows": rows, "completion": None, "ended_confirmed": True})
    return out


def ready(settings, gen, c=None, journal=None, **parts):
    """A worker whose slot loads and answers every publish test, the question tests included,
    honestly."""
    w = worker(settings, gen, journal, **parts)
    if isinstance(w.graph, FakeGraphSlots):
        w.graph.questions = honest_answers(w, c or claim())
    return w
