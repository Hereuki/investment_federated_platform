"""The consumer of the tick topic (docs/contracts/api/stream.md, section 3).

confluent-kafka's plain consumer: group TICK_GROUP_ID, enable.auto.commit=false,
auto.offset.reset=earliest. Offsets are committed only by commit(), after a window is stored
and its latest values are written (stream.md 6.2, step 7). After a crash anywhere before that
the same messages are read again.

Blocking calls; the stream loop runs them through asyncio.to_thread.
"""

from __future__ import annotations

import datetime
import time

from ifp_common.logging import log_event

from app.messages import Message

POLL_SECONDS = 0.5


def consumer_config(bootstrap: str, group_id: str) -> dict:
    return {
        "bootstrap.servers": bootstrap,
        "group.id": group_id,
        "enable.auto.commit": False,
        "enable.auto.offset.store": False,
        "auto.offset.reset": "earliest",
        "client.id": "tick-ingest",
        "session.timeout.ms": 30000,
        "max.poll.interval.ms": 600000,  # a window waiting for audit-service must not lose the partition
        # Memory: the container has 128 MiB. librdkafka prefetches up to 64 MiB per partition by
        # default; a window is at most TICK_WINDOW_MAX small messages, so a few MiB are plenty.
        "queued.max.messages.kbytes": 4096,
        "fetch.max.bytes": 2097152,
        "max.partition.fetch.bytes": 1048576,
        "log_level": 3,
    }


class KafkaSource:
    """Reads windows from the topic. `consumer` is a confluent_kafka.Consumer (or a stand-in with
    subscribe, consume, commit, close, list_topics)."""

    def __init__(self, consumer, topic: str):
        self.consumer = consumer
        self.topic = topic
        self.healthy = False
        self.consumer.subscribe([topic], on_assign=self._assigned)
        self._held: list[Message] = []

    def _assigned(self, consumer, partitions) -> None:
        log_event("tick_partitions_assigned", partitions=[p.partition for p in partitions])

    @classmethod
    def create(cls, bootstrap: str, group_id: str, topic: str) -> "KafkaSource":
        from confluent_kafka import Consumer  # noqa: PLC0415 - only the real service needs the library

        return cls(Consumer(consumer_config(bootstrap, group_id)), topic)

    def read_window(self, seconds: float, most: int, *, monotonic=time.monotonic, now=None) -> list[Message]:
        """Step 1: messages until `seconds` have passed or `most` are read; each with its receipt
        time. Errors of the broker are logged (no content) and end nothing: the window goes on."""
        now = now or (lambda: datetime.datetime.now(datetime.timezone.utc))
        out: list[Message] = []
        deadline = monotonic() + seconds
        while len(out) < most:
            left = deadline - monotonic()
            if left <= 0:
                break
            try:
                batch = self.consumer.consume(num_messages=most - len(out), timeout=min(POLL_SECONDS, left))
            except Exception as exc:  # noqa: BLE001 - a broker or client error; logged, the loop goes on
                self.healthy = False
                log_event("kafka_error", "warning", error=type(exc).__name__)
                continue
            for record in batch or []:
                error = record.error()
                if error is not None:
                    self.healthy = False
                    if not _end_of_partition(error):
                        log_event("kafka_error", "warning", code=str(getattr(error, "code", lambda: "")()))
                    continue
                self.healthy = True
                out.append(Message(partition=record.partition(), offset=record.offset(), key=record.key(),
                                   value=record.value(), received_at=now()))
            if batch is not None and not batch:
                self.healthy = self.healthy or self._broker_answers()
        return out

    def _broker_answers(self) -> bool:
        try:
            self.consumer.list_topics(self.topic, timeout=1)
            return True
        except Exception:  # noqa: BLE001
            return False

    def commit(self, messages: list[Message]) -> None:
        """Step 7: the offsets of the window, synchronously. Raises if the broker refuses; the
        window's rows are safe to store again."""
        from confluent_kafka import TopicPartition  # noqa: PLC0415

        last: dict[int, int] = {}
        for message in messages:
            last[message.partition] = max(last.get(message.partition, -1), message.offset)
        if not last:
            return
        self.consumer.commit(offsets=[TopicPartition(self.topic, partition, offset + 1)
                                      for partition, offset in sorted(last.items())], asynchronous=False)

    def ping(self) -> bool:
        return self._broker_answers()

    def close(self) -> None:
        try:
            self.consumer.close()
        except Exception:  # noqa: BLE001
            pass


def _end_of_partition(error) -> bool:
    try:
        from confluent_kafka import KafkaError  # noqa: PLC0415

        return error.code() == KafkaError._PARTITION_EOF
    except Exception:  # noqa: BLE001
        return False
