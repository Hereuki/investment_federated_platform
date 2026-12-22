"""The restriction (deny) list against the real tables (REG-12, REG-14; REG-10, REG-11 and
REG-13 once more with the keys keys-init made; contract tests 7b, 7e, 11 and 13 to 16)."""

import time

import pytest

import reg

ISSUER = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}]
TWO = [{"class": "ifp:Issuer", "id": "ISS-GL-0042"}, {"class": "ifp:Instrument", "id": "INS-GL-0003"}]


def add(entities=ISSUER, *, token=..., reason="inside_information", identity="oversight-service", base=reg.REGISTRY):
    if token is ...:
        token = reg.approval("restriction_add", {"entities": entities}, reason_code=reason)
    headers = {} if token is None else {"X-IFP-Approval": token}
    return reg.call(identity, "POST", "/v1/restrictions", json={"entities": entities, "reason_code": reason},
                    headers=headers, base=base)


def remove(restriction_id, *, token=..., identity="oversight-service"):
    if token is ...:
        token = reg.approval("restriction_remove", {"restriction_id": restriction_id})
    headers = {} if token is None else {"X-IFP-Approval": token}
    return reg.call(identity, "DELETE", f"/v1/restrictions/{restriction_id}", headers=headers)


def listed(identity="query-api", state=None):
    answer = reg.call(identity, "GET", "/v1/restrictions", params={"state": state} if state else None)
    assert answer.status_code == 200, answer.text
    return answer.json()


def last_change():
    return reg.sql("SELECT last_restriction_change_at FROM reg.cell_state")[0]["last_restriction_change_at"]


def test_reg_12_contract_13_a_restriction_is_added_with_an_approved_two_person_session():
    """REG-12: stored; audited; the latest restriction time moves forward."""
    build = reg.make_live("risk", "eu-m001")["build"]
    assert reg.resolve("risk", "eu-m001").json()["standing_restriction_notice"] is False
    assert last_change() is None and listed()["last_restriction_change_at"] is None
    time.sleep(1.1)  # the times of the API are whole seconds
    answer = add(TWO)
    assert answer.status_code == 201, answer.text
    made = answer.json()
    assert made["entities"] == TWO and made["reason_code"] == "inside_information"
    assert (made["added_by"], made["add_approved_by"]) == (reg.PERSON_A, reg.PERSON_B)
    assert (made["removed_at"], made["removed_by"], made["remove_approved_by"]) == (None, None, None)
    row = reg.sql("SELECT * FROM reg.restriction")
    assert len(row) == 1 and row[0]["restriction_id"] == made["restriction_id"]
    assert (row[0]["added_by"], row[0]["add_approved_by"]) == (reg.PERSON_A, reg.PERSON_B)
    first_change = last_change()
    assert first_change is not None and first_change == row[0]["added_at"]

    events = reg.audit_events("restriction.added")
    assert len(events) == 1 and events[0]["event_id"] == made["audit_ref"]
    assert events[0]["ids"] == {"actor": "person:" + reg.PERSON_A}
    assert events[0]["fields"] == {
        "restriction_id": made["restriction_id"], "approval_id": row[0]["add_approval_id"],
        "requested_by": reg.PERSON_A, "approved_by": reg.PERSON_B, "reason_code": "inside_information",
        "entity_count": 2}
    # contract test 7e (barrier): the trail holds a count and no entity
    assert "ISS-GL-0042" not in repr(reg.audit_events()) and "INS-GL-0003" not in repr(reg.audit_events())

    # the next resolve lists the entities and tells that the build is older than the list
    resolved = reg.resolve("risk", "eu-m001").json()
    assert resolved["build"]["build_id"] == build["build_id"]
    assert resolved["standing_restriction_notice"] is True and resolved["restricted_entities"] == TWO
    assert resolved["last_restriction_change_at"] == made["added_at"] == listed()["last_restriction_change_at"]
    # the latest restriction time moves forward with the next change
    time.sleep(1.1)
    second = add([{"class": "ifp:Issuer", "id": "ISS-GL-0077"}]).json()
    assert last_change() > first_change and second["added_at"] > made["added_at"]
    assert listed()["last_restriction_change_at"] == second["added_at"]
    assert [item["restriction_id"] for item in listed()["items"]] == [made["restriction_id"], second["restriction_id"]]
    # a build that goes live after the change carries no notice
    time.sleep(1.1)
    newer = reg.make_live("risk", "eu-m001", reason="new_data")["build"]
    after = reg.resolve("risk", "eu-m001").json()
    assert after["build"]["build_id"] == newer["build_id"] and after["standing_restriction_notice"] is False
    assert len(after["restricted_entities"]) == 3  # the entities are still restricted


def test_after_a_rollback_the_build_made_before_the_restriction_still_carries_the_notice():
    """The rollback gives the old build a new live_at, later than the restriction. The build
    itself was made before the restriction, so the notice is due (the reading of 5.2 that
    keeps the record safe: a build is as old as the moment its tests passed)."""
    first = reg.make_live("risk", "eu-m001")
    old = first["build"]["build_id"]
    time.sleep(1.1)  # the times of the API are whole seconds
    second = reg.make_live("risk", "eu-m001", reason="age")
    assert reg.builder("POST", "/v1/slots/1/release", json={}).status_code == 200
    time.sleep(1.1)
    assert add(ISSUER).status_code == 201
    assert reg.resolve("risk", "eu-m001").json()["standing_restriction_notice"] is True
    time.sleep(1.1)
    assert reg.reserve(old).status_code == 200
    back = reg.publish(old, first["manifest"], rollback=True)
    assert back.status_code == 200, back.text
    resolved = reg.resolve("risk", "eu-m001").json()
    assert resolved["build"]["build_id"] == old
    assert resolved["build"]["live_at"] > resolved["last_restriction_change_at"] > resolved["build"]["published_at"]
    assert resolved["standing_restriction_notice"] is True
    for identity in ("systems-query", "xregion-query", "ask-service"):
        assert reg.resolve("risk", "eu-m001", by=identity).json()["standing_restriction_notice"] is True
    # the rollback did not change when the build was made
    assert resolved["build"]["published_at"] == first["build"]["published_at"]
    assert second["build"]["published_at"] < resolved["last_restriction_change_at"]
    # a build made after the change carries no notice
    time.sleep(1.1)
    reg.make_live("risk", "eu-m001", reason="new_data")
    assert reg.resolve("risk", "eu-m001").json()["standing_restriction_notice"] is False


def test_the_time_of_the_last_restriction_change_cannot_be_set_back_or_emptied():
    """If it could, the standing notice would vanish. Neither the service's role nor the owner
    role can do it; moving it forward is what every change of the list does."""
    reg.make_live("risk", "eu-m001")
    time.sleep(1.1)
    assert add(ISSUER).status_code == 201
    changed = last_change()
    for user in ("registry_app", "registry_owner"):
        for statement in ("UPDATE reg.cell_state SET last_restriction_change_at = NULL",
                          "UPDATE reg.cell_state SET last_restriction_change_at = '2000-01-01T00:00:00Z'",
                          "UPDATE reg.cell_state SET last_restriction_change_at = last_restriction_change_at "
                          "- interval '1 microsecond'"):
            with pytest.raises(Exception) as refused_by:
                reg.sql(statement, user=user)
            assert getattr(refused_by.value, "sqlstate", None) == "23514", (user, statement)
        for statement in ("DELETE FROM reg.cell_state", "TRUNCATE reg.cell_state"):
            if user == "registry_app":
                with pytest.raises(Exception) as refused_by:
                    reg.sql(statement, user=user)
                assert getattr(refused_by.value, "sqlstate", None) == "42501", statement  # no such right
    assert last_change() == changed
    assert reg.resolve("risk", "eu-m001").json()["standing_restriction_notice"] is True


def test_contract_07b_resolve_by_ask_service_never_carries_a_restricted_entity():
    reg.make_live("risk", "eu-m001")
    add(TWO)
    for identity in ("query-api", "systems-query", "xregion-query"):
        assert reg.resolve("risk", "eu-m001", by=identity).json()["restricted_entities"] == TWO
    answer = reg.resolve("risk", "eu-m001", by="ask-service")
    assert answer.status_code == 200 and answer.json()["restricted_entities"] is None
    assert answer.json()["standing_restriction_notice"] is True  # it learns that a notice is due, not for what
    assert "ISS-GL-0042" not in answer.text and "INS-GL-0003" not in answer.text and "rst_" not in answer.text


def test_reg_10_contract_11_every_identity_but_the_query_api_instances_is_refused_the_list():
    """REG-10 with the real keys: every identity that has an assertion key in this cell tries.
    The list holds a restriction, so a leak would show."""
    add(TWO)
    names = reg.identities()
    for expected in ("ask-service", "catalog-api", "llm-gateway", "oversight-service", "projection-builder",
                     "session-service", "portal", "agent-risk-m001", "agent-research-public"):
        assert expected in names
    refused = [name for name in names if name not in reg.QUERY_INSTANCES]
    assert len(refused) >= 20
    for identity in refused:
        for params in (None, {"state": "active"}, {"state": "all"}):
            answer = reg.call(identity, "GET", "/v1/restrictions", params=params)
            assert (answer.status_code, reg.code(answer)) == (403, "caller_not_allowed"), identity
            assert "ISS-GL-0042" not in answer.text and "rst_" not in answer.text
    events = reg.audit_events("call.refused")
    assert len(events) == 3 * len(refused)
    assert {event["fields"]["caller"] for event in events} == set(refused)
    assert all(event["outcome"] == "refused" and event["reason_code"] == "caller_not_allowed"
               and event["fields"]["path"] == "/v1/restrictions" for event in events)
    no_credential = reg.call(None, "GET", "/v1/restrictions")
    assert (no_credential.status_code, reg.code(no_credential)) == (401, "assertion_missing")


def test_reg_11_the_query_api_instances_read_the_list_with_the_time_of_the_latest_restriction():
    first = add(ISSUER).json()
    time.sleep(1.1)
    second = add([{"class": "ifp:Client", "id": "CLI-EU-0007"}], reason="client_instruction").json()
    for identity in reg.QUERY_INSTANCES:
        answer = listed(identity)
        assert [item["restriction_id"] for item in answer["items"]] == [first["restriction_id"],
                                                                        second["restriction_id"]]
        assert answer["last_restriction_change_at"] == second["added_at"] and answer["next_cursor"] is None
    assert remove(first["restriction_id"]).status_code == 200
    assert [item["restriction_id"] for item in listed("query-api")["items"]] == [second["restriction_id"]]
    everything = listed("steward-query", "all")
    assert [(item["restriction_id"], item["removed_at"] is not None) for item in everything["items"]] == \
        [(first["restriction_id"], True), (second["restriction_id"], False)]
    for identity in ("query-api", "systems-query", "xregion-query"):
        answer = reg.call(identity, "GET", "/v1/restrictions", params={"state": "all"})
        assert (answer.status_code, reg.code(answer)) == (403, "caller_not_allowed")


def _bad_approvals():
    at = int(time.time())
    other = [{"class": "ifp:Issuer", "id": "ISS-GL-0043"}]
    return {
        "no token": None,
        "empty": "",
        "audience audit-service": reg.approval("restriction_add", {"entities": ISSUER}, aud="audit-service"),
        "kind restriction_remove": reg.approval("restriction_remove", {"entities": ISSUER}),
        "other entities than approved": reg.approval("restriction_add", {"entities": other}),
        "more entities than asked": reg.approval("restriction_add", {"entities": ISSUER + other}),
        "one person": reg.approval("restriction_add", {"entities": ISSUER}, approved_by=reg.PERSON_A),
        "no second person": reg.approval("restriction_add", {"entities": ISSUER}, approved_by=...),
        "expired": reg.approval("restriction_add", {"entities": ISSUER}, iat=at - 600, exp=at - 480),
        "of the other cell": reg.approval("restriction_add", {"entities": ISSUER}, cell="us"),
        "another reason": reg.approval("restriction_add", {"entities": ISSUER}, reason_code="correction"),
        "signed by a service": _signed_with("oversight-service", "assertion.key"),
        "a session token of the same key": _session_token(),
    }


def _signed_with(identity, name):
    import jwt

    at = int(time.time())
    apr = "apr_" + "ab" * 16
    claims = {"iss": "session-service", "cell": "eu", "aud": "registry-api", "apr": apr, "jti": apr,
              "kind": "restriction_add", "requested_by": reg.PERSON_A, "approved_by": reg.PERSON_B,
              "target": {"entities": ISSUER}, "reason_code": "inside_information", "iat": at, "exp": at + 120}
    return jwt.encode(claims, reg._private_key(identity, name), algorithm="EdDSA",
                      headers={"typ": "ifp-approval+jwt", "kid": "eu.session-service.session"})


def _session_token():
    """Signed with the real session key, but a session token: not an approval."""
    import jwt

    at = int(time.time())
    claims = {"iss": "session-service", "cell": "eu", "aud": ["registry-api"], "sub": reg.PERSON_A,
              "sid": "ses_" + "1" * 32, "wall_scope": "eu-all", "all_walls": True, "iat": at, "exp": at + 120,
              "kind": "restriction_add", "requested_by": reg.PERSON_A, "approved_by": reg.PERSON_B,
              "target": {"entities": ISSUER}, "reason_code": "inside_information"}
    return jwt.encode(claims, reg._private_key("session-service", "session.key"), algorithm="EdDSA",
                      headers={"typ": "ifp-session+jwt", "kid": "eu.session-service.session"})


def test_contract_14_reg_13_a_restriction_is_not_added_without_a_valid_two_person_approval():
    before = reg.dump()
    for why, token in _bad_approvals().items():
        answer = add(ISSUER, token=token)
        assert (answer.status_code, reg.code(answer)) == (403, "approval_invalid"), why
    by_ask = add(ISSUER, identity="ask-service")  # REG-13: a good approval, the wrong caller
    assert (by_ask.status_code, reg.code(by_ask)) == (403, "caller_not_allowed")
    for identity in ("query-api", "steward-query", "projection-builder", "session-service"):
        answer = add(ISSUER, identity=identity)
        assert (answer.status_code, reg.code(answer)) == (403, "caller_not_allowed")
    assert reg.dump() == before  # no row, and the latest restriction time did not move
    assert reg.audit_events("restriction.added") == []


def test_contract_15_the_same_approval_is_used_once():
    token = reg.approval("restriction_add", {"entities": ISSUER})
    assert add(ISSUER, token=token).status_code == 201
    before = reg.dump()
    again = add(ISSUER, token=token)
    assert (again.status_code, reg.code(again)) == (409, "approval_already_used")
    twin = add(ISSUER, token=token, base=reg.TWIN)  # the other instance knows it too: the use is in the database
    assert (twin.status_code, reg.code(twin)) == (409, "approval_already_used")
    assert reg.dump() == before and len(reg.audit_events("restriction.added")) == 1


def test_reg_14_contract_16_a_restriction_is_removed_with_two_people_and_not_with_one():
    """REG-14. First: removed and audited. Second (one person): refused."""
    reg.make_live("risk", "eu-m001")
    time.sleep(1.1)
    first = add(ISSUER).json()
    second = add(TWO).json()
    added_change = last_change()
    time.sleep(1.1)

    removed = remove(first["restriction_id"])
    assert removed.status_code == 200, removed.text
    answer = removed.json()
    assert answer["removed_at"] is not None
    assert (answer["removed_by"], answer["remove_approved_by"]) == (reg.PERSON_A, reg.PERSON_B)
    events = reg.audit_events("restriction.removed")
    assert len(events) == 1 and events[0]["event_id"] == answer["audit_ref"]
    assert events[0]["ids"] == {"actor": "person:" + reg.PERSON_A}
    assert set(events[0]["fields"]) == {"restriction_id", "approval_id", "requested_by", "approved_by"}
    assert events[0]["fields"]["restriction_id"] == first["restriction_id"]
    assert last_change() > added_change  # a removal is a change of the list too
    assert [item["restriction_id"] for item in listed()["items"]] == [second["restriction_id"]]

    before = reg.dump()
    one_person = remove(second["restriction_id"], token=reg.approval(
        "restriction_remove", {"restriction_id": second["restriction_id"]}, approved_by=reg.PERSON_A))
    assert (one_person.status_code, reg.code(one_person)) == (403, "approval_invalid")
    for why, token in {
        "no token": None,
        "an approval to add": reg.approval("restriction_add", {"entities": TWO}),
        "for another restriction": reg.approval("restriction_remove", {"restriction_id": first["restriction_id"]}),
        "for two restrictions": reg.approval("restriction_remove", {"restriction_id": second["restriction_id"],
                                                                     "and": first["restriction_id"]}),
    }.items():
        answer = remove(second["restriction_id"], token=token)
        assert (answer.status_code, reg.code(answer)) == (403, "approval_invalid"), why
    by_ask = remove(second["restriction_id"], identity="ask-service")
    assert (by_ask.status_code, reg.code(by_ask)) == (403, "caller_not_allowed")
    assert reg.dump() == before and len(reg.audit_events("restriction.removed")) == 1

    # remove again: not in force any more; an unknown one: not found
    again = remove(first["restriction_id"])
    assert (again.status_code, reg.code(again)) == (409, "restriction_not_active")
    unknown = "rst_" + "0" * 32
    missing = remove(unknown)
    assert (missing.status_code, reg.code(missing)) == (404, "not_found")
    assert reg.dump() == before
    # the notice stays true until a newer build is live
    assert reg.resolve("risk", "eu-m001").json()["standing_restriction_notice"] is True
    assert reg.resolve("risk", "eu-m001").json()["restricted_entities"] == TWO
    time.sleep(1.1)
    reg.make_live("risk", "eu-m001", reason="new_data")
    assert reg.resolve("risk", "eu-m001").json()["standing_restriction_notice"] is False


def test_the_approval_that_added_a_restriction_cannot_remove_one():
    token = reg.approval("restriction_add", {"entities": ISSUER})
    made = add(ISSUER, token=token).json()
    claims_reused = reg.approval("restriction_remove", {"restriction_id": made["restriction_id"]},
                                 apr=reg.sql("SELECT add_approval_id FROM reg.restriction")[0]["add_approval_id"])
    answer = remove(made["restriction_id"], token=claims_reused)
    assert (answer.status_code, reg.code(answer)) == (409, "approval_already_used")
    assert listed()["items"][0]["removed_at"] is None


def test_the_same_entity_twice_in_one_call_is_stored_once():
    doubled = ISSUER + ISSUER
    answer = add(doubled, token=reg.approval("restriction_add", {"entities": ISSUER}))
    assert answer.status_code == 201 and answer.json()["entities"] == ISSUER
    assert reg.audit_events("restriction.added")[0]["fields"]["entity_count"] == 1


@pytest.mark.parametrize("statement", [
    "DELETE FROM reg.restriction",
    "UPDATE reg.restriction SET entities = '[{\"class\": \"ifp:Issuer\", \"id\": \"X\"}]'::jsonb",
    "UPDATE reg.restriction SET added_by = 'someone'",
    "UPDATE reg.restriction SET add_approved_by = 'someone'",
    "UPDATE reg.restriction SET removed_at = now(), removed_by = 'a', remove_approved_by = 'a', "
    "remove_approval_id = 'apr_" + "1" * 32 + "'",
    "UPDATE reg.restriction SET removed_at = now()",
    "TRUNCATE reg.restriction",
    "DELETE FROM reg.build", "DELETE FROM reg.build_request", "DELETE FROM reg.slot", "DELETE FROM reg.cell_state",
    "INSERT INTO reg.restriction (restriction_id, entities, reason_code, added_at, added_by, add_approved_by, "
    "add_approval_id) VALUES ('rst_" + "9" * 32 + "', '[{\"class\": \"ifp:Issuer\", \"id\": \"X\"}]', "
    "'correction', now(), 'one', 'one', 'apr_" + "9" * 32 + "')",
    "ALTER TABLE reg.restriction DISABLE TRIGGER restriction_guard",
    "DROP TABLE reg.restriction",
    "CREATE TABLE reg.other (x int)",
])
def test_the_service_role_itself_cannot_delete_rewrite_or_one_person_remove_a_restriction(statement):
    """Whatever the service's code did: the database refuses these to registry_app."""
    import psycopg

    assert add(ISSUER).status_code == 201
    before = reg.dump()
    with pytest.raises(psycopg.Error):
        reg.sql(statement, user="registry_app")
    assert reg.dump() == before


def test_a_removed_restriction_is_never_changed_again_even_by_the_owner_role():
    import psycopg

    made = add(ISSUER).json()
    assert remove(made["restriction_id"]).status_code == 200
    with pytest.raises(psycopg.Error):
        reg.sql("UPDATE reg.restriction SET removed_at = NULL, removed_by = NULL, remove_approved_by = NULL, "
                "remove_approval_id = NULL")
    assert listed()["items"] == []
