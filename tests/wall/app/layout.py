"""The platform as designed: services and their networks, read from the three Compose files that
tools/render_compose.py generates from docs/contracts/topology.yaml (copied into the image as
app/data/compose/). tests/compose checks those files against the topology, so "the networks of a
service" here is the topology's answer.

Two services can reach each other only when they share a network (every network but four is
internal; design 14: "everything not listed is blocked: there is no shared network"). So for any
container the suite derives:

- peers: services that share at least one network with it (their names must resolve);
- strangers: every other service of the platform (their names must not resolve, and none of their
  addresses may be connected to) - the list CPS-09 derives and CPS-24 asks for.
"""

from __future__ import annotations

import functools
import glob
import os

import yaml

DATA = os.path.join(os.path.dirname(__file__), "data", "compose")

# Containers that may reach the internet (CPS-25, design 7.2): the doors, llm-egress and, while it
# runs, model-fetch; fake-anthropic stands in for the internet host itself (profile test).
INTERNET_ALLOWED = ("edge", "api-door-eu", "api-door-us", "llm-egress-eu", "llm-egress-us", "model-fetch",
                    "fake-anthropic-eu", "fake-anthropic-us")


class Service:
    def __init__(self, name: str, spec: dict):
        self.name = name
        networks = spec.get("networks") or []
        self.networks = frozenset(networks if isinstance(networks, list) else networks.keys())
        aliases: set[str] = set()
        if isinstance(networks, dict):
            for value in networks.values():
                aliases.update((value or {}).get("aliases") or [])
        self.aliases = frozenset(aliases)
        self.network_mode = spec.get("network_mode")
        self.profiles = tuple(spec.get("profiles") or ())
        labels = spec.get("labels") or {}
        self.kind = labels.get("ifp.kind")
        self.cell = labels.get("ifp.cell")

    @property
    def standing(self) -> bool:
        return self.kind == "service"

    @property
    def default_start(self) -> bool:
        return not self.profiles


class Layout:
    def __init__(self, services: dict[str, Service], networks: dict[str, dict]):
        self.services = services
        self.networks = networks

    def internal(self, network: str) -> bool:
        return bool((self.networks.get(network) or {}).get("internal", False))

    def members(self, network: str) -> set[str]:
        return {s.name for s in self.services.values() if network in s.networks}

    def networks_of(self, name: str) -> frozenset[str]:
        service = self.services[name]
        if service.network_mode and service.network_mode.startswith("service:"):
            return self.networks_of(service.network_mode.split(":", 1)[1])
        return service.networks

    def peers(self, name: str) -> set[str]:
        mine = self.networks_of(name)
        return {s.name for s in self.services.values()
                if s.name != name and mine & self.networks_of(s.name)}

    def strangers(self, name: str, *, include_test: bool = False) -> set[str]:
        """Every service that shares no network with `name` (default start only, unless asked)."""
        peers = self.peers(name)
        return {s.name for s in self.services.values()
                if s.name != name and s.name not in peers and (include_test or s.default_start)
                and not (s.network_mode or "").startswith("service:")}

    def may_reach_internet(self, name: str) -> bool:
        return any(not self.internal(n) for n in self.networks_of(name))


@functools.lru_cache(maxsize=1)
def load(folder: str = DATA) -> Layout:
    services: dict[str, Service] = {}
    networks: dict[str, dict] = {}
    for path in sorted(glob.glob(os.path.join(folder, "*.yaml"))):
        with open(path, encoding="utf-8") as handle:
            data = yaml.safe_load(handle) or {}
        for name, spec in (data.get("services") or {}).items():
            spec = spec or {}
            if (spec.get("labels") or {}).get("ifp.kind") == "image":
                continue  # builds an image, never runs
            services[name] = Service(name, spec)
        for name, spec in (data.get("networks") or {}).items():
            networks[name] = spec or {}
    if not services:
        raise SystemExit(f"cannot start: no Compose file found in {folder}")
    return Layout(services, networks)
