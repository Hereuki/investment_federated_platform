"""Filling a compiled template the way the query API and the builder will (tokens.md, 8.11).

The real routine is ifp_common.templates.fill, which the query API branch writes. This copy
follows the encoder table of generated-layout.md, 4.4, so that the tests can prove that every
compiled template is a valid query once its slots hold values.
"""

from __future__ import annotations

import re

ID = "https://ifp.example/id/"
XSD = "http://www.w3.org/2001/XMLSchema#"
SLOT_RE = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")
SAMPLE = {"entity": "SAMPLE-0001", "string": "sample text", "integer": 1, "decimal": "1.5", "date": "2026-01-31",
          "dateTime": "2026-01-31T00:00:00Z", "boolean": True}


def _string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escaped}"'


def encode(parameter: dict, value) -> str:
    kind = parameter["encoder"]
    if kind == "entity":
        return f"<{ID}{parameter['class']}/{value}>"
    if kind in ("string", "enum"):
        return _string(value)
    if kind == "boolean":
        return "true" if value else "false"
    return f'"{value}"^^<{XSD}{kind}>'


def fill(template: dict, parameters: dict, platform: dict) -> str:
    by_name = {p["name"]: p for p in template["parameters"]}

    def replace(match):
        name = match.group(1)
        if name in platform:
            return _string(platform[name])
        return encode(by_name[name], parameters[name])

    return SLOT_RE.sub(replace, template["sparql"])


def sample_parameters(template: dict) -> dict:
    return {p["name"]: (p["values"][0] if p["encoder"] == "enum" else SAMPLE[p["encoder"]]) for p in template["parameters"]}


PLATFORM = {"_build_id": "b_" + "0" * 32, "_projection": "risk", "_wall_scope": "eu-m001", "_region": "EU"}
