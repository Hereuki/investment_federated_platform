"""Shared fixtures (level L1: no network but the loopback).

- `env`, `client`: the environment an agent container gets from Compose (topology.yaml,
  agent-risk-m001-<cell>, cell eu) and the application as the image starts it (no team layer:
  the bare runtime image holds none).
- `world`: a whole run's surroundings. A key folder as keys-init writes it (own folder of
  agent-risk-m001), the Risk team layer exactly as agents/risk/Dockerfile copies it (from the
  repository's agents/risk/agent.yaml and generated/), a strict stand-in for the gateway and
  for the query API on the loopback (tests/fakes.py), and the runtime application built with
  them. Runs are real processes (python -m app.worker).
"""

import importlib
import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fakes import FakeGateway, FakeQueryApi, Keys  # noqa: E402

TEST_DATA = "/opt/test-data"
SLICE_QUESTION = "Which factor exposures moved most this week in mandate M-EU-001?"

ENV = {
    "IFP_CELL": "eu",
    "IFP_REGION": "EU",
    "IFP_SERVICE": "agent-risk-m001",
    "AGENT_ID": "risk",
    "AGENT_WALL_SCOPE": "eu-m001",
    "AGENT_SURFACE": "rest",
    "QUERY_URL": "http://query-api-eu:8000",
    "LLM_GATEWAY_URL": "http://llm-gateway-eu:8000",
}

# Variables Python and pytest need themselves; everything else is removed before a test.
_KEEP = ("PATH", "HOME", "LANG", "LC_ALL", "PYTHON", "PIP_", "GPG_KEY", "PYTEST_")


@pytest.fixture
def env(monkeypatch):
    """Exactly the environment above, and nothing else of ours."""
    for name in list(os.environ):
        if not name.startswith(_KEEP):
            monkeypatch.delenv(name)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)
    return dict(ENV)


def _fresh_app_modules():
    for name in [name for name in sys.modules if name == "app" or name.startswith("app.")]:
        del sys.modules[name]


@pytest.fixture
def client(env):
    """The application as the bare runtime image starts it."""
    from fastapi.testclient import TestClient

    _fresh_app_modules()
    main = importlib.import_module("app.main")
    with TestClient(main.app) as test_client:
        yield test_client


def team_layer(folder: str, agent: str = "risk") -> str:
    """The files agents/<agent>/Dockerfile copies into /app, plus the runtime's policy data (api/agent-runtime.md, 3)."""
    shutil.copy(f"{TEST_DATA}/agents/{agent}/agent.yaml", f"{folder}/agent.yaml")
    for kind, name in (("contracts", f"{agent}.json"), ("mcp", f"{agent}.tools.json"),
                       ("openapi", f"{agent}.openapi.json"), ("instructions", f"{agent}.md"),
                       ("questions", f"{agent}.json")):
        os.makedirs(f"{folder}/generated/{kind}", exist_ok=True)
        shutil.copy(f"{TEST_DATA}/generated/{kind}/{name}", f"{folder}/generated/{kind}/{name}")
    # The one file the runtime image itself adds under /app/generated (branch 45).
    os.makedirs(f"{folder}/generated/policy", exist_ok=True)
    shutil.copy("/app/generated/policy/data.json", f"{folder}/generated/policy/data.json")
    return folder


def write_caps(path: str, caps: dict) -> str:
    """A caps file as the image's build writes it: {"ifp": {"caps": {...}}}."""
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"ifp": {"caps": caps}}, handle)
    return path


def tool_schemas(agent: str = "risk") -> dict:
    with open(f"{TEST_DATA}/generated/mcp/{agent}.tools.json", encoding="utf-8") as handle:
        return {tool["name"]: tool["inputSchema"] for tool in json.load(handle)["tools"]}


class World:
    def __init__(self, root: str, monkeypatch, *, surface: str = "rest", **settings):
        from fastapi.testclient import TestClient

        self.keys = Keys(f"{root}/keys")
        self.team_dir = team_layer(_mkdir(f"{root}/team"))
        if surface == "mcp":
            # The same Risk layer as an MCP agent would have it: only the contract's surface differs.
            path = f"{self.team_dir}/generated/contracts/risk.json"
            contract = json.load(open(path, encoding="utf-8"))
            contract["surface"] = "mcp"
            json.dump(contract, open(path, "w", encoding="utf-8"))
        self.gateway = FakeGateway(self.keys)
        self.query = FakeQueryApi(self.keys, tool_schemas())
        monkeypatch.setenv("IFP_KEYS_DIR", f"{root}/keys")
        monkeypatch.setenv("QUERY_URL", self.query.url)
        monkeypatch.setenv("LLM_GATEWAY_URL", self.gateway.url)
        monkeypatch.setenv("AGENT_SURFACE", surface)
        monkeypatch.setenv("AGENT_IMAGE", "risk")
        for name, value in settings.items():
            monkeypatch.setenv(name.upper(), str(value))
        _fresh_app_modules()
        import app.main as main  # builds the image's app too (no team layer at /app): unused here
        from app.config import load_settings

        self.settings = load_settings()
        # The caps file the image extracts from generated/policy/data.json (policy/caps.yaml).
        self.caps_file = write_caps(f"{root}/caps.json", {"agent_guided_max_operations": 4})
        self.runtime = main.Runtime(self.settings, team_dir=self.team_dir, caps_file=self.caps_file)
        self.app = main.create_runtime_app(self.runtime)
        self.client = TestClient(self.app)
        self.client.__enter__()

    # ------------------------------------------------------------ ask-service's side

    def headers(self, path: str, token: str | None, *, caller: str = "ask-service", audience: str = "agent-risk-m001"):
        out = {"X-IFP-Assertion": self.keys.signer(caller).make(audience, "POST", path)}
        if token is not None:
            out["Authorization"] = "Bearer " + token
        return out

    def session(self, **kw):
        return self.keys.session(**kw)

    def body(self, claims: dict, question: str = SLICE_QUESTION, plan_mode: str = "guided", **kw) -> dict:
        body = {"run_id": claims["run"], "question": question, "plan_mode": plan_mode,
                "time_pair": {"mode": "latest"}, "cross_region": False}
        body.update(kw)
        return body

    def start(self, token: str, body: dict, **header_kw):
        """POST /v1/runs: (status, events or error body, raw text)."""
        with self.client.stream("POST", "/v1/runs", json=body, headers=self.headers("/v1/runs", token, **header_kw)) as response:
            text = "".join(response.iter_text())
        if response.status_code != 200:
            return response.status_code, json.loads(text), text
        return 200, parse_sse(text), text

    def run(self, question: str = SLICE_QUESTION, plan_mode: str = "guided", *, cross_region: bool = False,
            script=None, **open_kw):
        """A whole run as ask-service drives it: session, run opened at the gateway, agent started."""
        token, claims = self.session()
        self.gateway.open(claims, mode=plan_mode, script=script, **open_kw)
        status, events, text = self.start(token, self.body(claims, question, plan_mode, cross_region=cross_region))
        assert status == 200, events
        return claims, events, text

    def close(self) -> None:
        self.client.__exit__(None, None, None)
        self.gateway.stop()
        self.query.stop()


def _mkdir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """[(event name, data)], in order; also checks the ids count 1, 2, 3, ..."""
    out, number = [], 0
    for block in text.split("\n\n"):
        lines = [line for line in block.split("\n") if line and not line.startswith(":")]
        if not lines:
            continue
        fields = dict(line.split(": ", 1) for line in lines)
        number += 1
        assert fields["id"] == str(number), block
        out.append((fields["event"], json.loads(fields["data"])))
    return out


@pytest.fixture
def make_world(env, tmp_path, monkeypatch):
    worlds = []

    def make(**settings) -> World:
        world = World(str(tmp_path / f"w{len(worlds)}"), monkeypatch, **settings)
        worlds.append(world)
        return world

    yield make
    for world in worlds:
        world.close()


@pytest.fixture
def world(make_world) -> World:
    return make_world()
