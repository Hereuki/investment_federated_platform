"""The read-only check of a free-form steward query (api/query-api.md, section 8, first step).

    check_steward_query(text) -> "select" | "ask"      raises QueryNotAllowed otherwise

The query is read token by token, as the SPARQL 1.1 grammar splits it (IRIs, strings with their
escapes, comments, variables, prefixed names, numbers, keywords, punctuation), so that a word
inside a string, an IRI or a comment is never taken for a keyword. Refused:

- anything that does not read as a sequence of SPARQL tokens: an open string, IRI, brace or
  parenthesis, a character SPARQL has no use for;
- a query form other than SELECT or ASK after the prologue (BASE, PREFIX): CONSTRUCT, DESCRIBE,
  or nothing;
- every keyword of the update language (INSERT, DELETE, LOAD, CLEAR, CREATE, DROP, COPY, MOVE,
  ADD, WITH, USING), wherever it stands;
- SERVICE (a federated call to another endpoint);
- a property path of unknown length: the modifiers * and + after a path element in a graph
  pattern. In an expression (FILTER, BIND, a function's arguments, the projection) * and + are
  arithmetic and allowed, and SELECT * is allowed.

The steward Ontop endpoint parses the query once more and refuses what Ontop cannot read
(422 sparql_rejected, which the instance answers as 422 query_not_allowed). This check needs no
third-party parser: the instance runs in 160 MiB.
"""

from __future__ import annotations

import re

MAX_QUERY_CHARS = 8000

UPDATE_WORDS = frozenset({"INSERT", "DELETE", "LOAD", "CLEAR", "CREATE", "DROP", "COPY", "MOVE", "ADD", "WITH",
                          "USING"})
FORBIDDEN_WORDS = UPDATE_WORDS | {"SERVICE"}

_TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<comment>\#[^\n]*)
  | (?P<iri><[^<>"{}|^`\\\s]*>)
  | (?P<string>'''(?:[^'\\]|\\.|'(?!''))*'''|\"\"\"(?:[^"\\]|\\.|"(?!""))*\"\"\"|'(?:[^'\\\n\r]|\\.)*'|"(?:[^"\\\n\r]|\\.)*")
  | (?P<var>[?$][A-Za-z0-9_\u00B7-\uFFFF]+)
  | (?P<pname>(?:[A-Za-z][\w\-.]*)?:(?:[\w\-.:%\u00B7-\uFFFF]|\\[\-_~.!$&'()*+,;=/?#@%])*)
  | (?P<lang>@[A-Za-z]+(?:-[A-Za-z0-9]+)*)
  | (?P<number>[+-]?(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?))
  | (?P<blank>_:[\w\-.]+)
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>\^\^|&&|\|\||!=|<=|>=|[{}()\[\].,;*+?/|^!=<>\-])
""", re.VERBOSE)


class QueryNotAllowed(Exception):
    """The query is not one read-only SELECT or ASK. str() names the rule, never the query."""


def tokens(text: str) -> list[tuple[str, str]]:
    """The query as (kind, text) pairs, without white space and comments."""
    out: list[tuple[str, str]] = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise QueryNotAllowed("the query does not read as SPARQL")
        kind = match.lastgroup
        if kind not in ("space", "comment"):
            out.append((kind, match.group()))
        position = match.end()
    return out


def _form(items: list[tuple[str, str]]) -> tuple[str, int]:
    """The query form after the prologue, and the index of its keyword."""
    index = 0
    while index < len(items):
        kind, text = items[index]
        word = text.upper() if kind == "word" else None
        if word == "BASE" and index + 1 < len(items) and items[index + 1][0] == "iri":
            index += 2
        elif (word == "PREFIX" and index + 2 < len(items) and items[index + 1][0] == "pname"
              and items[index + 1][1].endswith(":") and items[index + 2][0] == "iri"):
            index += 3
        else:
            break
    if index >= len(items) or items[index][0] != "word" or items[index][1].upper() not in ("SELECT", "ASK"):
        raise QueryNotAllowed("only a SELECT or an ASK query is allowed")
    return items[index][1].lower(), index


def check_steward_query(text: str) -> str:
    if not isinstance(text, str) or not 1 <= len(text) <= MAX_QUERY_CHARS:
        raise QueryNotAllowed("the query has 1 to 8000 characters")
    items = tokens(text)
    form, start = _form(items)
    for kind, value in items:
        if kind == "word" and value.upper() in FORBIDDEN_WORDS:
            raise QueryNotAllowed("an update or a federated call is not allowed")
    # The contexts: "select" (the projection of a SELECT, before its first brace), "group" (a
    # graph pattern, between braces), "path" (parentheses inside a graph pattern: a path or a
    # collection), "expr" (the parentheses of an expression).
    stack = ["select"]
    previous: tuple[str, str] | None = None
    for kind, value in items[start + 1:]:
        context = stack[-1]
        if value == "{":
            stack.append("group")
        elif value == "}":
            if stack.pop() != "group" or not stack:
                raise QueryNotAllowed("the braces do not match")
        elif value == "(":
            expression = context in ("expr", "select") or (
                previous is not None and previous[0] == "word" and previous[1] != "a")
            stack.append("expr" if expression else "path")
        elif value == ")":
            if stack.pop() not in ("expr", "path") or not stack:
                raise QueryNotAllowed("the parentheses do not match")
        elif value in ("*", "+") and kind == "op" and context in ("group", "path") and previous is not None and (
                previous[0] in ("iri", "pname") or previous == ("word", "a") or previous[1] == ")"):
            raise QueryNotAllowed("a property path of unknown length is not allowed")
        previous = (kind, value)
    if stack != ["select"]:
        raise QueryNotAllowed("the braces or parentheses do not match")
    return form
