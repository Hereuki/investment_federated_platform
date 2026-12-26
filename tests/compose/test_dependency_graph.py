"""The four rules of the dependency graph that the table alone does not assert (branch 55).

CPS-15 (compose-files.md): no cycle; every service that mounts a shared volume depends on
`volumes-init`; only `welcome` depends on `first-builds`; every one-shot job has a dependant.
JVI-05 (job-volumes-init.md): in the Compose files, every service that mounts a shared volume
depends on `volumes-init` having completed successfully.

The tests read the committed Compose files (`rendered`), builders included, as Compose merges
them; they need no running container.
"""

from __future__ import annotations

import graphlib

COMPLETED = "service_completed_successfully"


def graph(rendered) -> dict[str, dict[str, str]]:
    """service -> {dependency: condition}, every service of the three files (builders too)."""
    return {name: {other: value["condition"] for other, value in (service.get("depends_on") or {}).items()}
            for name, service in rendered.all_services.items()}


def closure(edges: dict[str, dict[str, str]], name: str) -> set[str]:
    """`name` and every service it waits for, directly or through others."""
    seen, todo = {name}, [name]
    while todo:
        for other in edges[todo.pop()]:
            if other not in seen:
                seen.add(other)
                todo.append(other)
    return seen


def prepared_by(rendered) -> dict[str, str]:
    """volume -> the volumes-init job that prepares it (the volumes the jobs mount)."""
    out = {}
    for name, service in rendered.services.items():
        if name == "volumes-init" or name.startswith("volumes-init-"):
            for mount in service.get("volumes") or []:
                assert mount["source"] not in out, f"{mount['source']} is prepared twice"
                out[mount["source"]] = name
    return out


def test_cps15_the_dependency_graph_has_no_cycle(rendered):
    edges = graph(rendered)
    for name, dependencies in edges.items():
        assert set(dependencies) <= edges.keys(), f"{name} waits for a service that is not defined"
    try:
        list(graphlib.TopologicalSorter({n: set(d) for n, d in edges.items()}).static_order())
    except graphlib.CycleError as exc:  # pragma: no cover - the message names the cycle
        raise AssertionError(f"cycle in depends_on: {exc.args[1]}") from None


def test_cps15_jvi05_every_mounter_of_a_shared_volume_waits_for_volumes_init_to_complete(rendered):
    """Directly, or through a service it waits for: Compose starts a service only after all of
    its dependencies, so a chain that ends in "volumes-init completed successfully" is enough."""
    edges, shared = graph(rendered), prepared_by(rendered)
    assert shared and set(shared.values()) == {"volumes-init", "volumes-init-eu", "volumes-init-us"}
    checked = 0
    for name, service in rendered.services.items():
        if name in shared.values():
            continue
        for mount in service.get("volumes") or []:
            init = shared.get(mount["source"])
            if init is None:
                continue  # a volume of its own (a database's data), prepared by nobody
            waiters = [m for m in closure(edges, name) if edges[m].get(init) == COMPLETED]
            assert waiters, f"{name} mounts {mount['source']} but does not wait for {init} to complete"
            checked += 1
    assert checked > 100  # the keys, slots, models, ... of both cells


def test_cps15_only_welcome_waits_for_the_first_builds(rendered):
    edges = graph(rendered)
    first_builds = {n for n in edges if n == "first-builds" or n.startswith("first-builds-")}
    assert first_builds == {"first-builds-eu", "first-builds-us"}
    waiting = {name for name, dependencies in edges.items() if set(dependencies) & first_builds}
    assert waiting == {"welcome"}


def test_cps15_every_one_shot_job_has_a_dependant(expected, rendered):
    """`welcome` is the last job of the one command (`docker compose wait welcome`); the jobs of
    the profile `test` are started by their own scripts. Every other job is waited for."""
    edges = graph(rendered)
    waited_for = {other for dependencies in edges.values() for other in dependencies}
    jobs = {name for name, entry in expected.services.items() if entry["kind"] == "job"}
    alone = {name for name in jobs - waited_for}
    assert {name for name in alone if expected.services[name].get("profile") != "test"} == {"welcome"}
    assert len(jobs - alone) >= 10
