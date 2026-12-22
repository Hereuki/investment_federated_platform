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
BUILDER_PREFIX = "image-"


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
        """Fill in member lists such as "ontop-slot-<nn>-eu (10)"."""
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

    def build_notes(self) -> dict[str, str]:
        notes = {}
        for match in re.finditer(r"^\s*build:\s*(\S+)[ \t]+#[ \t]*(.+?)\s*$", self.text, re.M):
            notes.setdefault(match.group(1), match.group(2))
        return notes

    def built_images(self) -> set[str]:
        return {e["build"] for e in self.services.values() if e.get("build")}

    def image_from(self, image: str) -> str:
        """The image a built image starts from, read from images.built."""
        patterns = []
        for entry in self.topo["images"]["built"]:
            if entry["name"] == image:
                return entry["from"]
            if "<" in entry["name"]:
                patterns.append(entry)
        for entry in patterns:
            regex = re.sub(r"<\w+>", "[a-z0-9-]+", entry["name"])
            if re.fullmatch(regex, image):
                return entry["from"]
        raise AssertionError(f"{image} is not covered by images.built")

    def dockerfile(self, image: str) -> str:
        for entry in self.topo["images"]["built"]:
            if entry["name"] == image:
                return entry["dockerfile"]
        note = self.build_notes().get(image, "")
        folder = re.match(r"[A-Za-z0-9_./-]+", note)
        if folder and "/" in folder.group(0):
            return folder.group(0).rstrip("/") + "/Dockerfile"
        if image.startswith("ifp/agent-"):
            return f"agents/{image[len('ifp/agent-'):]}/Dockerfile"
        return f"services/{image[len('ifp/'):]}/Dockerfile"

    def from_python_base(self, image: str) -> bool:
        base = self.image_from(image)
        while base.startswith("ifp/"):
            if base == "ifp/python-base":
                return True
            base = self.image_from(base)
        return False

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
