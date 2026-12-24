"""The producer and the topic (docs/contracts/api/stream.md, section 3).

    topic        ifp.<cell>.ticks.v1, 1 partition, replication factor 1, retention.ms 86400000;
                 created by tick-replay at start if it does not exist (safe to repeat)
    producer     acks=all, enable.idempotence=true, linger.ms=50 (confluent-kafka's plain producer)

send() waits until the broker has taken the message (or not): the replay sends the same message
again rather than piling messages up while the broker is down.
"""

from __future__ import annotations

import asyncio

from ifp_common.logging import log_event

from app.replay import SinkDown

RETENTION_MS = "86400000"
SEND_TIMEOUT_SECONDS = 12.0
ADMIN_TIMEOUT_SECONDS = 10.0


def producer_config(bootstrap: str) -> dict:
    return {
        "bootstrap.servers": bootstrap,
        "acks": "all",
        "enable.idempotence": True,
        "linger.ms": 50,
        "message.timeout.ms": 10000,
        # Memory: the container has 64 MiB. One message is in flight at a time (send waits for the
        # broker), so the producer's queue is kept small instead of librdkafka's 1 GiB bound.
        "queue.buffering.max.messages": 1000,
        "queue.buffering.max.kbytes": 1024,
        "client.id": "tick-replay",
        "log_level": 3,
    }


def topic_spec(topic: str):
    from confluent_kafka.admin import NewTopic  # noqa: PLC0415

    return NewTopic(topic, num_partitions=1, replication_factor=1, config={"retention.ms": RETENTION_MS})


class KafkaSink:
    """`producer` is a confluent_kafka.Producer, `admin` an AdminClient (or stand-ins)."""

    def __init__(self, producer, admin, topic: str, *, to_thread=asyncio.to_thread):
        self.producer = producer
        self.admin = admin
        self.topic = topic
        self.healthy = False
        self._to_thread = to_thread

    @classmethod
    def create(cls, bootstrap: str, topic: str) -> "KafkaSink":
        from confluent_kafka import Producer  # noqa: PLC0415
        from confluent_kafka.admin import AdminClient  # noqa: PLC0415

        return cls(Producer(producer_config(bootstrap)), AdminClient({"bootstrap.servers": bootstrap}), topic)

    # ------------------------------------------------------------------ the topic

    def _ensure_topic(self) -> bool:
        """Create the topic; True when it exists afterwards (made now or before)."""
        futures = self.admin.create_topics([topic_spec(self.topic)], request_timeout=ADMIN_TIMEOUT_SECONDS)
        try:
            futures[self.topic].result(timeout=ADMIN_TIMEOUT_SECONDS + 2)
            log_event("tick_topic_created", topic=self.topic, partitions=1, retention_ms=int(RETENTION_MS))
            return True
        except Exception as exc:  # noqa: BLE001 - KafkaException; "already exists" is success
            if _already_exists(exc):
                log_event("tick_topic_exists", topic=self.topic)
                return True
            log_event("tick_topic_not_created", "warning", error=type(exc).__name__)
            return False

    async def ensure_topic(self) -> None:
        if not await self._to_thread(self._ensure_topic):
            self.healthy = False
            raise SinkDown("the topic could not be created")

    # ------------------------------------------------------------------ one message

    def _send(self, key: bytes, value: bytes) -> None:
        outcome: dict = {}

        def delivered(error, message):
            outcome["error"] = error

        try:
            self.producer.produce(self.topic, key=key, value=value, on_delivery=delivered)
        except BufferError:
            self.producer.poll(1)
            raise SinkDown("the producer's buffer is full") from None
        left = self.producer.flush(SEND_TIMEOUT_SECONDS)
        if left or "error" not in outcome or outcome["error"] is not None:
            try:
                self.producer.purge(in_queue=True, in_flight=False)
            except Exception:  # noqa: BLE001
                pass
            raise SinkDown("the broker did not take the message")

    async def send(self, key: bytes, value: bytes) -> None:
        try:
            await self._to_thread(self._send, key, value)
        except SinkDown:
            self.healthy = False
            raise
        self.healthy = True

    def close(self) -> None:
        try:
            self.producer.flush(2)
        except Exception:  # noqa: BLE001
            pass


def _already_exists(exc: Exception) -> bool:
    try:
        from confluent_kafka import KafkaError  # noqa: PLC0415

        error = exc.args[0] if exc.args else None
        return getattr(error, "code", lambda: None)() == KafkaError.TOPIC_ALREADY_EXISTS
    except Exception:  # noqa: BLE001
        return False
