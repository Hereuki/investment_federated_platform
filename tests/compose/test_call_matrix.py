"""CPS-09 (docs/test-plans/compose-files.md; written in branch 39): "who shares a network with whom",
derived from the committed Compose files, against the call matrix of the contract.

- Every allowed call of topology.yaml (`allowed_calls`) between two services has a shared network,
  and it is the network the row names (`control` is `<cell>-control` in each cell, and so on).
  Rows with the host or the internet at one end have nothing to share and are left out.
- Every pair listed as blocked shares no network. The contract lists no blocked pairs of its own
  ("everything not listed under allowed_calls is forbidden", topology.yaml header); the named
  ones are design 14 "blocked by construction" and the "no route" cases of the test plans, kept
  in one list for the barrier suite, tests/wall/app/cases.py (read here as it is). Only services
  of the default start are judged, as the barrier suite sees them on the running platform
  (the hostile agent of profile `hostile` joins an agent's network on purpose, CPS-10).
"""

from __future__ import annotations

import fnmatch
import importlib.util

import pytest

from conftest import ROOT, Rendered

WALL_CASES = ROOT / "tests" / "wall" / "app" / "cases.py"
OUTSIDE = ("(host)", "internet:")


def _networks(rendered) -> dict[str, set[str]]:
    return {name: set(Rendered.networks_of(service)) for name, service in rendered.services.items()}


def _services(pattern: str, cell: str, names: set[str]) -> set[str]:
    """The services a caller or callee of allowed_calls names in one cell: `<name>-<cell>` when the
    cell has it, else the global `<name>`; `*` as in the contract (agent-*, ontop-slot-*)."""
    for candidate in (f"{pattern}-{cell}", pattern):
        found = {name for name in names if fnmatch.fnmatchcase(name, candidate)}
        if found:
            return found
    return set()


def _named_networks(network: str, cell: str, all_networks: set[str]) -> set[str]:
    pattern = network
    while "<" in pattern:
        start = pattern.index("<")
        pattern = pattern[:start] + "*" + pattern[pattern.index(">", start) + 1:]
    for candidate in (f"{cell}-{pattern}", pattern):
        found = {name for name in all_networks if fnmatch.fnmatchcase(name, candidate)}
        if found:
            return found
    return set()


def _calls(expected) -> list[dict]:
    return [call for call in expected.topo["allowed_calls"]
            if not any(mark in str(call["caller"]) + str(call["callee"]) for mark in OUTSIDE)]


def test_cps_09_every_allowed_call_has_a_shared_network(expected, rendered):
    nets = _networks(rendered)
    names = set(nets)
    all_networks = set(rendered.networks)
    unmatched, missing, checked = [], [], 0
    for call in _calls(expected):
        pairs = 0
        for cell in expected.cells:
            named = _named_networks(str(call["network"]), cell, all_networks)
            for caller in _services(str(call["caller"]), cell, names):
                for callee in _services(str(call["callee"]), cell, names):
                    if caller == callee:
                        continue
                    pairs += 1
                    shared = nets[caller] & nets[callee]
                    if not shared & named:
                        missing.append(f"{caller} -> {callee}: network {call['network']} "
                                       f"(shared: {sorted(shared) or 'none'})")
        if pairs == 0:
            unmatched.append(f"{call['caller']} -> {call['callee']}")
        checked += pairs
    assert not unmatched, f"rows of allowed_calls that name no service of the Compose files: {unmatched}"
    assert not missing, "allowed calls without their network:\n" + "\n".join(missing)
    assert checked > 200, checked  # both cells, every slot and agent: the check is not vacuous


def _wall_cases():
    spec = importlib.util.spec_from_file_location("wall_cases", WALL_CASES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cps_09_no_pair_listed_as_blocked_shares_a_network(expected, rendered):
    nets = _networks(rendered)
    default_start = {name for name in nets if not expected.services[name].get("profile")}
    cases = _wall_cases().expand(default_start)
    assert len(cases) >= 80, len(cases)  # every case, in both cells
    wrong, pairs = [], 0
    for case, cell, sources, targets, _where in cases:
        for source in sources:
            for target in targets - {"internet", source}:
                pairs += 1
                shared = nets[source] & nets[target]
                if shared:
                    wrong.append(f"{case} ({cell}): {source} and {target} share {sorted(shared)}")
    assert not wrong, "pairs listed as blocked that share a network:\n" + "\n".join(wrong[:40])
    assert pairs > 1000, pairs


@pytest.mark.parametrize("network,members", [
    # DBO-11 through the table: only the portal, its database and its migration job are on the
    # portal database's network (the L4 form, on the running containers: portal/api/checks/stack_dbo.sh).
    ("eu-portal-db", {"portal-eu", "portal-db-eu", "portal-migrate-eu"}),
    ("us-portal-db", {"portal-us", "portal-db-us", "portal-migrate-us"}),
])
def test_dbo_11_the_portal_database_network_through_the_table(rendered, network, members):
    nets = _networks(rendered)
    assert {name for name, joined in nets.items() if network in joined} == members
