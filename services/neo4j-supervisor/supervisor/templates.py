"""The compiled templates baked into the image: the only Cypher a slot ever runs.

`generated/templates/<contract>/<operation>.json` (generated-layout.md 7.5) is copied into the
image at /opt/ifp/generated/templates. During the migration a compiled template carries Cypher
beside SPARQL (branch 43). The supervisor reads, per template:

    "cypher":     one statement (a string) or a list of statements run in order in ONE read
                  transaction; the rows of the last one are the answer (an algorithm template:
                  the projection, then the stream call with the mapping back to nodes)
    "parameters": [{"name": ..., "required": true|false, ...}]  the declared team parameters
    "engines":    optional; when present it must name "neo4j"

The template id is "<contract>/<operation>". A template without "cypher" is not in the release
for this engine (404). The supervisor binds the platform parameters itself, never from the
request: $_build_id, $_projection, $_wall_scope, $_region (from the assignment, which admission
check 6 has matched with the session) and $_graph (a fresh name per request). $deny is a request
parameter, accepted only by a template whose Cypher uses it, and then required.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re

from ifp_common.logging import log_event

_PART = re.compile(r"^[a-z_][a-z0-9_-]{0,62}$")
_ID = re.compile(r"^([a-z_][a-z0-9_-]{0,62})/([a-z_][a-z0-9_-]{0,62})$")
_PARAM = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_DENY = re.compile(r"\$deny\b")
_GRAPH = re.compile(r"\$_graph\b")
PLATFORM_CONTRACT = "_platform"
PLATFORM_PARAMETERS = ("_build_id", "_projection", "_wall_scope", "_region", "_graph")
MAX_ID_LENGTH = 200


@dataclasses.dataclass(frozen=True)
class Template:
    template_id: str
    contract: str
    statements: tuple[str, ...]
    declared: tuple[str, ...]      # every declared team parameter
    required: tuple[str, ...]      # the required ones
    uses_deny: bool
    uses_graph: bool               # an algorithm template: a projection named $_graph


class Release:
    """Every runnable template, read once at start."""

    def __init__(self, folder: str):
        self.folder = folder
        self.templates: dict[str, Template] = {}
        if not os.path.isdir(folder):
            log_event("templates_missing", "warning")
            return
        for contract in sorted(os.listdir(folder)):
            directory = os.path.join(folder, contract)
            if not _PART.fullmatch(contract) or not os.path.isdir(directory):
                continue
            for name in sorted(os.listdir(directory)):
                operation, ext = os.path.splitext(name)
                if ext != ".json" or not _PART.fullmatch(operation):
                    continue
                template = load_one(os.path.join(directory, name), contract, operation)
                if template is not None:
                    self.templates[template.template_id] = template
        log_event("templates_loaded", count=len(self.templates))

    def get(self, template_id: object) -> Template | None:
        if not isinstance(template_id, str) or len(template_id) > MAX_ID_LENGTH or not _ID.fullmatch(template_id):
            return None
        return self.templates.get(template_id)


def load_one(path: str, contract: str, operation: str) -> Template | None:
    """The template of one file, or None when it has no runnable Cypher (or is malformed)."""
    try:
        with open(path, encoding="utf-8") as handle:
            document = json.load(handle)
    except (OSError, ValueError):
        log_event("template_unreadable", "warning", template=f"{contract}/{operation}")
        return None
    if not isinstance(document, dict) or "cypher" not in document:
        return None
    engines = document.get("engines")
    if engines is not None and (not isinstance(engines, list) or "neo4j" not in engines):
        return None
    cypher = document["cypher"]
    statements = (cypher,) if isinstance(cypher, str) else tuple(cypher) if isinstance(cypher, list) else ()
    if not statements or not all(isinstance(s, str) and s.strip() for s in statements):
        log_event("template_malformed", "warning", template=f"{contract}/{operation}")
        return None
    declared, required = [], []
    for parameter in document.get("parameters") or []:
        name = parameter.get("name") if isinstance(parameter, dict) else None
        if not isinstance(name, str) or not _PARAM.fullmatch(name) or name == "deny":
            log_event("template_malformed", "warning", template=f"{contract}/{operation}")
            return None
        declared.append(name)
        if parameter.get("required", True):
            required.append(name)
    text = "\n".join(statements)
    return Template(
        template_id=f"{contract}/{operation}", contract=contract, statements=statements,
        declared=tuple(declared), required=tuple(required),
        uses_deny=bool(_DENY.search(text)), uses_graph=bool(_GRAPH.search(text)),
    )


def _scalar(value: object) -> bool:
    return value is None or isinstance(value, (str, bool, int, float))


def check_parameters(template: Template, parameters: object, max_deny: int) -> str | None:
    """None when the request's parameters fit the template; else the reason (logged, never
    with a value). Values are bound as parameters, never pasted into the text."""
    if not isinstance(parameters, dict):
        return "not_an_object"
    names = set(parameters)
    if any(not isinstance(n, str) or n.startswith("_") for n in names):
        return "platform_parameter"     # $_build_id and the others come from the supervisor only
    allowed = set(template.declared) | ({"deny"} if template.uses_deny else set())
    if names - allowed:
        return "undeclared_parameter"
    if set(template.required) - names:
        return "missing_parameter"
    if template.uses_deny:
        deny = parameters.get("deny")
        if not isinstance(deny, list):
            return "deny_missing"       # a traversal or an algorithm never runs without $deny
        if len(deny) > max_deny or not all(isinstance(d, str) and 0 < len(d) <= 256 for d in deny):
            return "deny_shape"
    for name in template.declared:
        if name not in parameters:
            continue
        value = parameters[name]
        if isinstance(value, list):
            if len(value) > 1000 or not all(_scalar(v) and not isinstance(v, list) for v in value):
                return "parameter_type"
        elif not _scalar(value):
            return "parameter_type"
        if isinstance(value, str) and len(value) > 4096:
            return "parameter_type"
    return None
