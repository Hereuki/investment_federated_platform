"""Helpers of the L2 tests: publish ticks, read the databases, the stand-ins and the group's offset."""

from __future__ import annotations

import datetime
import json
import os
import time

import httpx
import psycopg
from psycopg.rows import dict_row

TOPIC = os.environ.get("TICK_TOPIC", "ifp.eu.ticks.v1")
GROUP = os.environ.get("TICK_GROUP_ID", "tick-ingest-eu")
BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "kafka-eu:9092")
STATE_DIR = os.environ.get("TEST_STATE_DIR", "/state")
PUBLIC = ("TICK-INS-GL-0001", "TICK-INS-GL-0002", "TICK-INS-GL-0003", "TICK-INS-GL-0004", "TICK-INS-GL-0005")
MARK = "MARK-PRT-EU-M001"
SERIES = PUBLIC + (MARK,)
PASSWORDS = {
    "record_owner": "IFP_PW_RECORD_OWNER", "tick_writer": "IFP_PW_TICK_WRITER", "ingest_writer": "IFP_PW_INGEST_WRITER",
    "builder_reader": "IFP_PW_BUILDER_READER", "live_owner": "IFP_PW_LIVE_OWNER", "live_writer": "IFP_PW_LIVE_WRITER",
    "live_reader": "IFP_PW_LIVE_READER",
}


# ------------------------------------------------------------------ state between steps


def save(name: str, value) -> None:
    with open(os.path.join(STATE_DIR, name + ".json"), "w", encoding="utf-8") as handle:
        json.dump(value, handle, default=str)


def load(name: str):
    with open(os.path.join(STATE_DIR, name + ".json"), encoding="utf-8") as handle:
        return json.load(handle)


# ------------------------------------------------------------------ messages


def ts(seconds_ago: float = 0.0) -> str:
    moment = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=seconds_ago)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def seq_base() -> int:
    """A fresh sequence range for one test: milliseconds now, times 1000."""
    return int(time.time() * 1000) * 1000


def tick(series: str, seq: int, value: str, *, at: str | None = None, **changes) -> dict:
    mark = series.startswith("MARK-")
    body = {"schema_version": 1, "series_id": series, "subject_class": "Portfolio" if mark else "Instrument",
            "subject_id": series.split("-", 1)[1], "kind": "mandate_mark" if mark else "trade_price",
            "ts": at or ts(2), "seq": seq, "value": value, "unit": "EUR",
            "walls": ["M-EU-001"] if mark else []}
    body.update(changes)
    return body


def round_robin(count: int, base: int, *, value_of=lambda n: f"4{n % 10}.{1000 + n:04d}") -> list[dict]:
    out = []
    for n in range(count):
        series = SERIES[n % len(SERIES)]
        value = f"71{n % 10}000.{n % 100:02d}" if series == MARK else value_of(n)
        out.append(tick(series, base + n, value, at=ts(count - n + 2)))
    return out


def publish(messages: list) -> None:
    """Each item: a dict (sent as JSON, key = its series_id) or bytes (key TICK-INS-GL-0001)."""
    from confluent_kafka import Producer

    producer = Producer({"bootstrap.servers": BOOTSTRAP, "acks": "all", "enable.idempotence": True,
                         "linger.ms": 50})
    for item in messages:
        if isinstance(item, (bytes, bytearray)):
            producer.produce(TOPIC, key=b"TICK-INS-GL-0001", value=bytes(item))
        else:
            key = str(item.get("series_id", "x")).encode()
            producer.produce(TOPIC, key=key, value=json.dumps(item, separators=(",", ":")).encode())
    assert producer.flush(30) == 0


# ------------------------------------------------------------------ the broker's offsets


def _consumer():
    from confluent_kafka import Consumer

    return Consumer({"bootstrap.servers": BOOTSTRAP, "group.id": GROUP, "enable.auto.commit": False})


def committed() -> int:
    """The group's committed offset of partition 0 (-1001 when none)."""
    from confluent_kafka import TopicPartition

    consumer = _consumer()
    try:
        return consumer.committed([TopicPartition(TOPIC, 0)], timeout=10)[0].offset
    finally:
        consumer.close()


def end_offset() -> int:
    from confluent_kafka import TopicPartition

    consumer = _consumer()
    try:
        return consumer.get_watermark_offsets(TopicPartition(TOPIC, 0), timeout=10)[1]
    finally:
        consumer.close()


def wait_until(predicate, timeout: float = 90.0, pause: float = 1.0, what: str = "a condition"):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not hold within {timeout} seconds")
        time.sleep(pause)


def wait_all_committed(timeout: float = 90.0) -> int:
    """Until tick-ingest has committed every message published so far (the last step of a window)."""
    end = end_offset()
    wait_until(lambda: committed() >= end, timeout, what=f"the committed offset to reach {end}")
    return end


# ------------------------------------------------------------------ the databases


def connect(role: str, *, host: str | None = None, dbname: str | None = None, password: str | None = None,
            autocommit: bool = True):
    live = role.startswith("live_") or (dbname == "live")
    host = host or os.environ["LIVE_DB_HOST" if live else "RECORD_DB_HOST"]
    dbname = dbname or ("live" if live else "record")
    password = password if password is not None else os.environ[PASSWORDS[role]]
    return psycopg.connect(host=host, dbname=dbname, user=role, password=password, connect_timeout=5,
                           autocommit=autocommit, row_factory=dict_row)


def rows(role: str, query: str, params=(), *, walls: str | None = None) -> list[dict]:
    with connect(role, autocommit=False) as connection:
        if walls is not None:
            connection.execute("SELECT set_config('ifp.walls', %s, true)", (walls,))
        out = connection.execute(query, params).fetchall()
        connection.rollback()
        return out


def ticks_of(seqs) -> list[dict]:
    return rows("record_owner", "SELECT * FROM ts.tick WHERE seq = ANY(%s) ORDER BY seq", (list(seqs),))


def quarantined(window_ids) -> list[dict]:
    return rows("record_owner", "SELECT * FROM quarantine.rejected_record WHERE batch_id = ANY(%s) ORDER BY reject_id",
                (list(window_ids),))


def latest(series: str) -> dict | None:
    found = rows("live_writer", "SELECT * FROM live.latest_value WHERE series_id = %s", (series,))
    return found[0] if found else None


# ------------------------------------------------------------------ the stand-ins and tick-ingest


def events(event_type: str | None = None) -> list[dict]:
    items = httpx.get(os.environ["AUDIT_URL"] + "/_test/events", timeout=10).json()["items"]
    return [e for e in items if event_type is None or e["event_type"] == event_type]


def windows_over(first: int, last: int) -> list[dict]:
    """The tick.window events whose offsets meet [first, last]."""
    return [e for e in events("tick.window")
            if e["fields"]["last_offset"] >= first and e["fields"]["first_offset"] <= last]


def set_audit(mode: str) -> None:
    assert httpx.post(os.environ["AUDIT_URL"] + "/_test/mode", json={"mode": mode}, timeout=10).status_code == 200


def freshness_calls() -> list[dict]:
    return httpx.get(os.environ["CATALOG_URL"] + "/_test/freshness", timeout=10).json()["items"]


def readyz() -> tuple[int, dict]:
    response = httpx.get(os.environ["TICK_INGEST_URL"] + "/readyz", timeout=10)
    return response.status_code, response.json()


def publish_and_wait(messages: list) -> tuple[int, int]:
    """Publish, wait until all is committed; returns (first offset, last offset) of these messages."""
    first = end_offset()
    publish(messages)
    end = wait_all_committed()
    return first, end - 1
