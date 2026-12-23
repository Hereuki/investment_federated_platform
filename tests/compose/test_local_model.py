"""The local model in the rendered Compose files (branch 28 feat/access-local-model): the L1
parts of LLC-07, LLC-08, LLC-09, LLC-12, LLC-13 and of LLC-06 (docs/test-plans/local-model.md).
The running containers are checked in L3/L4 (tests/local-model/checks/)."""

from __future__ import annotations

import re

import pytest

CELLS = ("eu", "us")  # the US container comes from the same cell template (EU-only scope: built, not run)
MODEL_FILE = "/models/llm/Qwen3-4B-Q4_K_M.gguf"


def llama_entry(expected) -> dict:
    (entry,) = [e for e in expected.topo["images"]["third_party"] if e["name"].startswith("ghcr.io/ggml-org/llama.cpp")]
    return entry


@pytest.mark.parametrize("cell", CELLS)
def test_llc_13_the_image_is_pinned_by_its_fingerprint(expected, rendered, cell):
    image = rendered.services[f"local-llm-{cell}"]["image"]
    digest = llama_entry(expected)["digest"]
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    assert image == f"ghcr.io/ggml-org/llama.cpp:server@{digest}"
    assert "pull_policy" not in rendered.services[f"local-llm-{cell}"] or \
        rendered.services[f"local-llm-{cell}"]["pull_policy"] != "always"


@pytest.mark.parametrize("cell", CELLS)
def test_llc_06_the_server_starts_with_thinking_off_and_tool_calling_on(rendered, cell):
    command = rendered.services[f"local-llm-{cell}"]["command"]
    pairs = {command[i]: command[i + 1] for i in range(len(command) - 1) if command[i].startswith("--")}
    assert "--jinja" in command  # tool calling through the model's own chat template
    assert pairs["--model"] == MODEL_FILE
    assert pairs["--reasoning"] == "off" and pairs["--reasoning-budget"] == "0"
    assert pairs["--reasoning-format"] == "deepseek"
    assert pairs["--chat-template-kwargs"] == '{"enable_thinking":false}'
    assert (pairs["--host"], pairs["--port"]) == ("0.0.0.0", "8000")
    assert (pairs["--ctx-size"], pairs["--parallel"], pairs["--threads"]) == ("4096", "1", "4")
    assert "--no-webui" in command


@pytest.mark.parametrize("cell", CELLS)
def test_llc_09_the_model_volume_is_shared_and_read_only(rendered, cell):
    service = rendered.services[f"local-llm-{cell}"]
    volumes = service["volumes"]
    assert volumes == [{"type": "volume", "source": "models", "target": "/models", "read_only": True}]
    assert service["read_only"] is True and service["user"] == "10001:10001"


def test_llc_09_both_cells_read_the_one_volume_that_model_fetch_writes(rendered):
    sources = {rendered.services[f"local-llm-{cell}"]["volumes"][0]["source"] for cell in CELLS}
    assert sources == {"models"} and "models" in rendered.volumes
    writers = [name for name, service in rendered.services.items()
               for volume in service.get("volumes") or []
               if isinstance(volume, dict) and volume.get("source") == "models" and not volume.get("read_only")]
    # model-fetch writes the files; volumes-init only prepares the volume (owner and mode) before it.
    assert sorted(writers) == ["model-fetch", "volumes-init"]


@pytest.mark.parametrize("cell", CELLS)
def test_llc_07_llc_08_only_the_gateway_shares_a_network_with_the_model(rendered, cell):
    service = rendered.services[f"local-llm-{cell}"]
    networks = list(rendered.networks_of(service))
    assert networks == [f"{cell}-llm-local"]
    assert rendered.networks[f"{cell}-llm-local"].get("internal") is True  # no route to the internet
    members = sorted(name for name, other in rendered.services.items() if f"{cell}-llm-local" in rendered.networks_of(other))
    assert members == sorted([f"llm-gateway-{cell}", f"local-llm-{cell}"])
    assert not service.get("ports")


def test_llc_12_nothing_waits_for_the_local_model(rendered):
    """With LOCAL_ROUTE=stub the model container may be absent or idle: no service depends on it."""
    waiting = [name for name, service in rendered.services.items()
               if any(dep.startswith("local-llm-") for dep in (service.get("depends_on") or {}))]
    assert waiting == []


@pytest.mark.parametrize("cell", CELLS)
def test_the_gateway_route_defaults_to_llama_and_stub_stays_for_tests(rendered, cell):
    env = rendered.services[f"llm-gateway-{cell}"]["environment"]
    assert env["LOCAL_ROUTE"] == "${IFP_LOCAL_ROUTE:-llama}"
    assert env["LOCAL_LLM_URL"] == f"http://local-llm-{cell}:8000"
    assert env["LOCAL_PLAN_MODE"] == "guided"


@pytest.mark.parametrize("cell", CELLS)
def test_the_memory_limit_and_the_slow_start_of_the_model_server(rendered, cell):
    service = rendered.services[f"local-llm-{cell}"]
    assert service["mem_limit"] == "3584m"
    assert service["healthcheck"]["test"] == ["CMD", "curl", "-fsS", "http://127.0.0.1:8000/health"]
    assert service["healthcheck"]["start_period"] == "300s"
    assert service["depends_on"] == {"model-fetch": {"condition": "service_completed_successfully"}}
