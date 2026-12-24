"""Unit tests of the e2e job, run while the image is built (see TESTPLAN.md, cases E1 to E9).

No platform is needed: the settings, the demo world read from the copied files, the runner's
arguments, that the suite collects with every WEB case of the plan, and that Chromium starts in
this image as user 10001.
"""

import json
import os
import re
import subprocess
import sys

import pytest

from app import demo_world

REQUIRED = ["IFP_CELL", "IFP_REGION", "IFP_SERVICE"]


def run_job(environment, *args):
    return subprocess.run([sys.executable, "-m", "app", *args], cwd="/app", env=environment, capture_output=True, text=True)


# ---------------------------------------------------------------- E1, E2: settings
def test_e1_the_defaults_are_the_addresses_a_person_uses(env):
    from app.config import load_settings

    s = load_settings()
    assert (s.e2e_eu_url, s.e2e_us_url, s.e2e_signin_url) == ("http://localhost:8080", "http://localhost:8081", "http://localhost:8082")
    assert s.e2e_gate is False and s.e2e_build_user == "rob.risk" and s.e2e_answer_timeout_s == 300


@pytest.mark.parametrize("name", REQUIRED)
def test_e2_a_missing_setting_is_named(env, monkeypatch, name):
    from app.config import load_settings

    monkeypatch.delenv(name)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


@pytest.mark.parametrize(("name", "value"), [("IFP_SERVICE", "some-other-service"), ("E2E_EU_URL", "localhost:8080"),
                                             ("E2E_US_URL", "http://localhost:8081/path"), ("E2E_ANSWER_TIMEOUT_S", "3"),
                                             ("E2E_GATE", "perhaps")])
def test_e2_a_wrong_setting_is_refused(env, monkeypatch, name, value):
    from app.config import load_settings

    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        load_settings()
    assert name in str(stopped.value)


def test_e2_a_missing_setting_stops_the_job_with_a_clear_message(env):
    broken = dict(os.environ)
    del broken["IFP_SERVICE"]
    result = run_job(broken)
    assert result.returncode != 0
    assert "cannot start: missing required setting IFP_SERVICE" in result.stderr
    assert "Traceback" not in result.stderr


# ---------------------------------------------------------------- E3, E4: the demo world
def test_e3_the_demo_world_is_the_one_the_banner_prints():
    world = demo_world.load()
    names = [p.username for p in world.people]
    assert len(names) == 16 and names[0] == "rita.research" and names[-1] == "gina.global"
    rob = world.person("rob.risk")
    assert rob.password == "demo-rob.risk" and rob.role == "risk-analyst" and rob.cells == ("eu",)
    assert [c.label for c in rob.contexts] == ["Mandate M-EU-001 (EU)", "Mandate M-EU-002 (EU)", "Public (EU)"]
    assert rob.agents == ("risk", "research") and rob.display_name == "Rob Risk"
    nina = world.person("nina.none")
    assert nina.role is None and nina.contexts == () and nina.agents == ()
    assert world.person("carl.compliance").oversight and world.person("stella.steward").steward
    assert not world.person("stella.steward").oversight
    for p in world.people:
        assert p.password == f"demo-{p.username}"


def test_e4_every_person_asks_in_every_cell_where_they_work():
    world = demo_world.load()
    asked = {(p.username, cell): (context.context_id, agent) for p, cell, context, agent in world.questions_to_ask()}
    assert len(asked) == 20
    assert asked[("rob.risk", "eu")] == ("eu-m001", "risk")
    assert asked[("tom.trader", "eu")] == ("eu-m001", "trading")
    assert asked[("chen.client", "eu")] == ("eu-m002", "client")
    assert asked[("olga.ops", "us")] == ("us-public", "ops")
    assert asked[("gina.global", "us")] == ("us-m001", "risk")
    assert ("nina.none", "eu") not in asked and ("nina.none", "us") not in asked
    for p in world.people:
        for cell in demo_world.CELLS:
            assert ((p.username, cell) in asked) == bool(p.contexts_in(cell)), (p.username, cell)


def test_e4_the_files_must_agree(tmp_path):
    realm = json.load(open(demo_world.REALM_FILE, encoding="utf-8"))
    realm["users"].append({"username": "someone.else", "credentials": [{"type": "password", "value": "x"}], "groups": []})
    changed = tmp_path / "realm.json"
    changed.write_text(json.dumps(realm), encoding="utf-8")
    with pytest.raises(demo_world.DemoWorldError, match="someone.else"):
        demo_world.load(realm_file=str(changed))


# ---------------------------------------------------------------- E5: the runner
def test_e5_extra_arguments_go_to_pytest():
    from app.__main__ import SUITE, pytest_arguments

    args = pytest_arguments(["-k", "web_12"])
    assert SUITE in args and args[-2:] == ["-k", "web_12"] and "no:cacheprovider" in args


# ---------------------------------------------------------------- E6, E7: the suite
def collected(env_vars):
    result = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "/app/suite"],
                            cwd="/app", env=env_vars, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    return [line for line in result.stdout.splitlines() if "::" in line]


def test_e6_the_suite_collects_and_covers_web_07_to_web_25(env):
    items = collected(dict(os.environ))
    marks = set()
    for path in os.listdir("/app/suite"):
        if path.startswith("test_") and path.endswith(".py"):
            marks |= set(re.findall(r"\"(WEB-\d\d|W\d\d)\"", open(f"/app/suite/{path}", encoding="utf-8").read()))
    assert {f"WEB-{n:02d}" for n in range(7, 26)} <= marks, sorted({f"WEB-{n:02d}" for n in range(7, 26)} - marks)
    people = [i for i in items if "test_web_12_each_person_asks" in i]
    assert len(people) == 20, people
    assert any("nina.none-eu" in i for i in items) and any("nina.none-us" in i for i in items)


def test_e7_the_gate_case_is_skipped_unless_the_gate_runs_it(env):
    plain = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs", "/app/suite",
                            "-k", "build_one_then"], cwd="/app", env=dict(os.environ), capture_output=True, text=True)
    assert "1 skipped" in plain.stdout and "gate only (E2E_GATE=true)" in plain.stdout, plain.stdout[-1500:]


# ---------------------------------------------------------------- E8: the browser starts here
def test_e8_chromium_starts_in_this_image_and_the_recorder_sees_requests(env):
    from playwright.sync_api import sync_playwright

    from app.portal import WATCH_SCRIPT, Seen

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--disable-dev-shm-usage"])
        context = browser.new_context()
        context.add_init_script(WATCH_SCRIPT)
        seen = Seen().attach(context)
        page = context.new_page()
        page.route("http://localhost:8080/**", lambda route: route.fulfill(
            status=200, content_type="text/html", body="<main><p class='progress'><p>one</p></p><button>Send</button></main>"))
        page.goto("http://localhost:8080/ask")
        assert page.get_by_role("button", name="Send").count() == 1
        assert page.evaluate("() => typeof window.__e2e") == "object"
        assert seen.requests[0]["url"] == "http://localhost:8080/ask" and seen.requests[0]["method"] == "GET"
        assert seen.bodies and "Send" in seen.bodies[0][1]
        browser.close()
