"""What ingest-batch has done on record-db before tick-ingest starts (api/stream.md 6.1: "waits for
ingest-batch-<cell> completed: the tables and the product registration exist"), for the L2 project
only: the generated record migrations (as record_owner, lock key 7810, bookkeeping in ctl, as
services/ingest/app/store.py owner_step does), this cell's walls into ctl.wall and market.ticks
into ctl.data_product. Then the tick topic, as tick-replay would make it.

    python /app/l2/prepare_record.py
"""

from __future__ import annotations

import json
import os
import sys
import time

from ifp_common.migrate import apply_migrations, connect_with_retry


def main() -> int:
    host, region = os.environ["RECORD_DB_HOST"], os.environ["IFP_REGION"]
    password = os.environ["IFP_PW_RECORD_OWNER"]
    applied = apply_migrations(host=host, dbname="record", user="record_owner", password=password,
                               folder="/app/generated/db/record", lock_key=7810, schema="ctl")
    policy = json.load(open("/app/generated/policy/data.json", encoding="utf-8"))
    plan = json.load(open("/app/generated/ingest/market.ticks.plan.json", encoding="utf-8"))
    cell = os.environ["IFP_CELL"]
    connection = connect_with_retry(host=host, port=5432, dbname="record", user="record_owner", password=password)
    with connection.transaction():
        for wall_id, wall in sorted(policy["ifp"]["walls"].items()):
            if wall["cell"] == cell:
                connection.execute("INSERT INTO ctl.wall (wall_id, kind, label) VALUES (%s, %s, %s)"
                                   " ON CONFLICT (wall_id) DO NOTHING", (wall_id, wall["kind"], wall["label"]))
        connection.execute(
            "INSERT INTO ctl.data_product (product_id, family, synthetic, records_availability, contract_version)"
            " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (product_id) DO NOTHING",
            (plan["product"], plan["family"], plan["synthetic"], plan["records_availability"], plan["contract_version"]))
    connection.close()
    print(json.dumps({"event": "record_prepared", "applied": applied, "region": region}))

    from confluent_kafka.admin import AdminClient, NewTopic

    admin = AdminClient({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP"]})
    topic = os.environ["TICK_TOPIC"]
    for _ in range(60):
        futures = admin.create_topics([NewTopic(topic, num_partitions=1, replication_factor=1,
                                                config={"retention.ms": "86400000"})], request_timeout=10)
        try:
            futures[topic].result(timeout=12)
            break
        except Exception as exc:  # noqa: BLE001
            if "TOPIC_ALREADY_EXISTS" in str(exc) or "already exists" in str(exc):
                break
            time.sleep(2)
    else:
        print("the topic could not be created", file=sys.stderr)
        return 1
    print(json.dumps({"event": "topic_ready", "topic": topic}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
