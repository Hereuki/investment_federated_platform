"""`guided` mode: choose the operations of a run without a model (api/agent-runtime.md, 7).

    choices = choose(team, question, cell="eu", scope="m001", cross_region=False, limit=4, time_mode="latest")

1. Only routing entries that hold here count: `use` has `routing`, the cell is in the entry's
   `cells` and the container's scope is in its `scopes` (ifp_common.questions.holds_here).
2. The same question (NFC, trimmed, spaces folded, case folded, the closing ".", "?" or "!" left
   out) as an entry: the operations of
   every such entry, with that entry's parameters. Nothing is guessed. Among those entries, the
   ones whose `time` is the run's time mode (the session token's `tp.mode`: `latest` or
   `fixed`) are taken; when none of them is, all are taken (generated-layout.md 4.5, branch 39:
   the latest-price question for an earlier date reads closing prices, `trading-q3-fixed`).
3. Otherwise shared words: every operation of the contract scores the most words it shares
   with the question, through its routing entries and its tool's name and description. Plain
   variants are the same word (branch 39): a trailing "s" or "es" is left out when the word is
   compared, so "issuers" shares a word with "issuer" (forms()). The best
   score wins (ties: all of them), if at least MIN_SHARED words are shared. Each required
   parameter is taken literally from the question: a word holding a digit that fits the
   parameter's pattern (or enum) and, when the parameter's description gives an example, has
   the example's prefix (PRT for PRT-EU-M001). An operation whose parameters cannot all be
   filled that way is named in `lookups`: the runtime may ask `semantic_search` for an
   identifier, when the contract lists it (resolve()), and otherwise drops the operation.
4. With `cross_region`, each chosen total (`aggregate: true`) is followed by its
   `__other_region` form with the same parameters; if no total was chosen, the best-matching
   total of the contract and its other form are added. Everything counts toward `limit`.

The module is pure: no call, no file, no state. The question is never logged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from ifp_common.questions import fill_cell, holds_here

from app.team import OTHER_REGION, Team

MIN_SHARED = 2
_WORD = re.compile(r"[a-z0-9]+")
# Common words that say nothing about an operation; the gateway's stub model leaves out the same.
STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "each", "every", "for", "from", "give", "given", "in", "is",
    "it", "its", "of", "on", "one", "or", "the", "this", "that", "to", "what", "which", "with", "how", "me",
    "returns", "return", "s", "do", "does", "did", "has", "have", "i", "we", "our", "my", "show", "tell", "list",
    "please", "there", "these", "those", "than", "then", "into", "about", "over", "all", "any", "much", "many",
})
_TOKEN_EDGE = ".,;:!?\"'()[]{}<>"
_EXAMPLE = re.compile(r"for example ([A-Za-z0-9._-]+)")


@dataclass(frozen=True)
class Choice:
    operation: str  # a tool name of the contract (an __other_region form included)
    parameters: dict
    reason: str  # "same_question", "shared_words", "lookup" or "cross_region": no text of the question


@dataclass
class Plan:
    choices: list[Choice] = field(default_factory=list)
    lookups: list[tuple[str, str]] = field(default_factory=list)  # (operation, parameter) needing an id


def normalise(text: str) -> str:
    """NFC, spaces folded, case folded, and (branch 39) the closing marks of a sentence left out,
    so "Count all funds" and "count all funds ?" are the same question."""
    folded = " ".join(unicodedata.normalize("NFC", text).split()).casefold()
    return folded.rstrip(" .?!")


def words(text: str) -> set[str]:
    return {word for word in _WORD.findall(text.lower()) if word not in STOP}


def forms(word: str) -> set[str]:
    """The word and its plain variants without a trailing "s" or "es" (branch 39): "issuers"
    -> {issuers, issuer}, "classes" -> {classes, classe, class}. Short words (three letters or
    fewer) and words ending in "ss" are kept as they are."""
    out = {word}
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        out.add(word[:-1])
        if word.endswith("es"):
            out.add(word[:-2])
    return out


def shared(asked: set[str], other: set[str]) -> int:
    """How many words of the question share a form with a word of the other text."""
    known = set().union(*(forms(word) for word in other)) if other else set()
    return sum(1 for word in asked if forms(word) & known)


def tokens(question: str) -> list[str]:
    """The words of the question as written, without surrounding punctuation."""
    out = []
    for raw in question.split():
        token = raw.strip(_TOKEN_EDGE)
        if token:
            out.append(token)
    return out


def _prefix(identifier: str) -> str:
    return identifier.split("-", 1)[0]


def example_of(prop: dict) -> str | None:
    found = _EXAMPLE.search(prop.get("description") or "")
    return found.group(1) if found else None


def fits(value: str, prop: dict) -> bool:
    """A value the parameter's schema accepts (string type, enum, pattern, length)."""
    enum = prop.get("enum")
    if isinstance(enum, list):
        return value in enum
    types = prop.get("type") if isinstance(prop.get("type"), list) else [prop.get("type")]
    if "string" not in types:
        return False
    if len(value) < int(prop.get("minLength", 0)) or len(value) > int(prop.get("maxLength", 10_000)):
        return False
    pattern = prop.get("pattern")
    if pattern is not None:
        try:
            if re.search(pattern, value) is None:
                return False
        except re.error:
            return False
    return True


def identifier_for(prop: dict, question_tokens: list[str], used: set[str]) -> str | None:
    """A value for one parameter, taken literally from the question (step 3), or None."""
    if isinstance(prop.get("enum"), list):
        for token in question_tokens:
            if token in prop["enum"] and token not in used:
                return token
        return None
    example = example_of(prop)
    for token in question_tokens:
        if token in used or not any(ch.isdigit() for ch in token):
            continue
        if example is not None and _prefix(token) != _prefix(example):
            continue
        if fits(token, prop):
            return token
    return None


def fill_from_question(schema: dict, question: str) -> tuple[dict, list[str]]:
    """(parameters taken from the question, names of required parameters that could not be)."""
    properties = schema.get("properties") or {}
    question_tokens, used, parameters, missing = tokens(question), set(), {}, []
    for name in schema.get("required") or []:
        value = identifier_for(properties.get(name) or {}, question_tokens, used)
        if value is None:
            missing.append(name)
            continue
        parameters[name] = value
        used.add(value)
    return parameters, missing


def routing_entries(team: Team, cell: str, scope: str) -> list[dict]:
    """The routing entries that hold in this container, with {cell} and {CELL} filled."""
    out = []
    for entry in team.questions:
        if "routing" not in (entry.get("use") or []):
            continue
        if not holds_here(entry, cell, scope):
            continue
        out.append(fill_cell(entry, cell))
    return out


def scores(team: Team, question: str, entries: list[dict]) -> dict[str, int]:
    """Shared words per template operation of the contract (not the platform operations)."""
    asked = words(question)
    out = {operation: 0 for operation in team.operations}
    for operation in team.operations:
        tool = team.tools.get(operation)
        if tool is not None:
            out[operation] = shared(asked, words(operation.replace("_", " ")) | words(tool.description))
    for entry in entries:
        operation = entry["expect"]["operation"]
        if operation not in out:
            continue  # a platform operation's entry: chosen only by the same question (step 2)
        out[operation] = max(out[operation], shared(asked, words(entry["question"])))
    return out


def same_time(same: list[dict], time_mode: str) -> list[dict]:
    """Step 2: of the entries with the same question, those written for the run's time mode;
    all of them when none is."""
    matching = [entry for entry in same if entry.get("time", "latest") == time_mode]
    return matching or same


def choose(team: Team, question: str, *, cell: str, scope: str, cross_region: bool, limit: int,
           time_mode: str = "latest") -> Plan:
    """The operations of a guided run (steps 1 to 4 above)."""
    plan = Plan()
    entries = routing_entries(team, cell, scope)
    asked = normalise(question)
    same = same_time([entry for entry in entries if normalise(entry["question"]) == asked], time_mode)
    if same:
        seen = set()
        for entry in same:
            key = (entry["expect"]["operation"], tuple(sorted(entry["expect"].get("parameters", {}).items())))
            if key in seen:
                continue
            seen.add(key)
            plan.choices.append(Choice(entry["expect"]["operation"], dict(entry["expect"].get("parameters", {})),
                                       "same_question"))
    else:
        scored = scores(team, question, entries)
        best = max(scored.values(), default=0)
        if best >= MIN_SHARED:
            for operation in sorted(scored, key=lambda name: (-scored[name], name)):
                if scored[operation] != best:
                    break
                parameters, missing = fill_from_question(team.tools[operation].input_schema, question)
                if missing:
                    for name in missing:
                        plan.lookups.append((operation, name))
                    continue
                plan.choices.append(Choice(operation, parameters, "shared_words"))
    if cross_region:
        _add_other_region(team, question, entries, plan)
    plan.choices = plan.choices[:limit]
    return plan


def _add_other_region(team: Team, question: str, entries: list[dict], plan: Plan) -> None:
    chosen_totals = [choice for choice in plan.choices if team.operations.get(choice.operation)]
    if not chosen_totals:
        totals = [operation for operation, aggregate in team.operations.items() if aggregate]
        if not totals:
            return
        scored = scores(team, question, entries)
        best = sorted(totals, key=lambda name: (-scored[name], name))[0]
        parameters, missing = fill_from_question(team.tools[best].input_schema, question)
        if missing:
            return
        added = Choice(best, parameters, "cross_region")
        plan.choices.append(added)
        chosen_totals = [added]
    out: list[Choice] = []
    for choice in plan.choices:
        out.append(choice)
        if choice in chosen_totals:
            out.append(Choice(choice.operation + OTHER_REGION, dict(choice.parameters), "cross_region"))
    plan.choices = out


def resolve(plan: Plan, team: Team, question: str, envelopes: list[dict]) -> list[Choice]:
    """Choices for the operations of `plan.lookups`, with identifiers found in the facts of
    `semantic_search` envelopes: a fact's subject id (or an entity value) that fits the
    parameter. Every required parameter must be filled; nothing is guessed."""
    found: list[Choice] = []
    candidates: list[str] = []
    for envelope in envelopes:
        for fact in ((envelope or {}).get("body") or {}).get("facts") or []:
            subject = (fact.get("subject") or {}).get("id")
            if isinstance(subject, str):
                candidates.append(subject)
            refs = (fact.get("values") or {}).get("refs")
            if isinstance(refs, str):
                candidates.extend(part.split("/", 1)[-1] for part in refs.split())
    operations = []
    for operation, _ in plan.lookups:
        if operation not in operations:
            operations.append(operation)
    for operation in operations:
        schema = team.tools[operation].input_schema
        parameters, missing = fill_from_question(schema, question)
        properties = schema.get("properties") or {}
        for name in missing:
            prop = properties.get(name) or {}
            example = example_of(prop)
            value = next((c for c in candidates if c not in parameters.values() and fits(c, prop)
                          and (example is None or _prefix(c) == _prefix(example))), None)
            if value is None:
                break
            parameters[name] = value
        else:
            found.append(Choice(operation, parameters, "lookup"))
    return found


def lookup_parameters(team: Team, question: str) -> dict | None:
    """The parameters of the semantic_search call that looks for a name of the question, or
    None when the contract does not list semantic_search. The text is the question's words
    without the common ones; it goes only to the query API, inside this run."""
    if "semantic_search" not in team.platform_operations or "semantic_search" not in team.tools:
        return None
    text = " ".join(token for token in tokens(question) if token.lower() not in STOP)[:500]
    if not text:
        return None
    parameters: dict = {"text": text}
    properties = team.tools["semantic_search"].input_schema.get("properties") or {}
    if "limit" in properties:
        parameters["limit"] = 5
    return parameters
