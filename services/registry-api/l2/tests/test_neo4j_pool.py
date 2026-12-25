"""Branch 44 (drawing 07) against a real PostgreSQL: the two pools, graph_slot_no,
REGISTRY_ENGINE_<PROJECTION>, the membership record and the restricted-membership route
(docs/test-plans/registry-api.md, REG-19 to REG-23, REG-26, REG-27, REG-31).

registry-api-graph-eu (compose.test.yaml) runs with REGISTRY_ENGINE_RESEARCH=both and
REGISTRY_ENGINE_TRADING=neo4j; registry-api-eu with every engine "ontop". Both share the
database; the engine is read from the instance that answers the call.
"""

import psycopg
import pytest

import reg

ISSUER = {"class": "ifp:Issuer", "id": "ISS-GL-0042"}
IDS = ["HLD-EU-0001", "ISS-GL-0042", "ISS-GL-0043"]


def graph(method, path, *, json=None, params=None):
    return reg.builder(method, path, json=json, params=params, base=reg.GRAPH)


def claim_through_graph(projection: str, scope: str, **more) -> dict:
    queued = reg.queue_standing(projection, scope, base=reg.GRAPH, **more)
    assert queued.status_code == 201, queued.text
    claimed = reg.claim(reg.GRAPH)
    assert claimed.status_code == 200, claimed.text
    return claimed.json()


def reserve(build_id: str, pool: str):
    return graph("POST", f"/v1/builds/{build_id}/reserve-slot", json={"pool": pool})


def membership(build_id: str, ids=IDS, base=reg.GRAPH):
    body = {"entity_ids": list(ids), "count": len(ids), "sha256": reg.sha256_text("\n".join(ids))}
    return reg.call("projection-builder", "PUT", f"/v1/builds/{build_id}/membership", json=body, base=base)


def neo4j_slots() -> dict:
    answer = graph("GET", "/v1/slots", params={"pool": "neo4j"})
    assert answer.status_code == 200
    return {slot["slot_no"]: slot for slot in answer.json()["items"]}


def build_of(build_id: str) -> dict:
    answer = graph("GET", f"/v1/builds/{build_id}")
    assert answer.status_code == 200, answer.text
    return answer.json()


def restricted(build_ids, by="query-api"):
    answer = reg.call(by, "POST", "/v1/builds/restricted-membership", json={"build_ids": list(build_ids)})
    assert answer.status_code == 200, answer.text
    return [item["holds_restricted_entity"] for item in answer.json()["items"]]


def live_on_both(projection="research", scope="eu-public", ids=IDS, **more) -> dict:
    claimed = claim_through_graph(projection, scope, **more)
    reserve(claimed["build_id"], "ontop")
    reserve(claimed["build_id"], "neo4j")
    assert membership(claimed["build_id"], ids).status_code == 200
    published = reg.publish(claimed["build_id"], reg.manifest_of(claimed), base=reg.GRAPH)
    assert published.status_code == 200, published.text
    return {**claimed, **published.json()}


# ------------------------------------------------------------------ REG-19 to REG-23


def test_reg_19_both_pools_are_made_and_listed():
    answer = graph("GET", "/v1/slots")
    items = answer.json()["items"]
    assert [(i["pool"], i["slot_no"]) for i in items] == [("ontop", n) for n in range(1, reg.SLOTS + 1)] + \
        [("neo4j", 1), ("neo4j", 2)]
    assert [i["slot_identity"] for i in items[reg.SLOTS:]] == ["neo4j-slot-01", "neo4j-slot-02"]
    names = [r["name"] for r in reg.sql("SELECT name FROM reg.schema_migration ORDER BY version")]
    assert names[-1] == "0002_neo4j_pool_and_membership.sql"


def test_reg_20_the_neo4j_pool_runs_out_on_its_own_and_an_ontop_projection_cannot_ask_for_it():
    risk = claim_through_graph("risk", "eu-m001")
    assert risk["engine"] == "ontop" and risk["state"]["engine"] == "ontop"
    refused = reserve(risk["build_id"], "neo4j")
    assert (refused.status_code, reg.code(refused)) == (409, "build_state_conflict")
    reg.builder("POST", f"/v1/builds/{risk['build_id']}/fail", json={"failure_code": "slot_not_ready", "step": "publish"})
    one = claim_through_graph("trading", "eu-m001")
    assert one["engine"] == "neo4j" and reserve(one["build_id"], "neo4j").json()["slot_no"] == 1
    reg.builder("POST", f"/v1/builds/{one['build_id']}/fail", json={"failure_code": "slot_not_ready", "step": "publish"})
    two = claim_through_graph("research", "eu-public")
    assert two["engine"] == "both" and reserve(two["build_id"], "neo4j").json()["slot_no"] == 2
    reg.builder("POST", f"/v1/builds/{two['build_id']}/fail", json={"failure_code": "slot_not_ready", "step": "publish"})
    three = claim_through_graph("research", "eu-rl01")
    out = reserve(three["build_id"], "neo4j")
    assert (out.status_code, reg.code(out)) == (409, "no_free_slot")  # 1 and 2 drain
    assert reserve(three["build_id"], "ontop").status_code == 200   # while Ontop slots are idle


def test_reg_21_a_requested_build_needs_two_idle_slots_in_each_pool_it_publishes_to():
    trading = claim_through_graph("trading", "eu-m001")
    reserve(trading["build_id"], "neo4j")
    for projection in ("trading", "research"):   # neo4j with 1 idle; both with 10 and 1
        asked = reg.call("query-api", "POST", "/v1/build-requests", base=reg.GRAPH,
                         json=reg.requested_body(projection, "eu-m001" if projection == "trading" else "eu-public"))
        assert (asked.status_code, reg.code(asked)) == (503, "no_free_slot"), projection
    assert reg.sql("SELECT count(*) AS n FROM reg.build_request WHERE kind = 'requested'") == [{"n": 0}]
    ontop = reg.call("query-api", "POST", "/v1/build-requests", base=reg.GRAPH,
                     json=reg.requested_body("risk", "eu-m001"))
    assert ontop.status_code == 201, ontop.text


def test_reg_22_a_requested_build_on_the_neo4j_pool_expires_its_slot_drains_its_record_stays():
    asked = reg.call("query-api", "POST", "/v1/build-requests", base=reg.GRAPH,
                     json=reg.requested_body("trading", "eu-m001"))
    assert asked.status_code == 201, asked.text
    claimed = reg.claim(reg.GRAPH).json()
    reserve(claimed["build_id"], "neo4j")
    membership(claimed["build_id"])
    assert reg.publish(claimed["build_id"], reg.manifest_of(claimed), base=reg.GRAPH).status_code == 200
    assert graph("POST", f"/v1/builds/{claimed['build_id']}/expire", json={}).status_code == 200
    due = graph("GET", "/v1/builds/due-for-retire").json()["items"]
    assert [b["build_id"] for b in due] == [claimed["build_id"]]
    assert neo4j_slots()[1]["state"] == "draining"
    released = graph("POST", "/v1/slots/1/release", params={"pool": "neo4j"}, json={})
    assert released.status_code == 200 and released.json()["pool"] == "neo4j"
    assert graph("POST", f"/v1/builds/{claimed['build_id']}/retire", json={}).status_code == 200
    assert reg.sql("SELECT count(*) AS n FROM reg.build_membership WHERE build_id = %s",
                   (claimed["build_id"],)) == [{"n": 3}]


def test_reg_23_a_both_build_goes_live_only_with_both_slots_and_its_record():
    research = claim_through_graph("research", "eu-public")
    build_id = research["build_id"]
    first = reserve(build_id, "ontop")
    assert first.status_code == 200 and first.json()["slot_identity"].startswith("ontop-slot-")
    manifest = reg.manifest_of(research)
    one_slot = reg.publish(build_id, manifest, base=reg.GRAPH)
    assert (one_slot.status_code, reg.code(one_slot)) == (409, "build_state_conflict")
    second = reserve(build_id, "neo4j")
    assert second.json() == {"pool": "neo4j", "slot_no": 1, "slot_identity": "neo4j-slot-01", "generation": 1}
    again = reserve(build_id, "neo4j")
    assert (again.status_code, reg.code(again)) == (409, "build_state_conflict")
    no_record = reg.publish(build_id, manifest, base=reg.GRAPH)
    assert (no_record.status_code, reg.code(no_record)) == (409, "membership_missing")
    assert membership(build_id).status_code == 200
    live = reg.publish(build_id, manifest, base=reg.GRAPH)
    assert live.status_code == 200, live.text
    view = live.json()["build"]
    assert view["slot_no"] == first.json()["slot_no"] and view["graph_slot_identity"] == "neo4j-slot-01"
    switched = reg.audit_events("build.switched")
    assert switched[-1]["fields"]["membership_count"] == 3


def test_reg_23_a_neo4j_build_holds_no_ontop_slot_and_resolves_to_its_neo4j_slot():
    trading = claim_through_graph("trading", "eu-m001")
    refused = reserve(trading["build_id"], "ontop")
    assert (refused.status_code, reg.code(refused)) == (409, "build_state_conflict")
    reserve(trading["build_id"], "neo4j")
    membership(trading["build_id"])
    live = reg.publish(trading["build_id"], reg.manifest_of(trading), base=reg.GRAPH)
    assert live.status_code == 200 and live.json()["build"]["slot_no"] is None
    resolved = reg.resolve("trading", "eu-m001")
    assert resolved.status_code == 200 and resolved.json()["build"]["graph_slot_identity"] == "neo4j-slot-01"


def test_reg_23_the_replaced_build_drains_both_slots():
    first = live_on_both()
    second = live_on_both(reason="age", only_if_no_live_build=False)
    replaced = second["replaced"]
    assert replaced["build_id"] == first["build_id"] and replaced["graph_slot_no"] == 1
    assert neo4j_slots()[1]["state"] == "draining"
    assert graph("POST", "/v1/slots/1/release", params={"pool": "neo4j"}, json={}).status_code == 200
    held = graph("POST", f"/v1/builds/{first['build_id']}/retire", json={})
    assert (held.status_code, reg.code(held)) == (409, "slot_state_conflict")  # its Ontop slot still drains
    reg.release_and_retire(first["build_id"], replaced["slot_no"])
    live_slot = graph("POST", "/v1/slots/2/release", params={"pool": "neo4j"}, json={})
    assert (live_slot.status_code, reg.code(live_slot)) == (409, "slot_state_conflict")  # the live build's


# ------------------------------------------------------------------ REG-26, REG-27, REG-31


def test_reg_26_the_membership_record():
    live = reg.make_live("risk", "eu-m001")  # first: a build that is live already
    research = claim_through_graph("research", "eu-public")
    build_id = research["build_id"]
    assert membership(build_id).json() == {"build_id": build_id, "count": 3, "sha256": reg.sha256_text("\n".join(IDS))}
    assert membership(build_id).status_code == 200  # the same again: nothing changes
    other = membership(build_id, ["ISS-GL-0099"])
    assert (other.status_code, reg.code(other)) == (409, "membership_already_recorded")
    unsorted = membership(build_id, list(reversed(IDS)))
    assert (unsorted.status_code, reg.code(unsorted)) == (422, "membership_mismatch")
    body = {"entity_ids": IDS, "count": 2, "sha256": reg.sha256_text("\n".join(IDS))}
    wrong = reg.call("projection-builder", "PUT", f"/v1/builds/{build_id}/membership", json=body, base=reg.GRAPH)
    assert (wrong.status_code, reg.code(wrong)) == (422, "membership_mismatch")
    late = membership(live["build"]["build_id"])
    assert (late.status_code, reg.code(late)) == (409, "build_state_conflict")
    rows = reg.sql("SELECT entity_id FROM reg.build_membership WHERE build_id = %s ORDER BY entity_id", (build_id,))
    assert [r["entity_id"] for r in rows] == IDS


def test_reg_26_the_service_role_can_neither_change_nor_delete_the_record():
    research = claim_through_graph("research", "eu-public")
    membership(research["build_id"])
    for statement in ("DELETE FROM reg.build_membership", "UPDATE reg.build_membership SET entity_id = 'X'",
                      "DELETE FROM reg.build_member_set", "UPDATE reg.build_member_set SET count = 0"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reg.sql(statement, user="registry_app")
    with pytest.raises(psycopg.errors.CheckViolation):
        reg.sql("INSERT INTO reg.build_membership VALUES (%s, 'ISS-LATE')", (research["build_id"],))


def test_reg_27_restricted_membership_before_during_and_after_a_restriction():
    holding = live_on_both()
    clean = live_on_both("research", "eu-rl01", ids=["ISS-GL-0500"])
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
    first = live_on_both()
    second = live_on_both(reason="age", only_if_no_live_build=False)
    replaced = second["replaced"]
    graph("POST", "/v1/slots/1/release", params={"pool": "neo4j"}, json={})
    reg.release_and_retire(first["build_id"], replaced["slot_no"])
    assert build_of(first["build_id"])["status"] == "retired"
    assert reg.sql("SELECT count(*) AS n FROM reg.build_membership WHERE build_id = %s",
                   (first["build_id"],)) == [{"n": 3}]
    assert restricted([first["build_id"]]) == [False]
