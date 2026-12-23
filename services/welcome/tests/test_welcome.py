"""Cases of welcome. The numbers in the test names are the case numbers of TESTPLAN.md.

The doors in these tests are small servers on 127.0.0.1. No test uses the internet.
"""

import http.server
import io
import json
import os
import subprocess
import sys
import threading
import time

import pytest

from app import banner, probe, status, users
from app.__main__ import Settings, run

# The sixteen demo users of docs/contracts/demo-world.md, section 4, in that order.
USERNAMES = [
    "rita.research", "ravi.research", "rob.risk", "clara.client", "chen.client", "tom.trader",
    "olga.ops", "stella.steward", "carl.compliance", "cora.compliance", "nina.none",
    "uma.research", "ulf.risk", "una.client", "tess.trader", "gina.global",
]


# The readiness answer of a portal (docs/contracts/api/portal.md, 7.1).
READY = {"status": "ready", "checks": {"portal_db": True, "keycloak": True, "ask_service": True, "local_model": True}}
NO_MODEL = {"status": "ready", "checks": {"portal_db": True, "keycloak": True, "ask_service": True, "local_model": False}}


class Door:
    """A tiny HTTP server. `answers` maps a path to a status code, or to (status, JSON body);
    anything else is 404."""

    def __init__(self, answers):
        self.answers = dict(answers)
        self.requests = []
        door = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                door.requests.append(self.path)
                code = door.answers.get(self.path, 404)
                if callable(code):
                    code = code()
                body = b"{}"
                if isinstance(code, tuple):
                    code, body = code[0], json.dumps(code[1]).encode()
                self.send_response(code)
                if code in (301, 302):
                    self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def door():
    opened = Door({"/api/readyz": (200, READY), "/realms/ifp/.well-known/openid-configuration": 200,
                   "/elsewhere": 200})
    yield opened
    opened.close()


def settings(door, **changes):
    values = {
        "ifp_cell": "global", "ifp_region": "GLOBAL", "ifp_service": "welcome",
        "welcome_probe_eu": door.base + "/api/readyz",
        "welcome_probe_us": door.base + "/api/readyz",
        "welcome_probe_signin": door.base + "/realms/ifp/.well-known/openid-configuration",
        "welcome_timeout_seconds": 5,
        "welcome_hosted_route": "",
    }
    values.update(changes)
    return Settings(**values)


def write_status(tmp_path, cell, states):
    names = [("research", "public"), ("research", "rl01"), ("risk", "m001"), ("risk", "m002"),
             ("client", "m001"), ("client", "m002"), ("trading", "m001"), ("ops", "public")]
    builds = [
        {"agent": agent, "projection": agent, "scope": scope, "wall_scope": f"{cell}-{scope}", "state": state,
         "failure_code": "publish_test_failed" if state == "failed" else None}
        for (agent, scope), state in zip(names, states)
    ]
    summary = {"total": len(builds), **{state: list(states).count(state) for state in ("live", "failed", "pending")}}
    folder = tmp_path / cell
    folder.mkdir(exist_ok=True)
    path = folder / "first-builds.json"
    path.write_text(json.dumps({
        "version": 1, "cell": cell, "started_at": "2026-12-21T08:20:04Z", "finished_at": "2026-12-21T08:23:41Z",
        "complete": True, "timed_out": False, "builds": builds, "summary": summary,
    }))
    return str(path)


def show(door, tmp_path, eu=("live",) * 8, us=("live",) * 8, **changes):
    files = {"eu": write_status(tmp_path, "eu", eu), "us": write_status(tmp_path, "us", us)}
    out = io.StringIO()
    wait = {"sleep": lambda seconds: time.sleep(0.01)}
    if "now" in changes:  # a clock for the wait, not a setting
        wait["now"] = changes.pop("now")
    assert run(settings(door, **changes), status_files=files, out=out, **wait) == 0
    return out.getvalue()


def run_job(env):
    environment = {"PATH": os.environ["PATH"], "HOME": "/tmp"}
    environment.update(env)
    return subprocess.run([sys.executable, "-m", "app"], cwd="/app", env=environment, capture_output=True, text=True)


def job_env(door, **changes):
    values = {
        "IFP_CELL": "global", "IFP_REGION": "GLOBAL", "IFP_SERVICE": "welcome",
        "WELCOME_PROBE_EU": door.base + "/api/readyz",
        "WELCOME_PROBE_US": door.base + "/api/readyz",
        "WELCOME_PROBE_SIGNIN": door.base + "/realms/ifp/.well-known/openid-configuration",
        "WELCOME_TIMEOUT_SECONDS": "5",
        "WELCOME_HOSTED_ROUTE": "",
    }
    values.update(changes)
    return values


# ---- what it must do

def test_01_the_users_file_in_the_image_has_the_sixteen_demo_users_in_order():
    people = users.load_users()
    assert [user.username for user in people] == USERNAMES
    for user in people:
        assert user.password == "demo-" + user.username


def test_02_the_banner_shows_the_five_addresses(door, tmp_path):
    text = show(door, tmp_path)
    for address in ("http://localhost:8080", "http://localhost:8081", "http://localhost:8082",
                    "http://localhost:8090", "http://localhost:8091"):
        assert address in text
    assert " Open:   EU portal   http://localhost:8080\n" in text
    assert "         Sign-in     http://localhost:8082   (you are sent there automatically)\n" in text
    assert " Other internal systems:  EU http://localhost:8090   US http://localhost:8091\n" in text


def test_03_the_banner_lists_every_user_with_password_role_cells_and_contexts(door, tmp_path):
    text = show(door, tmp_path)
    lines = text.splitlines()
    header = next(line for line in lines if line.startswith(" USER"))
    assert header.split() == ["USER", "PASSWORD", "ROLE", "CELLS", "WORKING", "CONTEXTS"]
    table = lines[lines.index(header) + 1:]
    rows = [line for line in table if line.startswith(" ") and len(line) > 1 and line[1] != " "]
    assert [row.split()[0] for row in rows[:16]] == USERNAMES
    for row in rows[:16]:
        name = row.split()[0]
        assert row.split()[1] == "demo-" + name
    rita = next(line for line in lines if line.startswith(" rita.research"))
    assert rita.split()[2] == "research-analyst" and rita.split()[3] == "EU"
    assert "Public (EU);" in rita
    assert "Restricted list RL-EU-01 (EU)" in text
    olga = next(line for line in lines if line.startswith(" olga.ops"))
    assert "EU, US" in olga and "Public (EU); Public (US)" in olga
    nina = next(line for line in lines if line.startswith(" nina.none"))
    assert nina.split()[2:] == ["none", "-", "-"]


def test_04_the_banner_says_these_are_demo_credentials(door, tmp_path):
    text = show(door, tmp_path)
    assert "DEMO. Synthetic data only. These are demo logins." in text
    assert " Passwords are fixed demo values. Do not put real data into this system.\n" in text
    assert 'To stop: Ctrl+C, then "docker compose down". To reset everything: "docker compose down -v".' in text


def test_05_no_line_is_longer_than_100_characters_and_the_text_is_plain(door, tmp_path):
    for kwargs in (
        {},
        {"eu": ("failed",) * 8, "us": ("failed",) * 8},
        {"eu": ("pending",) * 8, "us": ("pending",) * 8, "welcome_hosted_route": "on"},
        {"eu": ("failed",) * 4 + ("pending",) * 4, "welcome_probe_eu": "http://127.0.0.1:9/api/readyz",
         "welcome_timeout_seconds": 0},
    ):
        text = show(door, tmp_path, **kwargs)
        assert max(len(line) for line in text.splitlines()) <= 100
        assert text.isascii() and "\r" not in text and "\t" not in text
        assert not any(line != line.rstrip() for line in text.splitlines())


def test_06_a_long_list_of_contexts_continues_on_the_next_line_under_its_column(door, tmp_path):
    lines = show(door, tmp_path).splitlines()
    header = next(line for line in lines if line.startswith(" USER"))
    column = header.index("WORKING CONTEXTS")
    index = next(i for i, line in enumerate(lines) if line.startswith(" rob.risk"))
    assert lines[index][column:] == "Mandate M-EU-001 (EU);"
    assert lines[index + 1] == " " * column + "Mandate M-EU-002 (EU);"
    assert lines[index + 2] == " " * column + "Public (EU)"


def test_07_all_views_live(door, tmp_path):
    assert " Views built:   EU 8 of 8 live    US 8 of 8 live\n" in show(door, tmp_path)


def test_08_a_failed_view_is_named(door, tmp_path):
    eu = ("live", "live", "live", "failed", "live", "live", "live", "live")
    text = show(door, tmp_path, eu=eu)
    assert " Views built:   EU 7 of 8 live (failed: risk m002)    US 8 of 8 live\n" in text


def test_09_views_that_are_still_building_are_named(door, tmp_path):
    eu = ("live",) * 6 + ("pending", "failed")
    text = show(door, tmp_path, eu=eu)
    assert (
        " Views built:   EU 6 of 8 live (failed: ops public) (still building: trading m001)    US 8 of 8 live\n"
    ) in text


def test_10_the_hosted_route_follows_the_setting_and_no_key_is_needed(door, tmp_path):
    assert "hosted model: not configured (set ANTHROPIC_API_KEY)" in show(door, tmp_path)
    assert "hosted model: configured\n" in show(door, tmp_path, welcome_hosted_route="on")
    assert (
        " Model routes:  local model: ready    hosted model: not configured (set ANTHROPIC_API_KEY)\n"
    ) in show(door, tmp_path)


def test_14_the_local_model_line_follows_the_check_of_each_portal(tmp_path):
    cold = Door({"/eu": (200, NO_MODEL), "/us": (200, READY), "/signin": 200})
    try:
        text = show(cold, tmp_path, welcome_probe_eu=cold.base + "/eu", welcome_probe_us=cold.base + "/us",
                    welcome_probe_signin=cold.base + "/signin")
        assert " Model routes:  local model: not ready (EU)    hosted model: not configured" in text
        cold.answers["/us"] = (503, {"status": "not_ready", "checks": {"portal_db": False, "local_model": False}})
        text = show(cold, tmp_path, welcome_probe_eu=cold.base + "/eu", welcome_probe_us=cold.base + "/us",
                    welcome_probe_signin=cold.base + "/signin", welcome_timeout_seconds=0)
        # Too long for one line: the hosted route moves under the column.
        assert " Model routes:  local model: not ready (EU, US)\n" in text
        assert "\n                hosted model: not configured (set ANTHROPIC_API_KEY)\n" in text
        cold.answers["/us"] = (503, {"status": "not_ready", "checks": {"portal_db": False, "local_model": True}})
        text = show(cold, tmp_path, welcome_probe_eu=cold.base + "/eu", welcome_probe_us=cold.base + "/us",
                    welcome_probe_signin=cold.base + "/signin", welcome_timeout_seconds=0)
        assert "local model: not ready (EU) " in text  # the body of a 503 answer is read as well
    finally:
        cold.close()


def test_15_the_banner_for_a_complete_start_is_the_text_of_the_contract(door, tmp_path):
    text = show(door, tmp_path)
    head = text.split(" USER ")[0]
    assert head == (
        "==========================================================================================\n"
        " Investment federated platform - DEMO. Synthetic data only. These are demo logins.\n"
        "==========================================================================================\n"
        " Open:   EU portal   http://localhost:8080\n"
        "         US portal   http://localhost:8081\n"
        "         Sign-in     http://localhost:8082   (you are sent there automatically)\n"
        " Other internal systems:  EU http://localhost:8090   US http://localhost:8091\n"
        "\n"
        " Model routes:  local model: ready    hosted model: not configured (set ANTHROPIC_API_KEY)\n"
        "\n"
        " Views built:   EU 8 of 8 live    US 8 of 8 live\n"
        "\n"
    )
    # The table: the columns of the contract. Each is as wide as its longest value plus two
    # spaces, so that the longest label still fits in 100 characters; the contract's own
    # example row (114 characters) does not.
    def row(*cells):
        return " " + "".join(cell.ljust(width) for cell, width in zip(cells, (17, 22, 20, 8))) + cells[4] + "\n"

    assert (
        row("USER", "PASSWORD", "ROLE", "CELLS", "WORKING CONTEXTS")
        + row("rita.research", "demo-rita.research", "research-analyst", "EU", "Public (EU);")
        + " " * 68 + "Restricted list RL-EU-01 (EU)\n"
    ) in text
    assert text.endswith(
        "\n"
        " Passwords are fixed demo values. Do not put real data into this system.\n"
        ' To stop: Ctrl+C, then "docker compose down". To reset everything: "docker compose down -v".\n'
        "==========================================================================================\n"
    )


def test_11_it_waits_until_a_late_door_answers(tmp_path):
    calls = []

    def late():
        calls.append(1)
        return 200 if len(calls) >= 3 else 503

    slow = Door({"/api/readyz": late, "/realms/ifp/.well-known/openid-configuration": (200, READY)})
    try:
        text = show(slow, tmp_path, welcome_probe_us=slow.base + "/realms/ifp/.well-known/openid-configuration")
    finally:
        slow.close()
    assert "WARNING" not in text
    assert len(calls) == 3
    assert slow.requests.count("/realms/ifp/.well-known/openid-configuration") == 2  # asked once each, then left alone


def test_12_the_job_as_a_process_prints_the_banner_and_exits_0(door):
    result = run_job(job_env(door))
    assert result.returncode == 0, result.stderr
    assert "These are demo logins." in result.stdout
    assert "demo-rita.research" in result.stdout
    # Nothing is mounted at /status in the build: the reader says so and goes on.
    assert " Views built:   EU unknown    US unknown\n" in result.stdout
    # stdout holds the banner and nothing else; the log lines are on stderr.
    assert result.stdout.startswith("=" * 90 + "\n") and result.stdout.endswith("=" * 90 + "\n")
    assert "{" not in result.stdout
    logs = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert [log["event"] for log in logs] == ["waiting", "banner"]
    assert "demo-" not in json.dumps(logs)  # logins are printed for people, not written to the log lines


def test_16_every_setting_has_the_default_of_the_contract():
    made = Settings(ifp_cell="global", ifp_region="GLOBAL", ifp_service="welcome")
    assert made.welcome_probe_eu == "http://edge:8080/api/readyz"
    assert made.welcome_probe_us == "http://edge:8081/api/readyz"
    assert made.welcome_probe_signin == "http://edge:8082/realms/ifp/.well-known/openid-configuration"
    assert (made.welcome_timeout_seconds, made.welcome_poll_seconds, made.welcome_hosted_route) == (1200, 5, "")
    assert made.welcome_local_route == "llama"


def test_13_the_real_status_file_layout_of_first_builds_is_understood(tmp_path):
    path = write_status(tmp_path, "eu", ("live",) * 6 + ("failed", "pending"))
    builds = status.read_builds("eu", path)
    assert (builds.known, builds.total, builds.live, builds.failed, builds.pending) == (
        True, 8, 6, ("trading m001",), ("ops public",))


# ---- what it must refuse

def test_20_a_door_that_never_answers_gives_the_warning_first_and_the_banner_still(door, tmp_path):
    text = show(door, tmp_path, welcome_probe_us="http://127.0.0.1:9/api/readyz", welcome_timeout_seconds=60,
                now=iter([0, 0, 61, 61, 61]).__next__)
    lines = text.splitlines()
    assert lines[0] == "WARNING: not ready after 1 minute: US portal" and lines[1] == "=" * 90
    assert "local model: not ready (US)" in text  # no answer from that portal
    assert "demo-rita.research" in text and lines[-1] == "=" * 90


def test_21_the_warning_names_every_door_and_says_20_minutes_for_1200_seconds():
    text = banner.render(
        users.load_users(), [status.CellBuilds("eu", False), status.CellBuilds("us", False)],
        hosted_route=False, not_ready=["EU portal", "US portal", "Sign-in"], waited_seconds=1200,
    )
    assert text.splitlines()[0] == "WARNING: not ready after 20 minutes: EU portal, US portal, Sign-in"


@pytest.mark.parametrize("code", [500, 503, 404, 302, 204])
def test_22_only_http_200_counts_as_ready(code):
    other = Door({"/api/readyz": code, "/elsewhere": 200})
    try:
        assert probe.ask(other.base + "/api/readyz").passed is False
        assert "/elsewhere" not in other.requests  # a redirect is not followed
    finally:
        other.close()


def test_23_the_time_limit_is_kept(door):
    started = time.monotonic()
    waiting, answers = probe.wait_for_doors(
        {"EU portal": "http://127.0.0.1:9/x", "Sign-in": door.base + "/api/readyz"}, 2, sleep=lambda s: time.sleep(0.2)
    )
    assert waiting == ["EU portal"] and answers == {"EU portal": None, "Sign-in": READY}
    assert time.monotonic() - started < 6


def test_24_a_limit_of_0_seconds_still_tries_each_door_once(door):
    assert probe.wait_for_doors({"EU portal": door.base + "/api/readyz"}, 0)[0] == []
    assert probe.wait_for_doors({"EU portal": "http://127.0.0.1:9/x"}, 0)[0] == ["EU portal"]


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "{half",
        "[]",
        '{"builds": "all"}',
        '{"builds": [{"agent": "risk"}]}',
        '{"builds": [{"agent": "risk", "scope": "m001; rm -rf", "state": "failed"}]}',
        '{"builds": [{"agent": "<b>risk</b>", "scope": "m001", "state": "failed"}]}',
        '{"builds": [{"agent": "risk", "scope": "m001", "state": "not_built"}]}',
        '{"builds": [' + ",".join(['{"agent": "risk", "scope": "m001", "state": "live"}'] * 2000) + "]}",
    ],
)
def test_25_an_odd_or_missing_status_file_gives_unknown(tmp_path, content):
    path = tmp_path / "first-builds.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert status.read_builds("eu", str(path)).known is False
    text = banner.render(users.load_users(), [status.read_builds("eu", str(path)), status.CellBuilds("us", False)],
                         hosted_route=False, not_ready=[], waited_seconds=5)
    assert " Views built:   EU unknown    US unknown\n" in text and "rm -rf" not in text and "<b>" not in text


def test_26_many_failed_views_do_not_make_a_line_too_long(door, tmp_path):
    text = show(door, tmp_path, eu=("failed",) * 8, us=("failed",) * 8)
    assert (
        " Views built:   EU 0 of 8 live (failed: research public, research rl01, risk m001, risk m002,\n"
        "                   client m001, client m002, trading m001, ops public)\n"
        "                US 0 of 8 live (failed: research public, research rl01, risk m001, risk m002,\n"
        "                   client m001, client m002, trading m001, ops public)\n"
    ) in text


def test_27_a_broken_users_file_is_refused(tmp_path):
    for content in ("users: []\n", "users:\n  - first_name: a\n", "- just\n- a list\n",
                    "wall_scopes: []\nusers:\n  - {username: a, working_contexts: [nowhere]}\n",
                    "users:\n  - {username: a}\n  - {username: a}\n"):
        path = tmp_path / "users.yaml"
        path.write_text(content, encoding="utf-8")
        with pytest.raises(users.UsersFileError):
            users.load_users(str(path))


def test_33_the_labels_of_the_working_contexts_come_from_the_policy_wall_scopes(tmp_path):
    scopes = tmp_path / "wall_scopes.yaml"
    with open(users.SCOPES_FILE, encoding="utf-8") as handle:
        text = handle.read()
    scopes.write_text(text.replace('"Public (EU)"', '"Open data (EU)"'), encoding="utf-8")
    people = users.load_users(users.USERS_FILE, str(scopes))
    rita = next(user for user in people if user.username == "rita.research")
    assert rita.contexts == ("Open data (EU)", "Restricted list RL-EU-01 (EU)")


def test_34_every_working_context_of_the_users_file_is_a_wall_scope_of_the_policy():
    labels = users.load_labels()
    assert {"eu-public", "eu-m001", "eu-m002", "eu-rl01", "eu-all"} <= set(labels)
    assert labels["eu-m001"] == "Mandate M-EU-001 (EU)"
    for user in users.load_users():
        assert all(label in labels.values() for label in user.contexts)


def test_36_the_rendered_policy_data_gives_the_same_labels(tmp_path):
    # generated/policy/data.json holds the scopes as a map under "ifp" (generated-layout.md, 7.8).
    labels = users.load_labels()
    data = {"ifp": {"wall_scopes": {sid: {"label": label, "cell": sid[:2]} for sid, label in labels.items()},
                    "walls": {}}}
    path = tmp_path / "data.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert users.load_labels(str(path)) == labels
    path.write_text('{"ifp": {}}', encoding="utf-8")
    with pytest.raises(users.UsersFileError):
        users.load_labels(str(path))


def test_35_a_missing_or_broken_wall_scopes_file_is_refused(tmp_path):
    with pytest.raises(users.UsersFileError):
        users.load_users(users.USERS_FILE, str(tmp_path / "missing.yaml"))
    for content in ("scopes: []\n", "scopes:\n  - {id: eu-public}\n", "- a\n"):
        path = tmp_path / "scopes.yaml"
        path.write_text(content, encoding="utf-8")
        with pytest.raises(users.UsersFileError):
            users.load_users(users.USERS_FILE, str(path))


@pytest.mark.parametrize(
    "change, word",
    [
        ({"WELCOME_PROBE_SIGNIN": "ftp://edge/"}, "WELCOME_PROBE_SIGNIN"),
        ({"WELCOME_POLL_SECONDS": "0"}, "WELCOME_POLL_SECONDS"),
        ({"WELCOME_PROBE_EU": "file:///etc/passwd"}, "WELCOME_PROBE_EU"),
        ({"WELCOME_PROBE_EU": "https://example.org/"}, "WELCOME_PROBE_EU"),
        ({"WELCOME_TIMEOUT_SECONDS": "soon"}, "WELCOME_TIMEOUT_SECONDS"),
        ({"WELCOME_TIMEOUT_SECONDS": "-1"}, "WELCOME_TIMEOUT_SECONDS"),
        ({"WELCOME_HOSTED_ROUTE": "sk-not-a-real-key"}, "WELCOME_HOSTED_ROUTE"),
        ({"IFP_SERVICE": "preflight"}, "IFP_SERVICE"),
    ],
)
def test_28_wrong_settings_stop_the_job_and_never_print_a_value(door, change, word):
    result = run_job(job_env(door, **change))
    assert result.returncode == 1
    assert word in result.stderr and "cannot start" in result.stderr
    assert "sk-not-a-real-key" not in result.stderr + result.stdout
    assert "demo-rita.research" not in result.stdout


def test_29_the_job_needs_no_key_and_reads_none():
    source = ""
    for name in os.listdir("/app/app"):
        if name.endswith(".py"):
            source += open(os.path.join("/app/app", name), encoding="utf-8").read()
    assert "os.environ" not in source  # settings come through the settings class only
    assert source.count("ANTHROPIC_API_KEY") == 1  # only the hint in the banner text


# ---- the logins come from the realm file Keycloak imports (branch 09)


def _realm():
    with open(users.REALM_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def _write(tmp_path, realm):
    path = tmp_path / "realm-ifp.json"
    path.write_text(json.dumps(realm), encoding="utf-8")
    return str(path)


def test_37_the_logins_are_read_from_the_realm_file_keycloak_imports(tmp_path):
    realm = _realm()
    # Every printed login is a user of the realm file, with the password of its credential,
    # and the role and cells of its groups.
    by_name = {entry["username"]: entry for entry in realm["users"]}
    for person in users.load_users():
        entry = by_name[person.username]
        assert [c["value"] for c in entry["credentials"] if c["type"] == "password"] == [person.password]
        assert person.password == "demo-" + person.username
        roles = [g.split("/")[2] for g in entry["groups"] if g.startswith("/roles/")]
        assert (roles[0] if roles else None) == person.role
        assert tuple(g.split("/")[2] for g in entry["groups"] if g.startswith("/regions/")) == person.regions
    # The password printed is the one in the realm file, not one computed from the name.
    realm["users"][0]["credentials"][0]["value"] = "demo-changed-in-the-realm"
    people = users.load_users(users.USERS_FILE, users.SCOPES_FILE, _write(tmp_path, realm))
    assert people[0].password == "demo-changed-in-the-realm"


def test_38_a_realm_file_that_disagrees_with_the_users_file_is_refused(tmp_path):
    def changed(change):
        realm = _realm()
        change(realm)
        return _write(tmp_path, realm)

    cases = [
        lambda r: r["users"].pop(),                                              # a person missing
        lambda r: r["users"].reverse(),                                          # another order
        lambda r: r["users"][0]["groups"].remove("/regions/EU"),                 # other cells
        lambda r: r["users"][0]["groups"].__setitem__(0, "/roles/trader"),       # other job role
        lambda r: r["users"][0]["groups"].append("/roles/trader"),               # two job roles
        lambda r: r["users"][0].__setitem__("credentials", []),                  # no password
        lambda r: r["users"][0].__setitem__("enabled", False),                   # cannot sign in
        lambda r: r.__setitem__("users", []),                                    # no users
    ]
    for change in cases:
        with pytest.raises(users.UsersFileError):
            users.load_users(users.USERS_FILE, users.SCOPES_FILE, changed(change))
    for content in ("not json", "[]"):
        path = tmp_path / "broken.json"
        path.write_text(content, encoding="utf-8")
        with pytest.raises(users.UsersFileError):
            users.load_users(users.USERS_FILE, users.SCOPES_FILE, str(path))
    with pytest.raises(users.UsersFileError):
        users.load_users(users.USERS_FILE, users.SCOPES_FILE, str(tmp_path / "missing.json"))


def test_39_the_job_with_a_broken_realm_file_prints_no_banner(door, tmp_path):
    out = io.StringIO()
    with pytest.raises(users.UsersFileError):
        run(settings(door), realm_file=_write(tmp_path, {"users": []}), out=out)
    assert out.getvalue() == ""
