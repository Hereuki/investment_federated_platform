"""The parts of tick-ingest that talk to others, without the others: the consumer (stream.md 3),
the audit and catalog calls (6.2, 6.5), the database statements and the migration (6.2, 6.4;
data-model.md 4)."""

from __future__ import annotations

import asyncio
import json
import pathlib

import httpx
import pytest

# ------------------------------------------------------------------ the consumer


class FakeRecord:
    def __init__(self, offset, value=b"{}", error=None):
        self._offset, self._value, self._error = offset, value, error

    def error(self):
        return self._error

    def partition(self):
        return 0

    def offset(self):
        return self._offset

    def key(self):
        return b"TICK-INS-GL-0001"

    def value(self):
        return self._value


class FakeConsumer:
    def __init__(self, batches):
        self.batches = list(batches)
        self.subscribed = None
        self.commits = []

    def subscribe(self, topics, on_assign=None):
        self.subscribed = topics

    def consume(self, num_messages, timeout):
        return self.batches.pop(0)[:num_messages] if self.batches else []

    def commit(self, offsets, asynchronous):
        assert asynchronous is False
        self.commits.append([(tp.topic, tp.partition, tp.offset) for tp in offsets])

    def list_topics(self, topic, timeout):
        return {}

    def close(self):
        pass


def test_the_consumer_settings_are_those_of_the_contract():
    from app.kafka_io import consumer_config

    config = consumer_config("kafka-eu:9092", "tick-ingest-eu")
    assert config["group.id"] == "tick-ingest-eu" and config["enable.auto.commit"] is False
    assert config["auto.offset.reset"] == "earliest" and config["bootstrap.servers"] == "kafka-eu:9092"


def test_a_window_ends_at_its_size():
    from app.kafka_io import KafkaSource

    source = KafkaSource(FakeConsumer([[FakeRecord(n) for n in range(10)]] * 3), "ifp.eu.ticks.v1")
    window = source.read_window(5, 4)
    assert [m.offset for m in window] == [0, 1, 2, 3] and source.healthy


def test_a_window_ends_after_its_time():
    from app.kafka_io import KafkaSource

    ticks = iter([0.0, 0.0, 2.0, 6.0, 6.0])
    source = KafkaSource(FakeConsumer([[FakeRecord(1)], [FakeRecord(2)], [FakeRecord(3)]]), "ifp.eu.ticks.v1")
    window = source.read_window(5, 500, monotonic=lambda: next(ticks))
    assert [m.offset for m in window] == [1, 2]


def test_every_message_gets_its_receipt_time():
    import datetime

    from app.kafka_io import KafkaSource

    moment = datetime.datetime(2026, 12, 21, 9, 0, tzinfo=datetime.timezone.utc)
    source = KafkaSource(FakeConsumer([[FakeRecord(1), FakeRecord(2)]]), "ifp.eu.ticks.v1")
    assert {m.received_at for m in source.read_window(5, 2, now=lambda: moment)} == {moment}


def test_the_committed_offset_is_the_next_one_to_read():
    from app.kafka_io import KafkaSource
    from app.messages import Message

    consumer = FakeConsumer([])
    source = KafkaSource(consumer, "ifp.eu.ticks.v1")
    batch = [Message(0, n, None, b"", None) for n in (1200, 1201, 1224)]
    source.commit(batch)
    assert consumer.commits == [[("ifp.eu.ticks.v1", 0, 1225)]]


def test_a_broker_error_is_not_a_message():
    from app.kafka_io import KafkaSource

    class Error:
        def code(self):
            return 1

    source = KafkaSource(FakeConsumer([[FakeRecord(1, error=Error()), FakeRecord(2)]]), "ifp.eu.ticks.v1")
    assert [m.offset for m in source.read_window(5, 2)] == [2]


# ------------------------------------------------------------------ audit-service and catalog-api


class Recorder:
    def __init__(self, status=201, body=None):
        self.requests = []
        self.status = status
        self.body = body if body is not None else {"event_id": "evt_" + "2" * 32}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.body)


@pytest.fixture
def signed(env, tmp_path, monkeypatch):
    """An own assertion key, so ServiceClient can sign."""
    import os

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    own = tmp_path / "keys" / "own"
    own.mkdir(parents=True)
    (own / "assertion.key").write_bytes(Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    os.chmod(own / "assertion.key", 0o400)
    monkeypatch.setenv("IFP_KEYS_DIR", str(tmp_path / "keys"))


def window_fields():
    return {"window_id": "bat_" + "5e" * 16, "topic": "ifp.eu.ticks.v1", "partition": 0, "first_offset": 1200,
            "last_offset": 1224, "ticks_read": 25, "ticks_stored": 24, "ticks_duplicate": 0, "ticks_rejected": 1,
            "window_start": "2026-12-21T09:15:00Z", "window_end": "2026-12-21T09:15:05Z"}


def test_tick_window_is_one_event_whose_key_is_the_window_id(signed):
    from ifp_common.http import ServiceClient

    from app.calls import Audit

    recorder = Recorder()
    audit = Audit("http://audit-service-eu:8000", client=ServiceClient(
        "audit-service", "http://audit-service-eu:8000", transport=httpx.MockTransport(recorder.handler)))
    assert asyncio.run(audit.tick_window(window_fields())) == "evt_" + "2" * 32
    body = json.loads(recorder.requests[0].content)
    assert body["event_type"] == "tick.window" and body["idempotency_key"] == "5e" * 16
    assert body["fields"] == window_fields() and body["payloads"] == [] and body["outcome"] == "ok"
    assert recorder.requests[0].url.path == "/v1/events"
    assert "X-IFP-Assertion" in recorder.requests[0].headers and "Authorization" not in recorder.requests[0].headers


@pytest.mark.parametrize("status", [500, 503, 403, 422])
def test_an_event_not_accepted_is_audit_unavailable(signed, status):
    from ifp_common.errors import IfpError
    from ifp_common.http import ServiceClient

    from app.calls import Audit

    recorder = Recorder(status=status, body={"error": {"code": "x", "message": "x", "audit_ref": None}})
    audit = Audit("http://audit-service-eu:8000", client=ServiceClient(
        "audit-service", "http://audit-service-eu:8000", transport=httpx.MockTransport(recorder.handler)))
    with pytest.raises(IfpError) as refused:
        asyncio.run(audit.tick_window(window_fields()))
    assert refused.value.code == "audit_unavailable"


def test_tick_window_has_exactly_the_contract_fields(signed):
    from app.calls import Audit

    fields = dict(window_fields(), value="48.37")
    with pytest.raises(ValueError):
        asyncio.run(Audit("http://audit-service-eu:8000").tick_window(fields))


def test_freshness_names_market_ticks_only(signed):
    from ifp_common.http import ServiceClient

    from app.calls import Catalog

    recorder = Recorder(status=200, body={})
    catalog = Catalog("http://catalog-api-eu:8000", client=ServiceClient(
        "catalog-api", "http://catalog-api-eu:8000", transport=httpx.MockTransport(recorder.handler)))
    assert asyncio.run(catalog.freshness("2026-12-21T09:16:00Z", "2026-12-21T09:15:59Z")) is True
    request = recorder.requests[0]
    assert request.method == "PUT" and request.url.path == "/v1/products/market.ticks/freshness"
    assert json.loads(request.content) == {"last_loaded_at": "2026-12-21T09:16:00Z",
                                           "last_known_at": "2026-12-21T09:15:59Z"}


def test_a_freshness_failure_is_false_not_an_error(signed):
    from ifp_common.http import ServiceClient

    from app.calls import Catalog

    def down(request):
        raise httpx.ConnectError("catalog-api is stopped")

    catalog = Catalog("http://catalog-api-eu:8000", client=ServiceClient(
        "catalog-api", "http://catalog-api-eu:8000", transport=httpx.MockTransport(down)))
    assert asyncio.run(catalog.freshness("2026-12-21T09:16:00Z", "2026-12-21T09:15:59Z")) is False


# ------------------------------------------------------------------ statements and the migration


def test_the_upsert_replaces_only_with_a_later_tick():
    from app.stores import UPSERT

    text = " ".join(UPSERT.split())
    assert "ON CONFLICT (series_id) DO UPDATE" in text
    assert "WHERE (EXCLUDED.ts, EXCLUDED.seq) > (live.latest_value.ts, live.latest_value.seq)" in text


class Diag:
    def __init__(self, message, column=None):
        self.message_primary = message
        self.column_name = column


@pytest.mark.parametrize("message,state,column,reason", [
    ("ifp:unknown_wall", "23514", None, "unknown_wall"),
    ("ifp:walls_not_canonical", "23514", None, "unknown_wall"),
    ("ifp:wrong_residency", "23514", None, "wrong_residency"),
    ("null value in column", "23502", "walls", "missing_wall_tag"),
    ("value too long", "22001", None, "shape_violation"),
])
def test_a_database_refusal_maps_to_the_batch_reasons(monkeypatch, message, state, column, reason):
    import psycopg

    from app import stores

    error = psycopg.errors.IntegrityError(message)
    monkeypatch.setattr(type(error), "diag", property(lambda self: Diag(message, column)), raising=False)
    monkeypatch.setattr(type(error), "sqlstate", property(lambda self: state), raising=False)
    assert stores.map_refusal(error)[0] == reason


MIGRATION = pathlib.Path("/app/migrations/0001_latest_value.sql")


def test_the_migration_has_the_policies_of_data_model_section_4():
    text = " ".join(MIGRATION.read_text().split())
    assert "ALTER TABLE live.latest_value ENABLE ROW LEVEL SECURITY;" in text
    assert "ALTER TABLE live.latest_value FORCE ROW LEVEL SECURITY;" in text
    assert "CREATE POLICY w ON live.latest_value FOR ALL TO live_writer USING (true) WITH CHECK (true);" in text
    assert ("CREATE POLICY r ON live.latest_value FOR SELECT TO live_reader "
            "USING (walls <@ current_setting('ifp.walls', true)::text[]);") in text
    assert "GRANT SELECT, INSERT, UPDATE ON live.latest_value TO live_writer;" in text
    assert "GRANT SELECT ON live.latest_value TO live_reader;" in text
    assert "DELETE" not in text and "TRUNCATE" not in text and "BEGIN;" not in text and "COMMIT;" not in text


def test_the_migration_file_name_fits_the_shared_rules():
    from ifp_common.migrate import read_folder

    assert [m.name for m in read_folder("/app/migrations")] == ["0001_latest_value.sql"]
