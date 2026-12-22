"""Cases of audit-anchor (see TESTPLAN.md). Source: docs/contracts/api/audit-service.md,
section 9 and test case 34 of its section 10."""

import os
import re
import signal
import subprocess
import sys
import time

import pytest

H1 = "1" * 64
H2 = "2" * 64
H3 = "3" * 64
T1 = "2026-12-21T09:16:00Z"
T2 = "2026-12-21T09:17:00Z"

REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE"]


def file_text(env):
    with open(env["ANCHOR_FILE"], "rb") as handle:
        return handle.read()


# ---------------------------------------------------------------- health and settings


def test_healthz_answers_200(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "audit-anchor", "cell": "eu"}


def test_readyz_reports_the_anchor_file(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"anchor_file": True}}


def test_readyz_is_503_when_the_file_cannot_be_appended_to(client, env):
    os.remove(env["ANCHOR_FILE"]) if os.path.exists(env["ANCHOR_FILE"]) else None
    os.rmdir(os.path.dirname(env["ANCHOR_FILE"]))
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"anchor_file": False}}


def test_the_request_id_is_returned(client):
    made = client.get("/healthz").headers["X-IFP-Request-Id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made)
    given = "0f3b6c1d2e4a49b5a7c8d9e0f1a2b3c4"
    assert client.get("/healthz", headers={"X-IFP-Request-Id": given}).headers["X-IFP-Request-Id"] == given


@pytest.mark.parametrize("name", REQUIRED)
def test_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_anchor_file_has_the_default_of_the_contract(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.delenv("ANCHOR_FILE")
    assert load_settings().anchor_file == "/anchor/anchor.log"


def test_a_missing_setting_stops_the_start_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["IFP_REGION"]
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd="/app", env=broken,
                            capture_output=True, text=True)
    assert result.returncode != 0
    assert "cannot start: missing required setting IFP_REGION" in result.stderr
    assert "Traceback" not in result.stderr


def test_the_image_refuses_another_service_name(env, monkeypatch):
    from app.config import load_settings

    monkeypatch.setenv("IFP_SERVICE", "some-other-service")
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert "IFP_SERVICE" in str(stopped.value)


def test_an_unknown_path_is_404_with_the_standard_error_body(client):
    response = client.get("/v1/anything")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------- appending


def test_an_anchor_is_appended_and_acknowledged_with_its_line(audit, env):
    response = audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    assert response.status_code == 201
    assert response.json() == {"ack": f"100 {H1} {T1}"}
    assert file_text(env) == f"100 {H1} {T1}\n".encode()


def test_the_same_seq_and_hash_again_gives_200_with_the_same_ack_and_appends_nothing(audit, env):
    first = audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    again = audit.post({"seq": 100, "hash": H1, "anchored_at": T2})
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    assert file_text(env).count(b"\n") == 1


def test_case_34_a_lower_seq_is_out_of_order(audit, env):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    response = audit.post({"seq": 99, "hash": H2, "anchored_at": T2})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "anchor_out_of_order"
    assert file_text(env).count(b"\n") == 1


def test_case_34_the_same_seq_with_another_hash_is_a_conflict(audit, env):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    response = audit.post({"seq": 100, "hash": H2, "anchored_at": T1})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "anchor_conflict"
    assert file_text(env) == f"100 {H1} {T1}\n".encode()


def test_case_34_a_caller_other_than_audit_service_is_refused(stranger, audit, env):
    response = stranger.post({"seq": 100, "hash": H1, "anchored_at": T1})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "caller_not_allowed"
    assert stranger.get().status_code == 403
    assert not os.path.exists(env["ANCHOR_FILE"]) or file_text(env) == b""


def test_no_assertion_is_refused_before_the_body_is_looked_at(client, env):
    response = client.post("/v1/anchors", content=b"this is not json")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "assertion_missing"
    assert client.get("/v1/anchors").status_code == 401


def test_a_replayed_assertion_is_refused(audit, client):
    token = audit.assertion("POST", "/v1/anchors")
    body = {"seq": 100, "hash": H1, "anchored_at": T1}
    assert client.post("/v1/anchors", json=body, headers={"X-IFP-Assertion": token}).status_code == 201
    again = client.post("/v1/anchors", json=body, headers={"X-IFP-Assertion": token})
    assert again.status_code == 401
    assert again.json()["error"]["code"] == "assertion_replayed"


def test_an_assertion_for_another_path_or_audience_is_refused(audit, client):
    body = {"seq": 100, "hash": H1, "anchored_at": T1}
    for_get = audit.assertion("GET", "/v1/anchors")
    assert client.post("/v1/anchors", json=body, headers={"X-IFP-Assertion": for_get}).status_code == 401
    for_other = audit.assertion("POST", "/v1/anchors", audience="audit-service")
    response = client.post("/v1/anchors", json=body, headers={"X-IFP-Assertion": for_other})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "assertion_wrong_audience"


@pytest.mark.parametrize("body", [
    {"seq": 0, "hash": H1, "anchored_at": T1},
    {"seq": -1, "hash": H1, "anchored_at": T1},
    {"seq": True, "hash": H1, "anchored_at": T1},
    {"seq": "100", "hash": H1, "anchored_at": T1},
    {"seq": 1.0, "hash": H1, "anchored_at": T1},
    {"seq": 100, "hash": H1.upper().replace("1", "A"), "anchored_at": T1},
    {"seq": 100, "hash": H1[:-1], "anchored_at": T1},
    {"seq": 100, "hash": H1 + "\n999 " + H2, "anchored_at": T1},
    {"seq": 100, "hash": H1, "anchored_at": "2026-12-21 09:16:00"},
    {"seq": 100, "hash": H1, "anchored_at": T1 + "\n101 " + H2 + " " + T1},
    {"seq": 100, "hash": H1},
    {"seq": 100, "hash": H1, "anchored_at": T1, "extra": 1},
    [100, H1, T1],
    b"{not json",
    b"x" * 5000,
])
def test_a_malformed_anchor_is_422_and_nothing_is_written(audit, env, body):
    response = audit.post(body)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"
    assert not os.path.exists(env["ANCHOR_FILE"]) or file_text(env) == b""


# ---------------------------------------------------------------- reading


def test_the_lines_are_listed_from_a_seq_on_with_a_limit(audit):
    for seq, digest in ((100, H1), (200, H2), (300, H3)):
        assert audit.post({"seq": seq, "hash": digest, "anchored_at": T1}).status_code == 201
    everything = audit.get().json()
    assert everything == {"items": [{"seq": 100, "hash": H1, "anchored_at": T1},
                                    {"seq": 200, "hash": H2, "anchored_at": T1},
                                    {"seq": 300, "hash": H3, "anchored_at": T1}], "next_cursor": None}
    assert [item["seq"] for item in audit.get({"from_seq": 200}).json()["items"]] == [200, 300]
    page = audit.get({"limit": 2}).json()
    assert [item["seq"] for item in page["items"]] == [100, 200]
    assert page["next_cursor"] == "300"
    rest = audit.get({"from_seq": page["next_cursor"], "limit": 2}).json()
    assert [item["seq"] for item in rest["items"]] == [300] and rest["next_cursor"] is None


def test_an_empty_or_missing_file_lists_nothing(audit):
    assert audit.get().json() == {"items": [], "next_cursor": None}


@pytest.mark.parametrize("params", [{"from_seq": "0"}, {"from_seq": "x"}, {"limit": "0"}, {"limit": "1001"},
                                    {"other": "1"}, {"from_seq": "-5"}])
def test_wrong_query_parameters_are_422(audit, params):
    assert audit.get(params).status_code == 422


# ---------------------------------------------------------------- the file is never rewritten


def test_the_file_is_only_ever_appended_to(audit, env):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    before = file_text(env)
    audit.post({"seq": 200, "hash": H2, "anchored_at": T2})
    audit.post({"seq": 150, "hash": H3, "anchored_at": T2})   # refused
    audit.post({"seq": 200, "hash": H3, "anchored_at": T2})   # refused
    after = file_text(env)
    assert after.startswith(before)
    assert after == before + f"200 {H2} {T2}\n".encode()


def test_the_module_opens_the_file_for_appending_only():
    """No call in the code can truncate or rewrite: the only writing open uses O_APPEND."""
    import app.anchorlog as module

    with open(module.__file__, encoding="utf-8") as handle:
        source = handle.read()
    assert source.count("os.O_WRONLY | os.O_APPEND | os.O_CREAT") == 2
    for word in ("O_TRUNC", "truncate(", '"w"', '"wb"', '"r+', "os.remove", "os.unlink", "os.rename", "os.replace"):
        assert word not in source


def test_what_is_answered_is_what_the_file_holds_also_after_it_was_cut_behind_its_back(audit, env):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    audit.post({"seq": 200, "hash": H2, "anchored_at": T2})
    with open(env["ANCHOR_FILE"], "rb") as handle:
        first_line = handle.readline()
    with open(env["ANCHOR_FILE"], "wb") as handle:   # the test cuts the file, not the service
        handle.write(first_line)
    assert [item["seq"] for item in audit.get().json()["items"]] == [100]
    assert audit.post({"seq": 150, "hash": H3, "anchored_at": T2}).status_code == 201


def test_a_torn_last_line_is_never_returned_and_the_next_line_starts_on_its_own_line(audit, env):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    with open(env["ANCHOR_FILE"], "ab") as handle:
        handle.write(f"200 {H2[:20]}".encode())   # a write that stopped half way
    assert [item["seq"] for item in audit.get().json()["items"]] == [100]
    response = audit.post({"seq": 200, "hash": H2, "anchored_at": T2})
    assert response.status_code == 201
    assert file_text(env).endswith(f"\n200 {H2} {T2}\n".encode())
    assert [item["seq"] for item in audit.get().json()["items"]] == [100, 200]


def test_a_changed_line_is_not_a_line(audit, env):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    with open(env["ANCHOR_FILE"], "ab") as handle:
        handle.write(b"200 not-a-hash " + T1.encode() + b"\n")
    assert [item["seq"] for item in audit.get().json()["items"]] == [100]


def test_a_long_file_is_read_from_its_end(audit, env):
    with open(env["ANCHOR_FILE"], "ab") as handle:
        for seq in range(1, 201):
            handle.write(f"{seq} {H1} {T1}\n".encode())
    assert audit.post({"seq": 200, "hash": H1, "anchored_at": T2}).status_code == 200
    assert audit.post({"seq": 199, "hash": H1, "anchored_at": T2}).status_code == 409
    assert audit.post({"seq": 201, "hash": H2, "anchored_at": T2}).status_code == 201
    page = audit.get({"from_seq": 199}).json()
    assert [item["seq"] for item in page["items"]] == [199, 200, 201]


def test_a_line_longer_than_a_line_can_be_is_one_bad_line_and_is_never_held_whole(audit, env):
    from app.anchorlog import AnchorLog

    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    with open(env["ANCHOR_FILE"], "ab") as handle:
        # 300,000 bytes without a line end, ending in what would be a line on its own
        handle.write(b"x" * 300_000 + f"150 {H2} {T1}\n".encode())
        handle.write(f"200 {H3} {T2}\n".encode())
    log = AnchorLog(env["ANCHOR_FILE"])
    assert log.summary() == (2, 1, 200)
    assert [item["seq"] for item in audit.get().json()["items"]] == [100, 200]
    assert audit.post({"seq": 150, "hash": H2, "anchored_at": T1}).status_code == 409  # 200 is the last line


def test_a_listing_stops_reading_at_the_end_of_its_page(audit, env, monkeypatch):
    from app import anchorlog

    with open(env["ANCHOR_FILE"], "ab") as handle:
        for seq in range(1, 1001):
            handle.write(f"{seq} {H1} {T1}\n".encode())
    parsed = []
    real = anchorlog.parse_line
    monkeypatch.setattr(anchorlog, "parse_line", lambda raw: parsed.append(1) or real(raw))
    page = audit.get({"from_seq": 1, "limit": 10}).json()
    assert [item["seq"] for item in page["items"]] == list(range(1, 11)) and page["next_cursor"] == "11"
    # ten lines, the one that says there is more, and the end of the file - not its thousand lines
    assert 11 <= len(parsed) <= 14
    assert audit.get({"from_seq": 995, "limit": 10}).json()["next_cursor"] is None


def test_the_next_page_goes_on_where_the_page_before_stopped(audit, env, monkeypatch):
    from app import anchorlog

    with open(env["ANCHOR_FILE"], "ab") as handle:
        for seq in range(1, 2501):
            handle.write(f"{seq * 2} {H1} {T1}\n".encode())
    parsed = []
    real = anchorlog.parse_line
    monkeypatch.setattr(anchorlog, "parse_line", lambda raw: parsed.append(1) or real(raw))
    seen, cursor, pages = [], 1, 0
    while cursor is not None:
        page = audit.get({"from_seq": cursor, "limit": 1000}).json()
        seen.extend(item["seq"] for item in page["items"])
        cursor = None if page["next_cursor"] is None else int(page["next_cursor"])
        pages += 1
    assert seen == [seq * 2 for seq in range(1, 2501)] and pages == 3
    assert len(parsed) < 2500 + 20  # one pass over the file, not one pass per page


def test_a_remembered_place_is_not_used_when_the_file_no_longer_holds_that_line_there(audit, env):
    with open(env["ANCHOR_FILE"], "ab") as handle:
        for seq in range(1, 21):
            handle.write(f"{seq} {H1} {T1}\n".encode())
    assert audit.get({"from_seq": 1, "limit": 10}).json()["next_cursor"] == "11"
    with open(env["ANCHOR_FILE"], "rb") as handle:
        lines = handle.read().splitlines(keepends=True)
    with open(env["ANCHOR_FILE"], "wb") as handle:   # the test rewrites the file, not the service
        handle.writelines(lines[:3] + [f"11 {H2} {T2}\n".encode()] + lines[3:9] + lines[11:])
    page = audit.get({"from_seq": 11, "limit": 100}).json()
    # the line 11 that was put in front is found: the file was read from its start
    assert [(item["seq"], item["hash"]) for item in page["items"]][:2] == [(11, H2), (12, H1)]


def test_a_listing_after_the_last_line_reads_only_the_end_of_the_file(audit, env, monkeypatch):
    from app import anchorlog

    with open(env["ANCHOR_FILE"], "ab") as handle:
        for seq in range(1, 1001):
            handle.write(f"{seq} {H1} {T1}\n".encode())
    monkeypatch.setattr(anchorlog.AnchorLog, "_each", lambda self: pytest.fail("the whole file was read"))
    assert audit.get({"from_seq": 1001}).json() == {"items": [], "next_cursor": None}


# ---------------------------------------------------------------- logs and stop


def test_no_hash_and_no_body_is_logged(audit, capsys):
    audit.post({"seq": 100, "hash": H1, "anchored_at": T1})
    audit.post({"seq": 100, "hash": H2, "anchored_at": T1})
    out = capsys.readouterr().out
    assert "anchor_appended" in out and "anchor_conflict" in out
    assert H1 not in out and H2 not in out


def test_it_stops_with_exit_code_0_when_asked_to(env, private_keys):
    process = subprocess.Popen([sys.executable, "-m", "ifp_common.serve", "app.main:app", "--port", "18000"],
                               cwd="/app", env=dict(os.environ), stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        line = ""
        while "service.started" not in line and time.monotonic() < deadline and process.poll() is None:
            line = process.stdout.readline()
        assert "service.started" in line, process.stderr.read()
        time.sleep(0.5)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()
