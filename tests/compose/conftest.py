"""Shared fixtures for the Compose tests.

The tests read docs/contracts/topology.yaml on their own (not through the renderer) and
compare it with the committed Compose files. Run them in a container:

    docker build -f tools/render.Dockerfile --target test .
"""

from __future__ import annotations

import copy
import os
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(os.environ.get("IFP_REPO_ROOT", Path(__file__).resolve().parents[2]))
TOPOLOGY = ROOT / "docs" / "contracts" / "topology.yaml"
TOKENS = ROOT / "docs" / "contracts" / "tokens.md"
RENDERER = ROOT / "tools" / "render_compose.py"
# conventions.image_builders.prefix; a test pins the value.
BUILDER_PREFIX = yaml.safe_load(TOPOLOGY.read_text(encoding="utf-8"))["conventions"]["image_builders"]["prefix"]
# conventions.in_house_defaults and "hardening" of an image entry: key -> Compose key.
HARDENING_KEYS = {
    "user": "user", "read_only_root": "read_only", "tmpfs": "tmpfs", "init": "init",
    "cap_drop": "cap_drop", "cap_add": "cap_add", "security_opt": "security_opt",
}


def _replace(node, mapping):
    if isinstance(node, str):
        for old, new in mapping.items():
            node = node.replace(old, new)
        return node
    if isinstance(node, list):
        return [_replace(item, mapping) for item in node]
    if isinstance(node, dict):
        return {_replace(k, mapping): _replace(v, mapping) for k, v in node.items()}
    return node


def _expand(entries):
    out = []
    for entry in entries:
        if "for_each" not in entry:
            out.append(copy.deepcopy(entry))
            continue
        body = {k: v for k, v in entry.items() if k != "for_each"}
        for values in entry["for_each"]:
            out.append(_replace(copy.deepcopy(body), {f"<{k}>": str(v) for k, v in values.items()}))
    return out


def cell_values(cell: str, settings: dict) -> dict:
    values = {"<cell>": cell, "<CELL>": cell.upper()}
    for key, value in settings.items():
        values[f"<{key}>"] = str(value).lower() if isinstance(value, bool) else str(value)
    return values


class Expected:
    """What topology.yaml says must run, with every placeholder filled in."""

    def __init__(self):
        self.text = TOPOLOGY.read_text(encoding="utf-8")
        self.topo = yaml.safe_load(self.text)
        self.conv = self.topo["conventions"]
        self.cells = self.conv["cells"]
        self.services: dict[str, dict] = {}   # name -> entry, plus "_cell" ("global", "eu", "us")
        self.networks: dict[str, dict] = {}   # name -> {internal, subnet, members, cell}
        self.volumes: dict[str, dict] = {}    # name -> entry, plus "_cell"

        prefix = self.conv["global_subnet_prefix"]
        for entry in _expand(self.topo["global"]["services"]):
            self.services[entry["name"]] = {**entry, "_cell": "global"}
        for net in self.topo["global"]["networks"]:
            self.networks[net["name"]] = {
                "internal": net["internal"], "subnet": f"{prefix}.{net['subnet_index']}.0/24",
                "members": set(net["members"]), "cell": "global"}
        for vol in self.topo["global"]["volumes"]:
            self.volumes[vol["name"]] = {**vol, "_cell": "global"}

        for cell, settings in self.cells.items():
            values = cell_values(cell, settings)
            for entry in _expand(self.topo["cell"]["services"]):
                entry = _replace(entry, values)
                self.services[entry["name"]] = {**entry, "_cell": cell}
            for net in self.topo["cell"]["networks"]:
                net = _replace(copy.deepcopy(net), values)
                self.networks[net["name"]] = {
                    "internal": net["internal"],
                    "subnet": f"{settings['subnet_prefix']}.{net['subnet_index']}.0/24",
                    "members": self._members(net["members"]), "cell": cell}
            for vol in self.topo["cell"]["volumes"]:
                vol = _replace(copy.deepcopy(vol), values)
                self.volumes[vol["name"]] = {**vol, "_cell": cell}

    def _members(self, members):
        """Fill in member lists such as "neo4j-slot-<nn>-eu (10)"."""
        out = set()
        for member in members:
            match = re.match(r"^(.*)<nn>(.*?)(?: \((\d+)\))?$", member)
            if not match:
                out.add(member)
                continue
            count = int(match.group(3) or 10)
            out.update(f"{match.group(1)}{n:02d}{match.group(2)}" for n in range(1, count + 1))
        return out

    # -- images ---------------------------------------------------------------------------

    def built_images(self) -> set[str]:
        return {e["build"] for e in self.services.values() if e.get("build")}

    def image_entry(self, image: str) -> tuple[dict, dict]:
        """The entry of a built image under images.built and the values of its placeholders:
        the entry with that exact name, else the first pattern (ifp/agent-<agent>,
        ifp/<service>) that fits."""
        patterns = []
        for entry in self.topo["images"]["built"]:
            if entry["name"] == image:
                return entry, {}
            if "<" in entry["name"]:
                patterns.append(entry)
        for entry in patterns:
            names = re.findall(r"<(\w+)>", entry["name"])
            regex = re.sub(r"<\w+>", "([a-z0-9-]+)", entry["name"])
            match = re.fullmatch(regex, image)
            if match:
                return entry, {f"<{n}>": v for n, v in zip(names, match.groups())}
        raise AssertionError(f"{image} is not covered by images.built")

    def image_from(self, image: str) -> str:
        """The image a built image starts from, read from images.built."""
        return self.image_entry(image)[0]["from"]

    def dockerfile(self, image: str) -> str:
        entry, values = self.image_entry(image)
        return _replace(entry["dockerfile"], values)

    def from_python_base(self, image: str) -> bool:
        base = self.image_from(image)
        while base.startswith("ifp/"):
            if base == self.conv["in_house_base"]:
                return True
            base = self.image_from(base)
        return False

    def in_house(self, image: str | None) -> bool:
        """conventions: built FROM the in-house base, or its entry says in_house_defaults."""
        if not image:
            return False
        return (image == self.conv["in_house_base"] or self.from_python_base(image)
                or self.image_entry(image)[0].get("in_house_defaults") is True)

    def hardening(self, entry: dict) -> dict:
        """What a service's container must carry, as {Compose key: value}: the in-house
        defaults with the image's own values on top, or only the image's own values."""
        if entry.get("build"):
            own = self.image_entry(entry["build"])[0].get("hardening")
            if self.in_house(entry["build"]):
                own = {**{k: v for k, v in self.conv["in_house_defaults"].items() if k in HARDENING_KEYS},
                       **(own or {})}
        else:
            (image,) = [e for e in self.topo["images"]["third_party"] if e["name"] == entry["image"]]
            own = image.get("hardening")
        assert own is not None, f"{entry['name']}: its image says nothing about hardening"
        return {HARDENING_KEYS[k]: v for k, v in own.items() if v != []}

    def identity(self, name: str) -> str:
        entry = self.services[name]
        env = entry.get("env") or {}
        if "IFP_SERVICE" in env:
            return env["IFP_SERVICE"]
        cell = entry["_cell"]
        return name[: -len(cell) - 1] if cell != "global" and name.endswith(f"-{cell}") else name


class Rendered:
    """The committed Compose files, read the way Compose merges them."""

    def __init__(self, expected: Expected):
        files = expected.conv["compose_files"]
        self.paths = [files["global"], *files["cell_rendered"]]
        self.template_path = files["cell_template"]
        self.root_path = files["root"]
        self.texts = {p: (ROOT / p).read_text(encoding="utf-8") for p in [*self.paths, self.template_path]}
        self.docs = {p: yaml.safe_load(self.texts[p]) for p in self.paths}
        self.root = yaml.safe_load((ROOT / self.root_path).read_text(encoding="utf-8"))
        self.all_services: dict[str, dict] = {}
        self.networks: dict[str, dict] = {}
        self.volumes: dict[str, dict] = {}
        self.doubles: list[str] = []
        for path in self.paths:
            doc = self.docs[path]
            for section, target in (("services", self.all_services), ("networks", self.networks),
                                    ("volumes", self.volumes)):
                for name, value in (doc.get(section) or {}).items():
                    if name in target:
                        self.doubles.append(f"{section}.{name}")
                    target[name] = value if value is not None else {}
        self.builders = {n: s for n, s in self.all_services.items() if n.startswith(BUILDER_PREFIX)}
        self.services = {n: s for n, s in self.all_services.items() if n not in self.builders}

    @staticmethod
    def networks_of(service: dict) -> dict[str, dict]:
        nets = service.get("networks") or {}
        if isinstance(nets, list):
            return {n: {} for n in nets}
        return {n: (v or {}) for n, v in nets.items()}


@pytest.fixture(scope="session")
def expected() -> Expected:
    return Expected()


@pytest.fixture(scope="session")
def rendered(expected) -> Rendered:
    return Rendered(expected)
