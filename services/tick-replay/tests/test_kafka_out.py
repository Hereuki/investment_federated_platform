"""The producer and the topic against stand-ins of confluent-kafka (stream.md section 3; case 5 of
section 8: the topic is created with 1 partition and 24 hours' retention; a second start does not
fail)."""

from __future__ import annotations

import asyncio

import pytest


async def direct(fn, *args, **kw):
    return fn(*args, **kw)


class Future:
    def __init__(self, error=None):
        self.error = error

    def result(self, timeout=None):
        if self.error is not None:
            raise self.error


class FakeAdmin:
    def __init__(self):
        self.created = []
        self.exists = False
        self.down = False

    def create_topics(self, topics, request_timeout):
        from confluent_kafka import KafkaError, KafkaException

        self.created += topics
        if self.down:
            return {t.topic: Future(KafkaException(KafkaError(KafkaError._TRANSPORT))) for t in topics}
        if self.exists:
            return {t.topic: Future(KafkaException(KafkaError(KafkaError.TOPIC_ALREADY_EXISTS))) for t in topics}
        self.exists = True
        return {t.topic: Future() for t in topics}


class FakeProducer:
    def __init__(self, deliver=True):
        self.deliver = deliver
        self.produced = []
        self.purged = 0

    def produce(self, topic, key, value, on_delivery):
        self.produced.append((topic, key, value))
        self._callback = on_delivery

    def flush(self, timeout):
        if self.deliver:
            self._callback(None, object())
            return 0
        return 1

    def poll(self, timeout):
        return 0

    def purge(self, in_queue, in_flight):
        self.purged += 1


def test_the_producer_settings_are_those_of_the_contract():
    from app.kafka_out import producer_config

    config = producer_config("kafka-eu:9092")
    assert config["acks"] == "all" and config["enable.idempotence"] is True and config["linger.ms"] == 50


def test_case_5_the_topic_has_one_partition_and_24_hours_and_a_second_start_does_not_fail():
    from app.kafka_out import KafkaSink

    admin = FakeAdmin()
    sink = KafkaSink(FakeProducer(), admin, "ifp.eu.ticks.v1", to_thread=direct)
    asyncio.run(sink.ensure_topic())
    topic = admin.created[0]
    assert topic.topic == "ifp.eu.ticks.v1" and topic.num_partitions == 1 and topic.replication_factor == 1
    assert topic.config == {"retention.ms": "86400000"}
    asyncio.run(KafkaSink(FakeProducer(), admin, "ifp.eu.ticks.v1", to_thread=direct).ensure_topic())  # again: fine


def test_no_broker_no_topic():
    from app.kafka_out import KafkaSink
    from app.replay import SinkDown

    admin = FakeAdmin()
    admin.down = True
    with pytest.raises(SinkDown):
        asyncio.run(KafkaSink(FakeProducer(), admin, "ifp.eu.ticks.v1", to_thread=direct).ensure_topic())


def test_a_delivered_message_makes_the_sink_healthy():
    from app.kafka_out import KafkaSink

    producer = FakeProducer()
    sink = KafkaSink(producer, FakeAdmin(), "ifp.eu.ticks.v1", to_thread=direct)
    asyncio.run(sink.send(b"TICK-INS-GL-0001", b"{}"))
    assert sink.healthy and producer.produced == [("ifp.eu.ticks.v1", b"TICK-INS-GL-0001", b"{}")]


def test_an_undelivered_message_is_sink_down_and_not_kept():
    from app.kafka_out import KafkaSink
    from app.replay import SinkDown

    producer = FakeProducer(deliver=False)
    sink = KafkaSink(producer, FakeAdmin(), "ifp.eu.ticks.v1", to_thread=direct)
    sink.healthy = True
    with pytest.raises(SinkDown):
        asyncio.run(sink.send(b"k", b"{}"))
    assert sink.healthy is False and producer.purged == 1
