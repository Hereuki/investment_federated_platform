"""One writer process of the concurrency test (tests/test_l2.py, AUD-20).

    python l2_writer.py <url of an audit-service instance> <count> <build id tag> <start time>

Waits for the start time, so that all writers begin together, then posts <count> events as
different services and prints the seq of each.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))

import harness  # noqa: E402

SERVICES = ("projection-builder", "registry-api")


def main() -> int:
    url, count, tag, start_at = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4])
    writer = harness.L2Harness().other(url)
    time.sleep(max(0.0, start_at - time.time()))
    for number in range(count):
        service = SERVICES[number % len(SERVICES)]
        event_type = "build.started" if service == "projection-builder" else "build.switched"
        stored = writer.stored(service, event_type, ids={"build_id": tag}, fields={"n": number, "pid": os.getpid()})
        print(stored["seq"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
