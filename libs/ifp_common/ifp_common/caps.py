"""The platform caps, read from their one source (generated-layout.md, section 5; drawing 07).

    caps = load_caps(["local_facts_per_envelope", "local_prompt_budget_chars"])
    caps["local_facts_per_envelope"]  -> 12

The numbers are written once, in policy/caps.yaml. The compiler renders them into
generated/policy/data.json (key ifp.caps), which every image that needs a cap holds. A service
reads a cap from there and never from a setting of its own: so the policy engine, the gateway's
start check, the agent runtime and the query API read the same number.

A missing file, a missing cap or a value that is not a whole number of at least 1 stops the
start with one plain sentence (CapsProblem); a cap is never guessed.
"""

from __future__ import annotations

import json
import os

DEFAULT_POLICY_DATA = "/app/generated/policy/data.json"


class CapsProblem(Exception):
    """The caps cannot be read. The text names the file or the cap, never a key or a secret."""


def caps_from_policy_data(document: object, names, *, source: str = "policy/data.json") -> dict[str, int]:
    """The caps `names` from the content of generated/policy/data.json (with or without its top
    key "ifp")."""
    if isinstance(document, dict) and isinstance(document.get("ifp"), dict):
        document = document["ifp"]
    caps = document.get("caps") if isinstance(document, dict) else None
    if not isinstance(caps, dict):
        raise CapsProblem(f"{source} holds no caps")
    out: dict[str, int] = {}
    for name in names:
        value = caps.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise CapsProblem(f"{source} has no cap {name} (a whole number of at least 1, from policy/caps.yaml)")
        out[name] = value
    return out


def load_caps(names, path: str | None = None) -> dict[str, int]:
    """The caps `names` from the policy data file (default: /app/generated/policy/data.json)."""
    path = path or DEFAULT_POLICY_DATA
    try:
        with open(path, "rb") as handle:
            document = json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise CapsProblem(f"{path} is missing") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise CapsProblem(f"{path} cannot be read as JSON") from None
    return caps_from_policy_data(document, names, source=os.path.basename(os.path.dirname(path)) + "/"
                                 + os.path.basename(path))
