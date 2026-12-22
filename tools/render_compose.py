#!/usr/bin/env python3
"""Render the Compose files from docs/contracts/topology.yaml.

topology.yaml is the single source for what runs. This script turns it into:

    deploy/compose/global.yaml          the global part and the image builders
    deploy/compose/cell.template.yaml   one cell, with placeholders
    deploy/compose/cell-<cell>.yaml     the template filled in for one cell
    deploy/compose/identities.json      every identity that has a signing key

Nobody edits those files by hand. Change topology.yaml, then run this script.

    python tools/render_compose.py            write the files
    python tools/render_compose.py --check    exit 1 if a committed file is stale
    python tools/render_compose.py --out DIR  write the same tree under DIR

No Python on the host? Use the container way (more in deploy/README.md):

    docker build -f tools/render.Dockerfile --target export --output type=local,dest=. .
    docker build -f tools/render.Dockerfile --target check .

The script needs PyYAML (exact version in tools/render.requirements.txt).
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import re
import shlex
import sys
import textwrap
from pathlib import Path

import yaml

# --------------------------------------------------------------------------------------
# This renderer holds no table of its own. Every value comes from topology.yaml: the images
# and their digests, the hardening of each image, the health probes and their timing, the
# restart and stop rules, the demo secret defaults and the form of their names, the labels,
# the name of the image builders, the words of the global part, the paths of the files
# written. What is below is only how topology.yaml words map to Compose words.
# --------------------------------------------------------------------------------------

CONDITIONS = {
    "started": "service_started",
    "healthy": "service_healthy",
    "completed": "service_completed_successfully",
}

SERVICE_KEYS = {
    "name", "for_each", "kind", "build", "image", "does", "zone", "networks", "network_mode",
    "network_aliases", "depends_on", "healthcheck", "mem_mb", "shm_size", "command", "keys",
    "volumes", "ports", "port", "profile", "env", "routes", "notes", "attach",
}

# conventions.in_house_defaults and the "hardening" of an image entry: key -> Compose key,
# in the order they are written.
HARDENING_KEYS = {
    "user": "user", "read_only_root": "read_only", "tmpfs": "tmpfs", "init": "init",
    "cap_drop": "cap_drop", "cap_add": "cap_add", "security_opt": "security_opt",
}


class RenderError(Exception):
    """topology.yaml says something this renderer cannot turn into Compose."""


# --------------------------------------------------------------------------------------
# A small YAML writer. It gives stable output, comments, and one quoting rule.
# --------------------------------------------------------------------------------------

class Flow:
    """Write this list or mapping on one line: [a, b] or {a: b}."""

    def __init__(self, value):
        self.value = value


class Note:
    """A value with a comment at the end of its line."""

    def __init__(self, value, comment):
        self.value = value
        self.comment = comment


class Lead:
    """A value with comment lines above its key."""

    def __init__(self, lines, value):
        self.lines = lines
        self.value = value


_PLAIN = re.compile(r"^[A-Za-z_/][A-Za-z0-9_./-]*$")
_PLAIN_KEY = re.compile(r"^[A-Za-z_<][A-Za-z0-9_.<>-]*$")
_RESERVED = {"true", "false", "null", "yes", "no", "on", "off", "y", "n", "~"}


def _scalar(value) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    text = str(value)
    if _PLAIN.match(text) and text.lower() not in _RESERVED:
        return text
    return json.dumps(text)  # a JSON string is a valid double-quoted YAML string


def _key(value) -> str:
    text = str(value)
    if _PLAIN_KEY.match(text) and text.lower() not in _RESERVED:
        return text
    return json.dumps(text)


def _inline(value) -> str:
    if isinstance(value, Flow):
        value = value.value
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_key(k)}: {_inline(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_inline(v) for v in value) + "]"
    return _scalar(value)


def _emit(mapping: dict, indent: int = 0) -> list[str]:
    pad = " " * indent
    lines: list[str] = []
    for key, value in mapping.items():
        if lines and (indent == 0 or isinstance(value, Lead)):
            lines.append("")
        if isinstance(value, Lead):
            lines.extend(f"{pad}# {line}".rstrip() for line in value.lines)
            value = value.value
        tail = ""
        if isinstance(value, Note):
            tail = f"  # {value.comment}"
            value = value.value
        if isinstance(value, dict) and value:
            lines.append(f"{pad}{_key(key)}:{tail}")
            lines.extend(_emit(value, indent + 2))
        elif isinstance(value, list) and value:
            lines.append(f"{pad}{_key(key)}:{tail}")
            lines.extend(f"{pad}  - {_inline(item)}" for item in value)
        else:
            lines.append(f"{pad}{_key(key)}: {_inline(value)}{tail}")
    return lines


# --------------------------------------------------------------------------------------
# Reading topology.yaml
# --------------------------------------------------------------------------------------

def load_topology(path: Path) -> dict:
    """Return the parsed file. Nothing is read from its comments."""
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _replace(node, mapping: dict[str, str]):
    """Replace placeholders in every string of a nested structure, keys included."""
    if isinstance(node, str):
        for old, new in mapping.items():
            node = node.replace(old, new)
        return node
    if isinstance(node, list):
        return [_replace(item, mapping) for item in node]
    if isinstance(node, dict):
        return {_replace(k, mapping): _replace(v, mapping) for k, v in node.items()}
    return node


def expand(services: list[dict]) -> list[dict]:
    """Turn every "for_each" entry into one entry per value set."""
    out = []
    for entry in services:
        unknown = set(entry) - SERVICE_KEYS
        if unknown:
            raise RenderError(f"service {entry.get('name')}: unknown keys {sorted(unknown)}")
        if "for_each" not in entry:
            out.append(copy.deepcopy(entry))
            continue
        body = {k: v for k, v in entry.items() if k != "for_each"}
        for values in entry["for_each"]:
            out.append(_replace(copy.deepcopy(body), {f"<{k}>": str(v) for k, v in values.items()}))
    return out


# --------------------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------------------

class Images:
    """What topology.yaml says about each image: where a built image comes from (its
    Dockerfile, the image it starts from), the digest of a third-party image, and how the
    containers of an image are hardened."""

    def __init__(self, topo: dict):
        self.python_base = topo["conventions"]["in_house_base"]
        self.defaults = topo["conventions"]["in_house_defaults"]
        self.exact = {}
        self.patterns = []
        for entry in topo["images"]["built"]:
            name = entry["name"]
            if "<" in name:
                regex = re.escape(name)
                regex = re.sub(r"<(\w+)>", r"(?P<\1>[a-z0-9-]+)", regex.replace(r"\<", "<").replace(r"\>", ">"))
                self.patterns.append((re.compile(f"^{regex}$"), entry))
            else:
                self.exact[name] = entry
        self.third_party = {e["name"]: e for e in topo["images"]["third_party"]}
        for name, entry in {**self.exact, **self.third_party}.items():
            unknown = set(entry.get("hardening") or {}) - set(HARDENING_KEYS)
            if unknown:
                raise RenderError(f"image {name}: unknown hardening keys {sorted(unknown)}")
        if self.python_base not in self.exact:
            raise RenderError(f"conventions.in_house_base {self.python_base} is not under images.built")

    def _pattern(self, name: str):
        for regex, entry in self.patterns:
            match = regex.match(name)
            if match:
                return entry, {f"<{k}>": v for k, v in match.groupdict().items()}
        raise RenderError(f"image {name} is not covered by images.built")

    def entry(self, name: str) -> dict:
        """The entry of a built image: by its exact name first, then by the patterns."""
        if name in self.exact:
            return self.exact[name]
        return self._pattern(name)[0]

    def dockerfile(self, name: str) -> str:
        if name in self.exact:
            return self.exact[name]["dockerfile"]
        entry, values = self._pattern(name)
        return _replace(entry["dockerfile"], values)

    def base(self, name: str) -> str:
        return self.entry(name)["from"]

    def is_built(self, name: str) -> bool:
        """True when images.built covers the name, exactly or by one of its patterns."""
        return name in self.exact or any(regex.match(name) for regex, _ in self.patterns)

    def ancestors(self, name: str) -> list[str]:
        """Built images this image starts from, nearest first."""
        out = []
        base = self.base(name)
        while self.is_built(base):
            out.append(base)
            base = self.base(base)
        return out

    def declared_volumes(self, name: str, built: bool) -> list[str]:
        """The paths the image declares as volumes itself (declared_volumes of its entry)."""
        if built:
            entry = self.entry(name)
        elif name in self.third_party:
            entry = self.third_party[name]
        else:
            raise RenderError(f"image {name} is not listed under images.third_party")
        return [str(path) for path in entry.get("declared_volumes") or []]

    def in_house(self, name: str) -> bool:
        """Built FROM the in-house base image, or said to be in-house by its entry."""
        return (name == self.python_base or self.python_base in self.ancestors(name)
                or self.entry(name).get("in_house_defaults") is True)

    def hardening(self, name: str, built: bool) -> dict:
        """What the containers of an image get, as {topology key: value}, in the order of
        HARDENING_KEYS. An in-house image gets conventions.in_house_defaults, with single
        values replaced by the "hardening" of its entry. Any other image gets exactly the
        "hardening" of its entry, and must have one (empty = none, with a note why)."""
        if built:
            entry = self.entry(name)
            own = entry.get("hardening")
            if self.in_house(name):
                merged = {**{k: v for k, v in self.defaults.items() if k in HARDENING_KEYS}, **(own or {})}
                return {k: merged[k] for k in HARDENING_KEYS if k in merged}
        else:
            if name not in self.third_party:
                raise RenderError(f"image {name} is not listed under images.third_party")
            own = self.third_party[name].get("hardening")
        if own is None:
            raise RenderError(f"image {name}: its entry under images must say its hardening "
                              "(hardening: {} = none, with a hardening_note)")
        return {k: own[k] for k in HARDENING_KEYS if k in own}

    def third_party_ref(self, name: str) -> str:
        if name not in self.third_party:
            raise RenderError(f"image {name} is not listed under images.third_party")
        entry = self.third_party[name]
        if entry.get("pin") == "digest":
            digest = str(entry.get("digest") or "")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not entry.get("digest_resolved"):
                raise RenderError(f"image {name} is pinned by digest: its entry needs digest "
                                  "(sha256:...) and digest_resolved (the day)")
            return f"{name}@{digest}"
        return name

    def pin_note(self, name: str) -> list[str]:
        """Comment lines that state tag and digest of an image pinned by digest."""
        entry = self.third_party.get(name, {})
        if entry.get("pin") != "digest":
            return []
        tag = name.rsplit(":", 1)[1]
        return [f'Image pinned by digest. Tag "{tag}" was {entry["digest"]}',
                f"on {entry['digest_resolved']}."]


def builder_name(image: str, bases: dict[str, str], conv: dict) -> str:
    """The Compose service that builds an image. bases: image -> job that builds it
    (images.build_bases). Every other image: conventions.image_builders.prefix + its name."""
    if image in bases:
        return bases[image]
    return conv["image_builders"]["prefix"] + image.split("/", 1)[1]


def base_builders(topo: dict) -> dict[str, str]:
    """images.build_bases as {image: the job that builds it}."""
    out: dict[str, str] = {}
    for job, entry in (topo["images"].get("build_bases") or {}).items():
        contexts = entry["additional_contexts"]
        if len(contexts) != 1:
            raise RenderError(f"images.build_bases.{job}: expected one additional context")
        image, source = next(iter(contexts.items()))
        if source != f"service:{job}":
            raise RenderError(f"images.build_bases.{job}: the context must be service:{job}")
        out[image] = job
    return out


def build_section(image: str, images: "Images", bases: dict[str, str], conv: dict) -> dict:
    """The Compose build section of an image: the root as context, its Dockerfile, and the
    base images it starts from as named contexts (so that Compose builds those first).
    An image that starts from no built image names none."""
    build = {"context": "../..", "dockerfile": images.dockerfile(image)}
    ancestors = images.ancestors(image)
    contexts = list(dict.fromkeys(b for b in [images.python_base, *ancestors] if b in ancestors))
    if contexts:
        build["additional_contexts"] = {c: f"service:{builder_name(c, bases, conv)}" for c in contexts}
    return build


# --------------------------------------------------------------------------------------
# One service
# --------------------------------------------------------------------------------------

_SECRET = re.compile(r"\$\{([A-Za-z0-9_<>]+)\}")


class DemoSecrets:
    """conventions.demo_secret_defaults: the Compose default of every "${NAME}"."""

    def __init__(self, conv: dict):
        table = conv["demo_secret_defaults"]
        cells = "|".join(["<CELL>", *(re.escape(cell.upper()) for cell in conv["cells"])])
        # rule: the form of a name ("name", with <CELL> and <ROLE>) and its default. The
        # cell form is tried first.
        self.rules = []
        for scope in ("cell", "global"):
            form = re.escape(table["rule"][scope]["name"]).replace(r"\<", "<").replace(r"\>", ">")
            form = form.replace("<CELL>", f"(?P<cell>{cells})").replace("<ROLE>", "(?P<role>[A-Z0-9_]+)")
            self.rules.append((re.compile(f"^{form}$"), table["rule"][scope]["default"]))
        self.other: dict[str, str] = {}
        for name, value in table["other"].items():
            self.other[name] = value            # a cell entry keeps its placeholders
            for cell in conv["cells"]:
                self.other[name.replace("<CELL>", cell.upper())] = value.replace("<cell>", cell)

    def default(self, name: str) -> str:
        if name in self.other:
            return self.other[name]
        for form, default in self.rules:
            match = form.match(name)
            if match:
                found = match.groupdict()
                text = default.replace("<role>", found["role"].lower().replace("_", "-"))
                cell = found.get("cell")
                return text if cell in (None, "<CELL>") else text.replace("<cell>", cell.lower())
        raise RenderError(f"no demo default known for ${{{name}}}; "
                          "see conventions.demo_secret_defaults")

    def fill(self, value):
        """Give every "${NAME}" its demo default. Returns the value and whether it is a demo
        secret. "${NAME:-x}" and "${NAME:+x}" are left as they stand."""
        text = str(value)
        if not _SECRET.search(text):
            return text, False
        return _SECRET.sub(lambda m: "${%s:-%s}" % (m.group(1), self.default(m.group(1))), text), True


def _no_interpolation(text: str) -> str:
    return text.replace("$", "$$")


def _volume(volume: str, target: str, read_only: bool, subpath: str | None = None) -> Flow:
    mount = {"type": "volume", "source": volume, "target": target, "read_only": bool(read_only)}
    if subpath:
        mount["volume"] = {"subpath": subpath}
    return Flow(mount)


def render_service(entry: dict, *, scope: str, conv: dict, images: Images,
                   bases: dict[str, str], secrets: DemoSecrets) -> dict:
    """scope is "global" or "cell". A cell entry keeps its placeholders (<cell>, <CELL>, ...)."""
    name = entry["name"]
    kind = entry["kind"]
    if kind not in ("service", "job"):
        raise RenderError(f"{name}: kind must be service or job")
    built = entry.get("build")
    if bool(built) == bool(entry.get("image")):
        raise RenderError(f"{name}: needs exactly one of build and image")
    in_house = bool(built) and images.in_house(built)
    env_in = entry.get("env") or {}
    plain = name[: -len("-<cell>")] if name.endswith("-<cell>") else name
    identity = env_in.get("IFP_SERVICE", plain)

    builds_own_image = bool(built) and bases.get(built) == name
    out: dict = {}
    if builds_own_image:
        # One of the two jobs that exist to build a base image first (images.build_bases).
        out["image"] = built
        out["pull_policy"] = "build"
        out["build"] = build_section(built, images, bases, conv)
    elif built:
        out["image"] = built
        out["pull_policy"] = "never"
    else:
        out["image"] = images.third_party_ref(entry["image"])
    if entry.get("profile"):
        out["profiles"] = Flow([entry["profile"]])
    if entry.get("command"):
        out["command"] = Flow([_no_interpolation(part) for part in shlex.split(entry["command"])])

    hardening = images.hardening(built or entry["image"], bool(built))
    for key, value in hardening.items():
        if isinstance(value, list):
            if value:
                out[HARDENING_KEYS[key]] = Flow([str(item) for item in value])
        elif isinstance(value, bool):
            out[HARDENING_KEYS[key]] = value
        else:
            out[HARDENING_KEYS[key]] = str(value)
    out["restart"] = str(conv["restart"]["job" if kind == "job" else "service"])
    out["stop_grace_period"] = str(conv["stop"]["grace_period"])
    out["mem_limit"] = f"{int(entry['mem_mb'])}m"
    if entry.get("shm_size"):
        out["shm_size"] = str(entry["shm_size"])

    # A cell entry keeps <cell> and <CELL>; a global one gets the words of global_scope.
    words = {"<service>": identity}
    if scope != "cell":
        words.update({"<cell>": conv["global_scope"]["cell"], "<CELL>": conv["global_scope"]["region"]})
    env: dict = {}
    if in_house:
        for key, value in conv["common_env"].items():
            env[key] = _replace(str(value), words)
    for key, value in env_in.items():
        text, demo = secrets.fill(value)
        env[key] = Note(text, "DEMO") if demo else text
    if env:
        out["environment"] = env

    networks = entry.get("networks") or []
    aliases = entry.get("network_aliases") or {}
    if entry.get("network_mode"):
        if networks:
            raise RenderError(f"{name}: network_mode and networks cannot both be set")
        out["network_mode"] = entry["network_mode"]
    elif not networks:
        out["network_mode"] = "none"
    elif aliases:
        unknown = set(aliases) - set(networks)
        if unknown:
            raise RenderError(f"{name}: aliases on networks it does not join: {sorted(unknown)}")
        out["networks"] = {
            net: Flow({"aliases": list(aliases[net])} if net in aliases else {}) for net in networks
        }
    else:
        out["networks"] = Flow(list(networks))
    if entry.get("ports"):
        out["ports"] = list(entry["ports"])

    mounts = []
    keys = entry.get("keys") or {}
    if keys and scope != "cell":
        raise RenderError(f"{name}: the keys shorthand is for cell services; list the mounts")
    keys_dir = conv["common_env"]["IFP_KEYS_DIR"]
    if keys.get("own"):
        mounts.append(_volume("<cell>-keys", f"{keys_dir}/own", True, f"private/{identity}"))
    if keys.get("public"):
        mounts.append(_volume("<cell>-keys", f"{keys_dir}/public", True, "public"))
    for vol in entry.get("volumes") or []:
        mounts.append(_volume(vol["volume"], vol["mount"], vol["ro"], vol.get("subpath")))
    if mounts:
        out["volumes"] = mounts
    # A path the image declares as a volume and no mount covers would get a volume without a
    # name at every start (images, declared_volumes).
    covered = {mount.value["target"] for mount in mounts}
    covered |= {str(item).split(":", 1)[0] for item in hardening.get("tmpfs") or []}
    bare = [path for path in images.declared_volumes(built or entry["image"], bool(built))
            if path not in covered]
    if bare:
        raise RenderError(f"{name}: its image declares the volume paths {bare}; cover each with "
                          "a named volume or a memory file system (hardening.tmpfs)")

    check = entry.get("healthcheck")
    if check:
        if check not in conv["healthchecks"]:
            raise RenderError(f"{name}: unknown health check {check}")
        test = json.loads(conv["healthchecks"][check])
        timing = {**conv["healthcheck_timing"],
                  **(conv.get("healthcheck_timing_overrides") or {}).get(check, {})}
        out["healthcheck"] = {
            "test": Flow([_no_interpolation(part) for part in test]),
            "interval": str(timing["interval"]),
            "timeout": str(timing["timeout"]),
            "retries": int(timing["retries"]),
            "start_period": str(timing["start_period"]),
            "start_interval": str(timing["start_interval"]),
        }

    depends: dict = {}
    if built and not builds_own_image:
        # A builder at scale 0 has no container: "started" holds at once. A base job has one,
        # and it has run by the time anything that waits for it starts.
        depends[builder_name(built, bases, conv)] = Flow({"condition": "service_started"})
    for other, condition in (entry.get("depends_on") or {}).items():
        if condition not in CONDITIONS:
            raise RenderError(f"{name}: unknown depends_on condition {condition}")
        depends[other] = Flow({"condition": CONDITIONS[condition]})
    if depends:
        out["depends_on"] = depends

    log = conv["logging"]
    out["logging"] = Flow({
        "driver": log["driver"],
        "options": {"max-size": str(log["max_size"]), "max-file": str(log["max_file"])},
    })
    if "attach" in entry:
        if not isinstance(entry["attach"], bool):
            raise RenderError(f"{name}: attach must be true or false")
        if entry["attach"] is False:
            out["attach"] = False
    labels = conv["labels"]
    out["labels"] = Flow({
        labels["kind"]: kind,
        labels["zone"]: entry["zone"],
        labels["cell"]: words.get("<cell>", "<cell>"),
    })

    profile = f", profile {entry['profile']}" if entry.get("profile") else ""
    lead = textwrap.wrap(f"[{entry['zone']}] {kind}{profile}. {entry['does']}", 96)
    if not built:
        lead += images.pin_note(entry["image"])
    return Lead(lead, out)


# --------------------------------------------------------------------------------------
# Image builders, networks, volumes
# --------------------------------------------------------------------------------------

def image_builders(all_services: list[dict], images: Images, bases: dict[str, str],
                   conv: dict) -> dict:
    """One build-only service per built image, except the base images, which the jobs of
    images.build_bases build. A build-only service has no container (scale 0)."""
    profiles: dict[str, set] = {}
    for entry in all_services:
        if entry.get("build"):
            profiles.setdefault(entry["build"], set()).add(entry.get("profile") or "")
    order: list[str] = []
    for image in list(profiles):
        for base in reversed(images.ancestors(image)):
            if base not in order:
                order.append(base)
            profiles.setdefault(base, set()).add("")
        if image not in order:
            order.append(image)
    if images.python_base in order:
        order.remove(images.python_base)
        order.insert(0, images.python_base)
        profiles[images.python_base].add("")

    out = {}
    for image in order:
        if image in bases:
            continue
        service = {
            "image": image,
            "pull_policy": "build",
            "build": build_section(image, images, bases, conv),
            "scale": int(conv["image_builders"]["scale"]),
            "network_mode": "none",
        }
        if "" not in profiles[image]:
            service["profiles"] = Flow(sorted(profiles[image]))
        service["labels"] = Flow({conv["labels"]["kind"]: "image"})
        lead = [f"Builds {image} (starts from {images.base(image)}). Never runs."]
        out[builder_name(image, bases, conv)] = Lead(lead, service)
    return out


def render_networks(entries: list[dict], prefix: str) -> dict:
    out = {}
    for net in entries:
        out[net["name"]] = Lead(
            textwrap.wrap(net["purpose"], 96),
            {
                "internal": bool(net["internal"]),
                "ipam": Flow({"config": [{"subnet": f"{prefix}.{int(net['subnet_index'])}.0/24"}]}),
            },
        )
    return out


def render_volumes(entries: list[dict]) -> dict:
    return {vol["name"]: Lead(textwrap.wrap(f"Writer: {vol['writer']}. Holds: {vol['holds']}", 96), Flow({}))
            for vol in entries}


# --------------------------------------------------------------------------------------
# Whole files
# --------------------------------------------------------------------------------------

def _header(lines: list[str]) -> str:
    return "".join(f"# {line}".rstrip() + "\n" for line in lines) + "\n"


_GENERATED = [
    "Generated, do not edit. Written by tools/render_compose.py from",
    "docs/contracts/topology.yaml. Change topology.yaml, then render again",
    "(deploy/README.md says how). A test fails if this file is stale.",
    "",
]

_DEMO_NOTE = [
    "",
    "Lines marked DEMO hold demo secrets with built-in defaults. They protect",
    "synthetic data only. Set the variable in the environment to override one.",
]


def cell_substitutions(cell: str, settings: dict) -> dict[str, str]:
    subs = {"<cell>": cell, "<CELL>": cell.upper()}
    for key, value in settings.items():
        subs[f"<{key}>"] = str(value).lower() if isinstance(value, bool) else str(value)
    return subs


def check_budget(topo: dict, global_services: list[dict], cell_services: list[dict]) -> None:
    """Recompute the memory budget and the container counts; fail if topology.yaml disagrees."""
    budget = topo["memory_budget"]
    cells = len(topo["conventions"]["cells"])

    def default(entries, kind):
        return [e for e in entries if e["kind"] == kind and not e.get("profile")]

    found = {
        "global_standing": sum(e["mem_mb"] for e in default(global_services, "service")),
        "per_cell_standing": sum(e["mem_mb"] for e in default(cell_services, "service")),
    }
    found["total_default_start"] = found["global_standing"] + cells * found["per_cell_standing"]
    counts = {
        "global_standing": len(default(global_services, "service")),
        "global_jobs": len(default(global_services, "job")),
        "per_cell_standing": len(default(cell_services, "service")),
        "per_cell_jobs": len(default(cell_services, "job")),
    }
    counts["total"] = (counts["global_standing"] + counts["global_jobs"]
                       + cells * (counts["per_cell_standing"] + counts["per_cell_jobs"]))
    for key, value in found.items():
        if budget[key] != value:
            raise RenderError(f"memory_budget.{key} says {budget[key]}, the services add up to {value}")
    for key, value in counts.items():
        if budget["containers_default_start"][key] != value:
            raise RenderError(
                f"memory_budget.containers_default_start.{key} says "
                f"{budget['containers_default_start'][key]}, counted {value}")
    if found["total_default_start"] > budget["ceiling"]:
        raise RenderError(
            f"default start needs {found['total_default_start']} MiB, "
            f"ceiling is {budget['ceiling']} MiB")


def check_references(topo: dict, global_services: list[dict], cell_services: list[dict]) -> None:
    """Every network, volume and service a service names must exist."""
    cells = topo["conventions"]["cells"]
    services: dict[str, dict] = {e["name"]: e for e in global_services}
    networks = {n["name"] for n in topo["global"]["networks"]}
    volumes = {v["name"] for v in topo["global"]["volumes"]}
    for cell, settings in cells.items():
        subs = cell_substitutions(cell, settings)
        services.update({e["name"]: e for e in _replace(copy.deepcopy(cell_services), subs)})
        networks |= {_replace(n["name"], subs) for n in topo["cell"]["networks"]}
        volumes |= {_replace(v["name"], subs) for v in topo["cell"]["volumes"]}
    for name, entry in services.items():
        for net in entry.get("networks") or []:
            if net not in networks:
                raise RenderError(f"{name}: network {net} is not defined")
        for vol in entry.get("volumes") or []:
            if vol["volume"] not in volumes:
                raise RenderError(f"{name}: volume {vol['volume']} is not defined")
        for other, condition in (entry.get("depends_on") or {}).items():
            if other not in services:
                raise RenderError(f"{name}: waits for {other}, which does not exist")
            if condition == "healthy" and not services[other].get("healthcheck"):
                raise RenderError(f"{name}: waits for {other} to be healthy, but it has no health check")
            if condition == "completed" and services[other]["kind"] != "job":
                raise RenderError(f"{name}: waits for {other} to complete, but it is not a job")
        mode = entry.get("network_mode") or ""
        if mode.startswith("service:") and mode.split(":", 1)[1] not in services:
            raise RenderError(f"{name}: shares the network of a service that does not exist")


def _document(parts: dict) -> str:
    return "\n".join(_emit(parts)) + "\n"


def identities_document(global_services: list[dict], cell_services: list[dict],
                        root: Path | None) -> str:
    """deploy/compose/identities.json: every identity that has a signing key (api/jobs.md,
    section 2). volumes-init makes one private key folder for each, keys-init one key pair.

    An identity is every name a container mounts as private/<name> of a keys volume (the
    "keys: own" shorthand or a listed sub-path), plus sys-<system> for every folder under
    systems/ in the repository.
    """
    names: set[str] = set()
    for entry in global_services + cell_services:
        plain = entry["name"][: -len("-<cell>")] if entry["name"].endswith("-<cell>") else entry["name"]
        if (entry.get("keys") or {}).get("own"):
            names.add((entry.get("env") or {}).get("IFP_SERVICE", plain))
        for vol in entry.get("volumes") or []:
            subpath = vol.get("subpath") or ""
            if vol["volume"].endswith("-keys") and subpath.startswith("private/"):
                names.add(subpath[len("private/"):])
    systems = (root / "systems") if root else None
    if systems and systems.is_dir():
        names.update(f"sys-{item.name}" for item in systems.iterdir() if item.is_dir())
    for name in names:
        if not re.fullmatch(r"[a-z][a-z0-9-]*", name):
            raise RenderError(f"identity {name!r} is not a plain name")
    return json.dumps({"identities": sorted(names)}, indent=2) + "\n"


def render(topology_path: Path, root: Path | None = None) -> dict[str, str]:
    """Return {relative path: file text} for every generated file.

    root is the repository root (for the folder systems/); None = no systems folder.
    """
    topo = load_topology(topology_path)
    conv = topo["conventions"]
    images = Images(topo)
    secrets = DemoSecrets(conv)
    if int(conv["image_builders"]["scale"]) != 0:
        raise RenderError("conventions.image_builders.scale must be 0: a builder never runs")
    files = conv["compose_files"]
    cells = conv["cells"]

    global_services = expand(topo["global"]["services"])
    cell_services = expand(topo["cell"]["services"])
    check_budget(topo, global_services, cell_services)
    check_references(topo, global_services, cell_services)

    names = [e["name"] for e in global_services + cell_services]
    doubles = sorted({n for n in names if names.count(n) > 1})
    if doubles:
        raise RenderError(f"service names used twice: {doubles}")

    bases = base_builders(topo)
    for image, job in bases.items():
        owner = [e for e in global_services if e["name"] == job]
        if not owner or owner[0].get("build") != image:
            raise RenderError(f"images.build_bases: job {job} must exist once and build {image}")

    global_doc = {
        "services": {
            **image_builders(global_services + cell_services, images, bases, conv),
            **{e["name"]: render_service(e, scope="global", conv=conv, images=images, bases=bases,
                                         secrets=secrets)
               for e in global_services},
        },
        "networks": render_networks(topo["global"]["networks"], conv["global_subnet_prefix"]),
        "volumes": render_volumes(topo["global"]["volumes"]),
    }
    cell_doc = {
        "services": {e["name"]: render_service(e, scope="cell", conv=conv, images=images,
                                               bases=bases, secrets=secrets)
                     for e in cell_services},
        "networks": render_networks(topo["cell"]["networks"], "<subnet_prefix>"),
        "volumes": render_volumes(topo["cell"]["volumes"]),
    }

    out: dict[str, str] = {}
    out[files["global"]] = _header(
        _GENERATED
        + ["The global part: what exists once, and one build-only service per image",
           f"({conv['image_builders']['prefix']}<name>, scale 0: it builds the image and never runs). The two base",
           "images are built by the jobs python-base and agent-runtime."]
        + _DEMO_NOTE
    ) + _document(global_doc)

    template_body = _document(cell_doc)
    placeholders = ", ".join(cell_substitutions("x", next(iter(cells.values()))))
    out[files["cell_template"]] = _header(
        _GENERATED
        + ["One cell, with placeholders. Not a Compose file to run: the renderer fills",
           f"in {placeholders}",
           "and writes one file per cell next to this one."]
        + _DEMO_NOTE
    ) + template_body

    rendered = {Path(p).name: p for p in files["cell_rendered"]}
    for cell, settings in cells.items():
        target = rendered.get(f"cell-{cell}.yaml")
        if target is None:
            raise RenderError(f"conventions.compose_files.cell_rendered has no file for cell {cell}")
        body = template_body
        for old, new in cell_substitutions(cell, settings).items():
            body = body.replace(old, new)
        out[target] = _header(
            _GENERATED
            + [f"Cell {cell} (region {cell.upper()}): {Path(files['cell_template']).name} with the",
               "placeholders filled in."]
            + _DEMO_NOTE
        ) + body

    out[files["identities"]] = identities_document(global_services, cell_services, root)

    for path, text in out.items():
        if path == files["cell_template"] or path == files["identities"]:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            code = line.split("  # ")[0] if not line.lstrip().startswith("#") else ""
            left = re.search(r"<[A-Za-z_]+>", code)
            if left:
                raise RenderError(f"{path}:{number}: placeholder {left.group(0)} was not filled in")
    return out


def main(argv: list[str] | None = None) -> int:
    root_default = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Render the Compose files from topology.yaml.")
    parser.add_argument("--root", type=Path, default=root_default, help="repository root")
    parser.add_argument("--topology", type=Path, help="default: <root>/docs/contracts/topology.yaml")
    parser.add_argument("--out", type=Path, help="write the files under this folder instead of <root>")
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if a file is stale")
    args = parser.parse_args(argv)

    topology = args.topology or args.root / "docs" / "contracts" / "topology.yaml"
    try:
        files = render(topology, args.root)
    except RenderError as error:
        print(f"render_compose: {error}", file=sys.stderr)
        return 2

    if args.check:
        stale = 0
        for rel, text in files.items():
            path = args.root / rel
            have = path.read_bytes().decode("utf-8") if path.exists() else ""
            if have != text:
                stale += 1
                print(f"STALE: {rel}", file=sys.stderr)
                diff = difflib.unified_diff(
                    have.splitlines(), text.splitlines(), f"{rel} (committed)", f"{rel} (rendered)",
                    lineterm="", n=1)
                for line in list(diff)[:40]:
                    print(line, file=sys.stderr)
        if stale:
            print("Render again: see deploy/README.md.", file=sys.stderr)
            return 1
        print(f"render_compose: {len(files)} files are up to date")
        return 0

    target = args.out or args.root
    for rel, text in files.items():
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))  # bytes: LF line endings on every host
        print(f"wrote {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
