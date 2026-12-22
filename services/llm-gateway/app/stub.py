"""The transcript shown to a local model, and the `stub` backend (api/llm-gateway.md, 5.2, 7.1).

The stub never invents: its text is made only of the `statement` strings of the facts in the
transcript, each followed by its reference `[F<n>]`, in transcript order.
"""

from __future__ import annotations

import re

NOTHING_FOUND = "Nothing was found in this view."
_REF = re.compile(r"\[F(\d+)\]")


def prompt(system: str, question: str, envelopes: list[dict], operation_errors: list[dict],
           facts_per_envelope: int) -> tuple[dict, dict]:
    """The request the model gets, local route: the short form of each envelope (5.2).
    Fact references F<n> are numbered from 1 in the order facts enter the transcript.
    Returns (request, refs): refs maps each F<n> to its fact_id."""
    shown, n = [], 0
    for body in envelopes:
        facts = []
        for fact in body["facts"][:facts_per_envelope]:
            n += 1
            facts.append({"ref": f"F{n}", "fact_id": fact["fact_id"], "statement": fact["statement"]})
        shown.append({"operation": body["operation"]["name"], "facts": facts,
                      "more_facts_not_shown": max(0, len(body["facts"]) - facts_per_envelope)})
    messages = [{"role": "user", "content": question}]
    for item in shown:
        messages.append({"role": "user", "content": {
            "operation": item["operation"], "more_facts_not_shown": item["more_facts_not_shown"],
            "facts": [{"ref": f["ref"], "statement": f["statement"]} for f in item["facts"]]}})
    for error in operation_errors:
        messages.append({"role": "user", "content": "the operation was refused: " + error["error_code"]})
    refs = {f["ref"]: f["fact_id"] for item in shown for f in item["facts"]}
    return {"system": system, "messages": messages}, refs


def answer(request: dict) -> str:
    """The stub model: deterministic, from the transcript only."""
    parts = []
    for message in request["messages"]:
        content = message["content"]
        if isinstance(content, dict):
            parts.extend(f"{fact['statement']} [{fact['ref']}]" for fact in content["facts"])
    return " ".join(parts) if parts else NOTHING_FOUND


def renumber(text: str, refs: dict) -> dict:
    """[F<n>] -> [1], [2], ... in order of first use; unknown references are removed and counted."""
    markers: dict[str, int] = {}
    unresolved = 0

    def swap(match: re.Match) -> str:
        nonlocal unresolved
        ref = "F" + match.group(1)
        if ref not in refs:
            unresolved += 1
            return ""
        markers.setdefault(ref, len(markers) + 1)
        return f"[{markers[ref]}]"

    out = re.sub(r" {2,}", " ", _REF.sub(swap, text)).strip()
    citations = [{"marker": number, "fact_id": refs[ref]} for ref, number in markers.items()]
    return {"text": out, "citations": citations, "unresolved_citations": unresolved}
