"""Drawing 07 against a real PostgreSQL: the one pool of Neo4j slots (branch 54: the Ontop pool,
graph_slot_no and REGISTRY_ENGINE_<PROJECTION> are gone), the membership record and the
restricted-membership route (docs/test-plans/registry-api.md, REG-19, REG-22, REG-23, REG-26,
REG-27, REG-31). The migration of branch 54 (REG-33) is in test_one_pool.py.
"""

import psycopg
import pytest

import reg

ISSUER = {"class": "ifp:Issuer", "id": "ISS-GL-0042"}
IDS = ["HLD-EU-0001", "ISS-GL-0042", "ISS-GL-0043"]


def claim(projection: str, scope: str, **more) -> dict:
    queued = reg.queue_standing(projection, scope, **more)
    assert queued.status_code == 201, queued.text
    claimed = reg.claim()
    assert claimed.status_code == 200, claimed.text
    return claimed.json()


def membership(build_id: str, ids=IDS):
    return reg.record(build_id, list(ids))


def slots() -> dict:
    answer = reg.builder("GET", "/v1/slots")
    assert answer.status_code == 200
    return {slot["slot_no"]: slot for slot in answer.json()["items"]}


def build_of(build_id: str) -> dict:
    answer = reg.builder("GET", f"/v1/builds/{build_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def restricted(build_ids, by="query-api"):
    answer = reg.call(by, "POST", "/v1/builds/restricted-membership", json={"build_ids": list(build_ids)})
    assert answer.status_code == 200, answer.text
    return [item["holds_restricted_entity"] for item in answer.json()["items"]]


def live_with(projection="research", scope="eu-public", ids=IDS, **more) -> dict:
    claimed = claim(projection, scope, **more)
    assert reg.reserve(claimed["build_id"], with_record=False).status_code == 200
    assert membership(claimed["build_id"], ids).status_code == 200
    published = reg.publish(claimed["build_id"], reg.manifest_of(claimed))
    assert published.status_code == 200, published.text
    return {**claimed, **published.json()}


# ------------------------------------------------------------------ REG-19, REG-22, REG-23


def test_reg_19_one_pool_of_neo4j_slots_is_made_and_listed():
    answer = reg.builder("GET", "/v1/slots")
    items = answer.json()["items"]
    assert [i["slot_no"] for i in items] == list(range(1, reg.SLOTS + 1)) and reg.SLOTS == 10
    assert [i["slot_identity"] for i in items] == [f"neo4j-slot-{n:02d}" for n in range(1, 11)]
    assert all("pool" not in item for item in items)
    names = [row["name"] for row in reg.sql("SELECT name FROM reg.schema_migration ORDER BY version")]
    assert names[-1] == "0003_one_pool.sql"
    columns = {(row["table_name"], row["column_name"]) for row in reg.sql(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'reg'")}
    assert ("build", "graph_slot_no") not in columns and ("slot", "pool") not in columns
    for refused in (reg.builder("GET", "/v1/slots", params={"pool": "neo4j"}),
                    reg.builder("POST", "/v1/slots/1/release", params={"pool": "neo4j"}, json={})):
        assert (refused.status_code, reg.code(refused)) == (422, "validation_failed")


def test_reg_19_a_reserve_that_names_a_pool_is_refused_and_a_claim_names_no_engine():
    claimed = claim("trading", "eu-m001")
    assert "engine" not in claimed and claimed["state"] == {"free_slots": 10, "requested_today": 0}
    for body in ({"pool": "neo4j"}, {"pool": "ontop"}):
        named = reg.builder("POST", f"/v1/builds/{claimed['build_id']}/reserve-slot", json=body)
        assert (named.status_code, reg.code(named)) == (422, "validation_failed")
    taken = reg.reserve(claimed["build_id"])
    assert taken.json() == {"slot_no": 1, "slot_identity": "neo4j-slot-01", "generation": 1}
    again = reg.reserve(claimed["build_id"])
    assert (again.status_code, reg.code(again)) == (409, "build_state_conflict")


def test_reg_22_a_requested_build_expires_its_slot_drains_its_record_stays():
    asked = reg.call("query-api", "POST", "/v1/build-requests", json=reg.requested_body("trading", "eu-m001"))
    assert asked.status_code == 201, asked.text
    claimed = reg.claim().json()
    assert reg.reserve(claimed["build_id"]).status_code == 200
    assert reg.publish(claimed["build_id"], reg.manifest_of(claimed)).status_code == 200
    assert reg.builder("POST", f"/v1/builds/{claimed['build_id']}/expire", json={}).status_code == 200
    due = reg.builder("GET", "/v1/builds/due-for-retire").json()["items"]
    assert [item["build_id"] for item in due] == [claimed["build_id"]]
    assert slots()[1]["state"] == "draining"
    released = reg.builder("POST", "/v1/slots/1/release", json={})
    assert released.status_code == 200 and released.json() == {"slot_no": 1, "generation": 2}
    assert reg.builder("POST", f"/v1/builds/{claimed['build_id']}/retire", json={}).status_code == 200
    assert reg.sql("SELECT count FROM reg.build_member_set WHERE build_id = %s",
                   (claimed["build_id"],)) == [{"count": 1}]


def test_reg_23_a_build_goes_live_only_with_its_slot_and_its_record():
    research = claim("research", "eu-public")
    build_id, manifest = research["build_id"], reg.manifest_of(research)
    no_slot = reg.publish(build_id, manifest)
    assert (no_slot.status_code, reg.code(no_slot)) == (409, "build_state_conflict")
    assert reg.reserve(build_id, with_record=False).status_code == 200
    no_record = reg.publish(build_id, manifest)
    assert (no_record.status_code, reg.code(no_record)) == (409, "membership_missing")
    assert membership(build_id).status_code == 200
    live = reg.publish(build_id, manifest)
    assert live.status_code == 200, live.text
    view = live.json()["build"]
    assert (view["slot_no"], view["slot_identity"]) == (1, "neo4j-slot-01")
    assert "graph_slot_no" not in view and "graph_slot_identity" not in view
    switched = reg.audit_events("build.switched")[-1]
    assert switched["fields"]["membership_count"] == 3 and switched["fields"]["slot_no"] == 1
    resolved = reg.resolve("research", "eu-public")
    assert resolved.status_code == 200 and resolved.json()["build"]["slot_identity"] == "neo4j-slot-01"


def test_reg_23_the_replaced_build_drains_its_one_slot():
    first = live_with()
    second = live_with(reason="age", only_if_no_live_build=False)
    assert second["replaced"] == {"build_id": first["build_id"], "slot_no": 1}
    assert slots()[1]["state"] == "draining"
    reg.release_and_retire(first["build_id"], 1)
    live_slot = reg.builder("POST", "/v1/slots/2/release", json={})
    assert (live_slot.status_code, reg.code(live_slot)) == (409, "slot_state_conflict")


# ------------------------------------------------------------------ REG-26, REG-27, REG-31


def test_reg_26_the_membership_record():
    live = reg.make_live("risk", "eu-m001")  # first: a build that is live already
    research = claim("research", "eu-public")
    build_id = research["build_id"]
    assert membership(build_id).json() == {"build_id": build_id, "count": 3, "sha256": reg.sha256_text("\n".join(IDS))}
    assert membership(build_id).status_code == 200  # the same again: nothing changes
    other = membership(build_id, ["ISS-GL-0099"])
    assert (other.status_code, reg.code(other)) == (409, "membership_already_recorded")
    unsorted = membership(build_id, list(reversed(IDS)))
    assert (unsorted.status_code, reg.code(unsorted)) == (422, "membership_mismatch")
    body = {"entity_ids": IDS, "count": 2, "sha256": reg.sha256_text("\n".join(IDS))}
    wrong = reg.call("projection-builder", "PUT", f"/v1/builds/{build_id}/membership", json=body)
    assert (wrong.status_code, reg.code(wrong)) == (422, "membership_mismatch")
    late = membership(live["build"]["build_id"])  # every live build has its record since branch 54
    assert (late.status_code, reg.code(late)) == (409, "membership_already_recorded")
    rows = reg.sql("SELECT entity_id FROM reg.build_membership WHERE build_id = %s ORDER BY entity_id", (build_id,))
    assert [r["entity_id"] for r in rows] == IDS
    assert reg.builder("POST", f"/v1/builds/{build_id}/fail",
                       json={"failure_code": "tests_failed", "step": "test"}).status_code == 200
    failed = claim("client", "eu-m001")
    assert reg.builder("POST", f"/v1/builds/{failed['build_id']}/fail",
                       json={"failure_code": "tests_failed", "step": "test"}).status_code == 200
    too_late = membership(failed["build_id"])
    assert (too_late.status_code, reg.code(too_late)) == (409, "build_state_conflict")
    rows = reg.sql("SELECT entity_id FROM reg.build_membership WHERE build_id = %s ORDER BY entity_id", (build_id,))
    assert [r["entity_id"] for r in rows] == IDS


def test_reg_26_the_service_role_can_neither_change_nor_delete_the_record():
    research = claim("research", "eu-public")
    membership(research["build_id"])
    for statement in ("DELETE FROM reg.build_membership", "UPDATE reg.build_membership SET entity_id = 'X'",
                      "DELETE FROM reg.build_member_set", "UPDATE reg.build_member_set SET count = 0"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reg.sql(statement, user="registry_app")
    with pytest.raises(psycopg.errors.CheckViolation):
        reg.sql("INSERT INTO reg.build_membership VALUES (%s, 'ISS-LATE')", (research["build_id"],))


def test_reg_27_restricted_membership_before_during_and_after_a_restriction():
    holding = live_with()
    clean = live_with("research", "eu-rl01", ids=["ISS-GL-0500"])
    unknown = "b_" + "f" * 32
    assert restricted([holding["build_id"], clean["build_id"], unknown]) == [False, False, None]
    added = reg.call("oversight-service", "POST", "/v1/restrictions",
                     json={"entities": [ISSUER], "reason_code": "inside_information"},
                     headers={"X-IFP-Approval": reg.approval("restriction_add", {"entities": [ISSUER]})})
    assert added.status_code == 201, added.text
    assert restricted([holding["build_id"], clean["build_id"]], by="systems-query") == [True, False]
    rid = added.json()["restriction_id"]
    removed = reg.call("oversight-service", "DELETE", f"/v1/restrictions/{rid}",
                       headers={"X-IFP-Approval": reg.approval("restriction_remove", {"restriction_id": rid})})
    assert removed.status_code == 200, removed.text
    assert restricted([holding["build_id"]], by="xregion-query") == [False]


def test_reg_31_a_retired_build_keeps_its_record_and_is_never_null():
    first = live_with()
    second = live_with(reason="age", only_if_no_live_build=False)
    replaced = second["replaced"]
    reg.release_and_retire(first["build_id"], replaced["slot_no"])
    assert build_of(first["build_id"])["status"] == "retired"
    assert reg.sql("SELECT count(*) AS n FROM reg.build_membership WHERE build_id = %s",
                   (first["build_id"],)) == [{"n": 3}]
    assert restricted([first["build_id"]]) == [False]
