"""Writes what the builder would write for the fixture build (tokens.md, section 6): the slot's
assignment file and the build's credential file. Run once before the slot starts.

    python -m itest.setup_fixture
"""

import json
import os

BUILD_ID = "b_" + "1" * 32
DB = {"host": "serving-db-eu", "port": 5432, "name": "serving", "schema": BUILD_ID,
      "user": "r_" + BUILD_ID[2:], "password": "test-reader-11111111-password"}


def write(path: str, document: dict) -> None:
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    os.chmod(path + ".tmp", 0o440)
    os.replace(path + ".tmp", path)


if __name__ == "__main__":
    write("/run/ifp/slots/slot-03/assignment.json", {
        "version": 1, "generation": 1, "slot_no": 3, "state": "assigned", "build_id": BUILD_ID,
        "projection": "risk", "contract": "risk", "wall_scope": "eu-m001", "region": "EU",
        "mapping": "fixture-risk", "db": DB, "assigned_at": "2026-12-22T08:00:00Z"})
    write(f"/run/ifp/build-creds/{BUILD_ID}.json", {"version": 1, "build_id": BUILD_ID, "slot_no": 3, "db": DB})
    print("fixture written")
