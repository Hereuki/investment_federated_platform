"""The L1 cases of docs/test-plans/job-welcome.md, by their ids (JWL-01 to JWL-07).

JWL-08 to JWL-14 are L4 cases of the running platform: services/welcome/checks/stack_check.sh
(JWL-08 to JWL-12, JWL-14) and deploy/images/edge/checks/l3.sh (JWL-13, a door stopped before
welcome runs).
"""

import io
import json
import re

import yaml

from app import banner, status, users
from app.__main__ import run
from test_welcome import (  # noqa: F401 (door is a fixture)
    READY, USERNAMES, Door, door, job_env, run_job, settings, show, write_status,
)

# A realm fixture with three people, and the source file and wall scopes it is made from.
THREE = [
    {"username": "ann.analyst", "role": "risk-analyst", "regions": ["EU"], "working_contexts": ["eu-m001", "eu-public"]},
    {"username": "bob.both", "role": "operations", "regions": ["EU", "US"], "working_contexts": ["eu-public", "us-public"]},
    {"username": "nil.nobody", "role": None, "regions": [], "working_contexts": []},
]
SCOPES = {"ifp": {"wall_scopes": {
    "eu-m001": {"label": "Mandate M-EU-001 (EU)"}, "eu-public": {"label": "Public (EU)"},
    "us-public": {"label": "Public (US)"},
}}}


def _three(tmp_path):
    realm = {"realm": "ifp", "users": [
        {"username": p["username"], "enabled": True,
         "credentials": [{"type": "password", "value": "demo-" + p["username"], "temporary": False}],
         "groups": ([f"/roles/{p['role']}"] if p["role"] else []) + [f"/regions/{r}" for r in p["regions"]]}
        for p in THREE
    ]}
    (tmp_path / "users.yaml").write_text(yaml.safe_dump({"users": THREE}), encoding="utf-8")
    (tmp_path / "realm.json").write_text(json.dumps(realm), encoding="utf-8")
    (tmp_path / "data.json").write_text(json.dumps(SCOPES), encoding="utf-8")
    return users.load_users(str(tmp_path / "users.yaml"), str(tmp_path / "data.json"), str(tmp_path / "realm.json"))


def _table(text):
    """The user rows of a banner: (user, password, role, cells, contexts joined)."""
    lines = text.splitlines()
    header = next(i for i, line in enumerate(lines) if line.startswith(" USER "))
    column = lines[header].index("WORKING CONTEXTS")
    rows = []
    for line in lines[header + 1:]:
        if not line.strip():
            break
        if line[1] != " ":
            head = line[:column].split()
            user, password, role, cells = head[0], head[1], head[2], " ".join(head[3:])
            rows.append([user, password, role, cells, line[column:]])
        else:
            rows[-1][4] += " " + line[column:]
    return rows


def test_jwl01_a_realm_fixture_with_three_users_gives_three_lines_with_login_role_cell_and_contexts(tmp_path):
    people = _three(tmp_path)
    text = banner.render(people, [status.CellBuilds("eu", False), status.CellBuilds("us", False)],
                         hosted_route=False, not_ready=[], waited_seconds=1200)
    assert _table(text) == [
        ["ann.analyst", "demo-ann.analyst", "risk-analyst", "EU", "Mandate M-EU-001 (EU); Public (EU)"],
        ["bob.both", "demo-bob.both", "operations", "EU, US", "Public (EU); Public (US)"],
        ["nil.nobody", "demo-nil.nobody", "none", "-", "-"],
    ]


def test_jwl02_the_printed_users_are_the_users_and_passwords_of_the_committed_realm_file(door, tmp_path):
    with open(users.REALM_FILE, encoding="utf-8") as handle:  # the copy of deploy/keycloak/realm-ifp.json
        realm = json.load(handle)
    committed = {u["username"]: next(c["value"] for c in u["credentials"] if c["type"] == "password")
                 for u in realm["users"]}
    printed = {row[0]: row[1] for row in _table(show(door, tmp_path))}
    assert printed == committed
    assert [row[0] for row in _table(show(door, tmp_path))] == USERNAMES


def test_jwl03_one_failed_build_is_named_with_its_reason_and_the_system_is_still_offered(door, tmp_path, capsys):
    eu = ("live", "live", "live", "failed", "live", "live", "live", "live")
    text = show(door, tmp_path, eu=eu)
    # The banner names the failed build (jobs.md 6: "EU 7 of 8 live (failed: risk m002)") ...
    assert " Views built:   EU 7 of 8 live (failed: risk m002)    US 8 of 8 live\n" in text
    # ... and still offers the system: no warning, the addresses and every login.
    assert "WARNING" not in text and " Open:   EU portal   http://localhost:8080\n" in text
    assert len(_table(text)) == 16
    # The reason (the registry's failure code of the status file) is in the log line on stderr.
    logs = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    detail = next(log for log in logs if log["event"] == "banner")["detail"]
    assert detail["failed_builds"] == ["EU risk m002: publish_test_failed"]
    assert detail["eu_live"] == 7 and detail["us_live"] == 8


def test_jwl03_a_code_that_is_not_a_plain_code_is_not_repeated(tmp_path):
    path = tmp_path / "first-builds.json"
    path.write_text(json.dumps({"builds": [
        {"agent": "risk", "scope": "m002", "state": "failed", "failure_code": "x; rm -rf /"},
        {"agent": "risk", "scope": "m001", "state": "failed", "failure_code": None},
    ]}), encoding="utf-8")
    assert status.read_builds("eu", str(path)).failure_reasons == ("risk m002: unknown", "risk m001: unknown")


def test_jwl04_the_hosted_route_says_configured_or_not_configured_and_never_a_key(door, tmp_path):
    assert "hosted model: not configured (set ANTHROPIC_API_KEY)" in show(door, tmp_path)
    assert "hosted model: configured\n" in show(door, tmp_path, welcome_hosted_route="on")
    # Compose passes "on" only (${ANTHROPIC_API_KEY:+on}); a key given instead is refused unread.
    result = run_job(job_env(door, WELCOME_HOSTED_ROUTE="sk-ant-api03-not-a-real-key", ANTHROPIC_API_KEY="sk-ant-x"))
    assert result.returncode == 1
    assert "sk-ant" not in result.stdout + result.stderr
    result = run_job(job_env(door, WELCOME_HOSTED_ROUTE="on", ANTHROPIC_API_KEY="sk-ant-api03-secret-value"))
    assert result.returncode == 0 and "hosted model: configured" in result.stdout
    assert "sk-ant" not in result.stdout + result.stderr


def test_jwl05_the_local_route_says_stub_or_local_model(door, tmp_path):
    default = show(door, tmp_path)
    assert " Model routes:  local model: ready    hosted model: not configured (set ANTHROPIC_API_KEY)\n" in default
    stub = show(door, tmp_path, welcome_local_route="stub")
    # Too long for one line with the stub's text: the hosted route moves under the column.
    assert " Model routes:  local model: stub (IFP_LOCAL_ROUTE=stub)\n" in stub
    assert "\n                hosted model: not configured (set ANTHROPIC_API_KEY)\n" in stub
    assert "local model: ready" not in stub
    cold = Door({"/eu": (200, READY), "/us": (200, {"status": "ready", "checks": {"local_model": False}}),
                 "/signin": 200})
    try:
        text = show(cold, tmp_path, welcome_local_route="stub", welcome_probe_eu=cold.base + "/eu",
                    welcome_probe_us=cold.base + "/us", welcome_probe_signin=cold.base + "/signin")
    finally:
        cold.close()
    assert "local model: stub, not ready (US)" in text
    # As a process: the Compose value is read; any other value stops the job before a banner.
    assert "local model: stub (IFP_LOCAL_ROUTE=stub)" in run_job(job_env(door, WELCOME_LOCAL_ROUTE="stub")).stdout
    assert "local model: ready" in run_job(job_env(door, WELCOME_LOCAL_ROUTE="llama")).stdout
    wrong = run_job(job_env(door, WELCOME_LOCAL_ROUTE="hosted"))
    assert wrong.returncode == 1 and "WELCOME_LOCAL_ROUTE" in wrong.stderr and wrong.stdout == ""


SECRET_SHAPES = [
    (re.compile(r"-----BEGIN"), "key material"),
    (re.compile(r"\bsk-ant", re.I), "an API key"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\."), "a signed token"),
    (re.compile(r"secret", re.I), "a secret"),
    (re.compile(r"postgres(ql)?://|password=", re.I), "a database address or password"),
    (re.compile(r"(?<![\w:])/(app|status|run|etc|home|tmp|opt|var|root|Users)/"), "a path inside a container or host"),
    (re.compile(r"[A-Za-z]:\\\\"), "a Windows path"),
]


def test_jwl06_the_output_holds_no_database_password_key_material_or_host_path(door, tmp_path):
    texts = [show(door, tmp_path), show(door, tmp_path, eu=("failed",) * 8, us=("pending",) * 8,
                                       welcome_hosted_route="on", welcome_local_route="stub")]
    result = run_job(job_env(door))
    texts += [result.stdout, result.stderr]
    for text in texts:
        for pattern, what in SECRET_SHAPES:
            assert not pattern.search(text), f"the output holds {what}: {pattern.search(text).group(0)}"
    # The only passwords are the demo logins: "demo-<user name>" in the table.
    passwords = [row[1] for row in _table(texts[0])]
    assert passwords == ["demo-" + name for name in USERNAMES]
    assert "demo-" not in result.stderr


def test_jwl07_plain_sentences_the_demo_warning_and_a_normal_console_width(door, tmp_path):
    for text in (show(door, tmp_path), show(door, tmp_path, eu=("failed",) * 8, us=("failed",) * 8,
                                             welcome_local_route="stub", welcome_hosted_route="on")):
        lines = text.splitlines()
        assert max(len(line) for line in lines) <= 100
        assert text.isascii() and "\x1b" not in text and "\t" not in text and "\r" not in text
        assert lines[1] == " Investment federated platform - DEMO. Synthetic data only. These are demo logins."
        assert " Passwords are fixed demo values. Do not put real data into this system." in lines
        assert lines[0] == lines[2] == lines[-1] == "=" * 90


def test_jwl07_the_banner_is_written_once_to_stdout(door, tmp_path):
    class Count(io.StringIO):
        writes = 0

        def write(self, text):
            Count.writes += 1
            return super().write(text)

    out = Count()
    files = {"eu": write_status(tmp_path, "eu", ("live",) * 8), "us": write_status(tmp_path, "us", ("live",) * 8)}
    assert run(settings(door), status_files=files, out=out) == 0
    assert Count.writes == 1
