"""`guided` mode: choose operations without a model (api/agent-runtime.md, section 7).

The question is compared with the agent's routing form (`questions/<agent>.json`, only the
entries that hold for this cell and wall scope) and with the names and descriptions of the
contract's operations, by shared words. A question equal to a test question takes that
entry's parameters; otherwise parameters come from identifiers written in the question.
"""

from __future__ import annotations

import json
import os
import re

FILE_DIRS = ("/app/generated", "/app/team/generated")
STOP = {"the", "and", "are", "was", "were", "what", "which", "who", "how", "this", "that", "with", "for",
        "from", "its", "into", "most", "does", "did", "has", "have", "of", "in", "is", "a", "an", "to",
        "it", "by", "on", "at", "do"}
MIN_SHARED_WORDS = 3
_MANDATE = re.compile(r"\bM-(EU|US)-(\d{3})\b")
_PORTFOLIO = re.compile(r"\bPRT-(EU|US)-M\d{3}\b")


def load(kind: str, agent: str) -> dict:
    """generated/<kind>/<agent>.json, from the image's generated folder or the team layer's."""
    for folder in FILE_DIRS:
        path = os.path.join(folder, kind, agent + ".json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
    raise FileNotFoundError(f"generated/{kind}/{agent}.json")


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in STOP}


def _norm(text: str) -> str:
    return " ".join(text.lower().split()).rstrip("?.! ")


def _fill(value, cell: str):
    if isinstance(value, str):
        return value.replace("{cell}", cell).replace("{CELL}", cell.upper())
    return value


def holding_entries(questions: dict, cell: str, wall_scope: str) -> list[dict]:
    out = []
    for entry in questions["questions"]:
        if "routing" not in entry["use"] or cell not in entry.get("cells", ["eu", "us"]):
            continue
        if wall_scope not in {f"{cell}-{slug}" for slug in entry["scopes"]}:
            continue
        out.append({"id": entry["id"], "question": _fill(entry["question"], cell),
                    "operation": entry["expect"]["operation"],
                    "parameters": {k: _fill(v, cell) for k, v in entry["expect"]["parameters"].items()}})
    return out


def _parameters_from_question(question: str, operation: dict) -> dict | None:
    """Identifiers written in the question; None if a required parameter stays empty."""
    found = {}
    for param in operation.get("parameters", []):
        value = None
        if param.get("class") == "ifp:Portfolio":
            literal = _PORTFOLIO.search(question)
            mandate = _MANDATE.search(question)
            if literal:
                value = literal.group(0)
            elif mandate:
                value = f"PRT-{mandate.group(1)}-M{mandate.group(2)}"
        if value is not None:
            found[param["name"]] = value
        elif param.get("required"):
            return None
    return found


def choose(question: str, questions: dict, contract: dict, cell: str, wall_scope: str,
           max_operations: int) -> list[tuple[str, dict]]:
    """[(operation, parameters)], best match first, at most `max_operations`."""
    entries = holding_entries(questions, cell, wall_scope)
    same = [e for e in entries if _norm(e["question"]) == _norm(question)]
    if same:
        return [(e["operation"], e["parameters"]) for e in same][:max_operations]
    asked = words(question)
    operations = {op["name"]: op for op in contract["operations"]}
    scores: dict[str, int] = {}
    for entry in entries:
        scores[entry["operation"]] = max(scores.get(entry["operation"], 0), len(asked & words(entry["question"])))
    for name, op in operations.items():
        own = len(asked & words(name.replace("_", " ") + " " + op.get("description", op.get("summary", ""))))
        scores[name] = max(scores.get(name, 0), own)
    chosen = []
    for name, score in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0])):
        if score < MIN_SHARED_WORDS or name not in operations:
            continue
        parameters = _parameters_from_question(question, operations[name])
        if parameters is not None:
            chosen.append((name, parameters))
        if chosen:
            break  # the best match only: several operations come from equal question texts
    return chosen[:max_operations]
