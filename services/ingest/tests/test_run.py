"""The run around the pipeline (api/ingest.md A5, A8, A12, A13), with the database, audit-service
and catalog-api replaced by recorders. ING-15 is here: the audit client fails, no row is written."""

import asyncio
import hashlib
import json
import shutil

import pytest

from app import run as run_module
from app.run import Options, Run, score_text
from app.store import FileResult
from conftest import GENERATED
from ifp_common.errors import IfpError

HOLDINGS = (b'{"holding_id":"HLD-PRT-EU-M001-INS-GL-0001","mandate_id":"M-EU-001","portfolio_id":"PRT-EU-M001",'
            b'"instrument_id":"INS-GL-0001","quantity":457,"weight_pct":"3.1","valid_from":"2026-09-30",'
            b'"reported_at":"2026-09-30T18:00:00Z"}\n')


class Answer:
    def __init__(self, status, code=None):
        self.status_code = status
        self._code = code

    def json(self):
        return {"error": {"code": self._code, "message": "x", "audit_ref": None}} if self._code else {}


class FakeAudit:
    def __init__(self, fail_on=()):
        self.fail_on = set(fail_on)
        self.events = []

    async def _write(self, event_type, **kw):
        if event_type in self.fail_on:
            raise IfpError(503, "audit_unavailable", "down")
        self.events.append((event_type, kw))
        return "evt_" + format(len(self.events), "032x")

    async def release_loaded(self, release):
        return await self._write("release.loaded")

    async def opened(self, event_type, **kw):
        return await self._write(event_type, **kw)

    async def closed(self, opened, event_type, **kw):
        return await self._write(event_type, pair_of=opened, **kw)

    async def aclose(self):
        pass


class FakeCatalog:
    def __init__(self, down=False):
        self.down = down
        self.calls = []

    async def _call(self, what, *args):
        if self.down:
            from app.catalog import CatalogDown
            raise CatalogDown(what)
        self.calls.append((what, args))
        return Answer(201 if what in ("register", "lineage", "quality") else 200)

    async def put_owners(self, generated):
        return await self._call("owners")

    async def put_glossary(self, generated):
        return await self._call("glossary")

    async def register(self, pid, body):
        return await self._call("register", pid, body)

    async def lineage(self, event):
        return await self._call("lineage", event)

    async def quality(self, pid, body):
        return await self._call("quality", pid, body)

    async def freshness(self, pid, body):
        return await self._call("freshness", pid, body)

    async def aclose(self):
        pass


class FakeWriter:
    def __init__(self):
        self.calls = []
        self.batches = {}

    def __getattr__(self, name):
        raise AttributeError(name)

    def take_run_lock(self, wait):
        self.calls.append("lock")
        return True

    def upsert_products(self, plans):
        self.calls.append("products")

    def registered_walls(self):
        return {"M-EU-001": "mandate", "M-EU-002": "mandate", "RL-EU-01": "restricted_list"}

    def columns(self):
        from conftest import columns_of_migrations
        return columns_of_migrations()

    def already_loaded(self, pid, name, sha):
        return any(b == (pid, name, sha, "done") for b in self.batches.values())

    def open_batch(self, batch_id, pid, name, sha, started):
        self.calls.append("open_batch")
        self.batches[batch_id] = (pid, name, sha, "running")

    def fail_batch(self, batch_id, when):
        pid, name, sha, _ = self.batches[batch_id]
        self.batches[batch_id] = (pid, name, sha, "failed")

    def load_file(self, pipeline, lines, *, batch_id, product, chunk_rows, on_line=None):
        self.calls.append("load_file")
        pid, name, sha, _ = self.batches[batch_id]
        self.batches[batch_id] = (pid, name, sha, "done")
        return FileResult(rows_read=len(lines), rows_accepted=len(lines), score_passed=len(lines))

    def refuse_file(self, lines, **kw):
        self.calls.append("refuse_file")
        return FileResult(rows_read=len(lines), rows_rejected=len(lines))

    def close(self):
        pass


@pytest.fixture
def landing(tmp_path):
    root = tmp_path / "cell"
    folder = root / "internal.holdings"
    folder.mkdir(parents=True)
    (folder / "holdings.jsonl").write_bytes(HOLDINGS)
    manifest = {"product": "internal.holdings", "contract_version": "1.0.0", "cell": "eu", "seed": 1,
                "files": [{"name": "holdings.jsonl", "rows": 1, "sha256": hashlib.sha256(HOLDINGS).hexdigest()}],
                "complete": True}
    (folder / "_manifest.json").write_text(json.dumps(manifest))
    return root


def make(landing, *, audit=None, catalog=None, writer=None, generated_dir=GENERATED, product="internal.holdings",
         monkeypatch=None):
    options = Options(cell="eu", region="EU", db_host="x", db_port=5432, db_name="record", owner_password="o",
                      writer_password="w", catalog_url="http://c", audit_url="http://a",
                      landing_dirs=[str(landing)], wait_seconds=1, generated_dir=generated_dir, product=product)
    writer = writer or FakeWriter()
    owner_calls = []

    def owner_step():
        owner_calls.append(True)
        return []

    run = Run(options, audit=audit or FakeAudit(), catalog=catalog or FakeCatalog(), writer_factory=lambda: writer,
              owner_step=owner_step)
    run.owner_calls = owner_calls
    run.fake_writer = writer
    return run


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    async def nothing(self):
        return None
    monkeypatch.setattr(run_module.Run, "_wait_for_services", nothing)


def test_a_run_loads_a_file_and_writes_its_events(landing):
    run = make(landing)
    assert asyncio.run(run.main()) == 0
    types = [event for event, _ in run.audit.events]
    assert types == ["release.loaded", "ingest.batch.opened", "ingest.batch.closed"]
    closed = run.audit.events[2][1]
    assert closed["pair_of"] == "evt_" + format(2, "032x")
    assert closed["fields"]["status"] == "done" and closed["fields"]["rows_read"] == 1
    whats = [what for what, _ in run.catalog.calls]
    assert whats[:2] == ["owners", "glossary"] and whats.count("register") == 21
    assert whats[-4:] == ["lineage", "lineage", "quality", "freshness"] or whats[-3:] == ["lineage", "lineage", "quality"]
    events = [args[0]["eventType"] for what, args in run.catalog.calls if what == "lineage"]
    assert events == ["START", "COMPLETE"]


def test_a_second_run_loads_nothing(landing):
    writer = FakeWriter()
    assert asyncio.run(make(landing, writer=writer).main()) == 0
    again = make(landing, writer=writer)
    assert asyncio.run(again.main()) == 0
    assert writer.calls.count("load_file") == 1
    assert [e for e, _ in again.audit.events] == ["release.loaded"]


def test_ing15_the_audit_client_fails_no_row_is_written(landing):
    """ING-15: ingest.batch.opened is refused: the file is not read, exit 3."""
    run = make(landing, audit=FakeAudit(fail_on={"ingest.batch.opened"}))
    assert asyncio.run(run.main()) == 3
    assert "load_file" not in run.fake_writer.calls and "refuse_file" not in run.fake_writer.calls
    assert [status for *_, status in run.fake_writer.batches.values()] == ["failed"]


def test_ing15_release_loaded_refused_nothing_happens(landing):
    """Contract case 19: audit-service down: no migration, no file read, exit 3."""
    run = make(landing, audit=FakeAudit(fail_on={"release.loaded"}))
    assert asyncio.run(run.main()) == 3
    assert run.owner_calls == [] and run.fake_writer.calls == []


def test_the_closed_event_refused_stops_the_run(landing):
    run = make(landing, audit=FakeAudit(fail_on={"ingest.batch.closed"}))
    assert asyncio.run(run.main()) == 3


def test_catalog_down_nothing_is_loaded(landing):
    """Contract case 20: catalog-api down: nothing loaded, exit 3."""
    run = make(landing, catalog=FakeCatalog(down=True))
    assert asyncio.run(run.main()) == 3
    assert "open_batch" not in run.fake_writer.calls


def test_faulty_generated_files_exit_2(landing, tmp_path):
    broken = tmp_path / "generated"
    shutil.copytree(GENERATED, broken)
    (broken / "ingest" / "internal.holdings.plan.json").write_text("{")
    run = make(landing, generated_dir=str(broken))
    assert asyncio.run(run.main()) == 2
    assert run.owner_calls == [] and run.audit.events == []


def test_a_file_whose_hash_differs_is_a_failed_batch(landing):
    """Contract case 18: exit 1."""
    (landing / "internal.holdings" / "holdings.jsonl").write_bytes(HOLDINGS + HOLDINGS)
    run = make(landing)
    assert asyncio.run(run.main()) == 1
    assert "load_file" not in run.fake_writer.calls
    closed = [kw for event, kw in run.audit.events if event == "ingest.batch.closed"][0]
    assert closed["outcome"] == "error" and closed["reason_code"] == "file_hash_mismatch"


@pytest.mark.parametrize("manifest", [None, {"complete": False}])
def test_a_folder_without_a_complete_manifest_is_ignored(landing, manifest):
    """Contract case 17: ignored, exit 0."""
    path = landing / "internal.holdings" / "_manifest.json"
    if manifest is None:
        path.unlink()
    else:
        path.write_text(json.dumps(manifest))
    run = make(landing)
    assert asyncio.run(run.main()) == 0
    assert "open_batch" not in run.fake_writer.calls


def test_a_manifest_of_another_cell_is_a_mismatch(landing):
    path = landing / "internal.holdings" / "_manifest.json"
    data = json.loads(path.read_text())
    data["cell"] = "us"
    path.write_text(json.dumps(data))
    run = make(landing)
    assert asyncio.run(run.main()) == 1
    assert [kw["reason_code"] for e, kw in run.audit.events if e == "ingest.batch.closed"] == ["manifest_mismatch"]


def test_the_audit_fields_hold_no_row_content(landing):
    """Contract case 25 (unit part): ids and counts only."""
    run = make(landing)
    asyncio.run(run.main())
    text = json.dumps([kw for _, kw in run.audit.events])
    assert "HLD-PRT-EU-M001-INS-GL-0001" not in text and "457" not in text and "3.1" not in text


@pytest.mark.parametrize("passed, accepted, text", [(57, 60, "0.950"), (40, 40, "1.000"), (0, 0, "0.000"),
                                                    (2, 3, "0.667")])
def test_the_quality_score(passed, accepted, text):
    assert score_text(passed, accepted) == text
