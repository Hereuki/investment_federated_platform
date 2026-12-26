"""Guard 1 of steward mode: the closed clause list (drawing 07, "Supervisor, steward mode").

A steward's free-form Cypher passes only if every clause in it is one of

    MATCH, OPTIONAL MATCH, WHERE, WITH, UNWIND, RETURN, ORDER BY, SKIP, LIMIT
    and the subquery expressions EXISTS { }, COUNT { }, COLLECT { }

and it starts with a reading clause. Everything else is refused before any text reaches Neo4j:
the EXPLAIN, PROFILE and CYPHER prefixes, every write clause by name, LOAD CSV, every CALL
(procedures and subqueries, dbms.* included), USE, SHOW, TERMINATE, UNION and every
administration command.

Branch 40 measured why this guard carries the barrier alone for some commands (left-out item 24,
decided 2026-12-25; runbook 3.6, NSF-01 and NSF-02): Neo4j reports SHOW TRANSACTIONS, TERMINATE
TRANSACTIONS and SHOW SETTINGS as query type "r", runs them and CALL dbms.* in READ sessions, and
the procedure allow-list cannot remove built-in procedures. So guards 2 and 3 do not stop them.

How it is built (fail closed at every step):

- The lexer below reads the text the way Neo4j's lexer does for strings, quoted names and
  comments, and refuses what it cannot read: an unterminated string, name or comment; a
  character outside a string literal or a quoted name that is not printable ASCII (Neo4j treats
  some Unicode characters as white space or line ends; a comment hiding a clause behind one is
  refused instead); Unicode quotation marks anywhere; a semicolon (one statement only).
- Every word in clause position is checked against the closed list. A word is in clause position
  unless it is glued to a "." after a name (a property key: n.set) or is a parameter ($limit).
  So a variable or map key named like a refused clause word is refused too: fail closed.
- When the compiler's shared Cypher parser (branch 43, ifp_common.cypher) is in the image, the
  text must ALSO parse there and every clause of its syntax tree must be on the list. Both must
  pass. The adapter is clauses_from_shared_parser() below; it names the interface it needs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

ALLOWED_CLAUSES = ("MATCH", "OPTIONAL MATCH", "WHERE", "WITH", "UNWIND", "RETURN", "ORDER BY", "SKIP", "LIMIT")
SUBQUERY_EXPRESSIONS = frozenset({"EXISTS", "COUNT", "COLLECT"})
FIRST_CLAUSES = frozenset({"MATCH", "OPTIONAL", "WITH", "UNWIND", "RETURN"})

# Every clause or command word of Cypher 5 (Neo4j 5.26) that is not on the list, the GQL words of
# later Cypher versions, and the words of every administration command. A word here, in clause
# position, refuses the text. WHEN, THEN, ELSE, END (CASE expressions), AND, OR, XOR, NOT, IN,
# IS, NULL, AS, DISTINCT, ASC, DESC, CONTAINS, STARTS, ENDS (STARTS WITH) are expression words and
# allowed.
REFUSED_WORDS = frozenset({
    # prefixes
    "EXPLAIN", "PROFILE", "CYPHER",
    # writes
    "CREATE", "MERGE", "SET", "DELETE", "DETACH", "NODETACH", "REMOVE", "FOREACH", "INSERT",
    # import, procedures, subqueries, graphs
    "LOAD", "CSV", "PERIODIC", "CALL", "YIELD", "USE", "UNION", "FINISH", "USING",
    # administration and introspection
    "SHOW", "TERMINATE", "GRANT", "DENY", "REVOKE", "DROP", "ALTER", "RENAME", "START", "STOP",
    "ENABLE", "DEALLOCATE", "REALLOCATE", "DRYRUN",
    # GQL clauses of later versions
    "FILTER", "LET", "NEXT",
})

_UNICODE_QUOTES = frozenset("\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u2032\u2033\u2035\u2036"
                            "\u02bb\u02bc\u02bd\uff02\uff07\uff40\u00b4")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_NUMBER = re.compile(r"(?:0x[0-9A-Fa-f]+|0o[0-7]+|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")
_PARAM = re.compile(r"\$(?:[A-Za-z_][A-Za-z0-9_]*|\d+)")
_PUNCT2 = ("..", "<>", "<=", ">=", "=~", "->", "<-", "+=")


# The log's reason codes of guard 1 (api/neo4j-supervisor.md, 6.2): a text the lexer or the
# parser cannot read is parse_failed; a clause off the list is clause_not_allowed.
PARSE_RULES = frozenset({"not_text", "nul_character", "unicode_quote", "unterminated_comment", "unterminated_string",
                         "unterminated_name", "character_not_allowed", "unreadable", "parameter_not_allowed",
                         "syntax", "shared_parser_interface", "shared_parser_failed", "empty", "too_long"})


class Refused(Exception):
    """The text is not allowed. `rule` is a short code for the log (never the text); `reason`
    is the contract's code: clause_not_allowed or parse_failed."""

    def __init__(self, rule: str, word: str | None = None):
        super().__init__(rule)
        self.rule = rule
        self.word = word
        self.reason = "parse_failed" if rule in PARSE_RULES else "clause_not_allowed"


@dataclass(frozen=True)
class Token:
    kind: str        # ident, number, param, string, name (quoted), punct
    text: str
    glued: bool      # no white space or comment between this token and the one before


@dataclass(frozen=True)
class Checked:
    clauses: tuple[str, ...]   # the clause words found, in order (for the log and the tests)
    parser: str                # "lexer" or "lexer+shared-parser"


def tokens(text: str) -> list[Token]:
    """The tokens of one Cypher text, comments dropped. Raises Refused for anything unreadable."""
    if not isinstance(text, str):
        raise Refused("not_text")
    if "\x00" in text:
        raise Refused("nul_character")
    if any(ch in _UNICODE_QUOTES for ch in text):
        raise Refused("unicode_quote")
    out: list[Token] = []
    i, n, glued = 0, len(text), False
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            glued = False
            continue
        if text.startswith("//", i):
            end = i + 2
            while end < n and text[end] not in "\r\n":
                if not _plain_ascii(text[end]):
                    raise Refused("character_not_allowed")
                end += 1
            i, glued = end, False
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise Refused("unterminated_comment")
            if not all(_plain_ascii(c) or c in "\r\n\t" for c in text[i + 2:end]):
                raise Refused("character_not_allowed")
            i, glued = end + 2, False
            continue
        if ch in "'\"":
            j = i + 1
            while True:
                if j >= n:
                    raise Refused("unterminated_string")
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == ch:
                    break
                j += 1
            out.append(Token("string", text[i:j + 1], glued))
            i, glued = j + 1, True
            continue
        if ch == "`":
            j = i + 1
            while True:
                end = text.find("`", j)
                if end < 0:
                    raise Refused("unterminated_name")
                if end + 1 < n and text[end + 1] == "`":   # `` inside a quoted name
                    j = end + 2
                    continue
                break
            out.append(Token("name", text[i:end + 1], glued))
            i, glued = end + 1, True
            continue
        if not _plain_ascii(ch):
            raise Refused("character_not_allowed")
        if ch == ";":
            raise Refused("more_than_one_statement")
        if ch == "$":
            match = _PARAM.match(text, i)
            if match is None:
                if text.startswith("$`", i):
                    raise Refused("parameter_not_allowed")
                raise Refused("unreadable")
            out.append(Token("param", match.group(), glued))
            i, glued = match.end(), True
            continue
        match = _IDENT.match(text, i)
        if match:
            out.append(Token("ident", match.group(), glued))
            i, glued = match.end(), True
            continue
        match = _NUMBER.match(text, i)
        if match:
            out.append(Token("number", match.group(), glued))
            i, glued = match.end(), True
            continue
        two = text[i:i + 2]
        if two in _PUNCT2:
            out.append(Token("punct", two, glued))
            i, glued = i + 2, True
            continue
        out.append(Token("punct", ch, glued))
        i, glued = i + 1, True
    return out


def _plain_ascii(ch: str) -> bool:
    return " " <= ch <= "~"


def _property_key(toks: list[Token], index: int) -> bool:
    """True if the word at `index` is a property key: glued to a "." that is glued to a name, a
    quoted name, a closing bracket or (map projections) an opening brace or a comma."""
    if index < 2 or not toks[index].glued:
        return False
    dot = toks[index - 1]
    if dot.kind != "punct" or dot.text != ".":
        return False
    before = toks[index - 2]
    if before.kind == "number":
        return False
    if not dot.glued:
        return before.kind == "punct" and before.text in ("{", ",")
    return before.kind in ("ident", "name") or (before.kind == "punct" and before.text in (")", "]", "}", "{", ","))


def _balanced(toks: list[Token]) -> None:
    """Brackets open and close in order: a text with (, [ or { left open, or closed by the wrong
    one, cannot parse (ONT-73c is refused here before EXPLAIN runs)."""
    pairs, stack = {")": "(", "]": "[", "}": "{"}, []
    for token in toks:
        if token.kind != "punct":
            continue
        if token.text in "([{":
            stack.append(token.text)
        elif token.text in pairs:
            if not stack or stack.pop() != pairs[token.text]:
                raise Refused("unreadable")
    if stack:
        raise Refused("unreadable")


def check_lexer(text: str) -> tuple[str, ...]:
    """The lexer half of guard 1. Returns the clause words found; raises Refused."""
    toks = tokens(text)
    if not toks:
        raise Refused("empty")
    head = toks[0]
    if head.kind != "ident" or head.text.upper() not in FIRST_CLAUSES:
        word = head.text.upper() if head.kind == "ident" else None
        if word in REFUSED_WORDS:
            raise Refused("clause_not_allowed", word)
        raise Refused("must_start_with_a_reading_clause", word)
    _balanced(toks)
    clauses: list[str] = []
    for index, token in enumerate(toks):
        if token.kind == "punct" and token.text == "." and index > 0 and toks[index - 1].kind == "number" and token.glued:
            raise Refused("unreadable")
        if token.kind != "ident" or _property_key(toks, index):
            continue
        word = token.text.upper()
        if word in REFUSED_WORDS:
            raise Refused("clause_not_allowed", word)
        nxt = toks[index + 1].text.upper() if index + 1 < len(toks) else ""
        if word == "OPTIONAL":
            if nxt != "MATCH":
                raise Refused("clause_not_allowed", "OPTIONAL")
            clauses.append("OPTIONAL MATCH")
        elif word == "MATCH":
            if not (index > 0 and toks[index - 1].kind == "ident" and toks[index - 1].text.upper() == "OPTIONAL"):
                clauses.append("MATCH")
        elif word == "ORDER":
            if nxt != "BY":
                raise Refused("clause_not_allowed", "ORDER")
            clauses.append("ORDER BY")
        elif word in ("WHERE", "WITH", "UNWIND", "RETURN", "SKIP", "LIMIT"):
            if word == "WITH" and index > 0 and toks[index - 1].kind == "ident" \
                    and toks[index - 1].text.upper() in ("STARTS", "ENDS"):
                pass                                   # STARTS WITH / ENDS WITH: an operator
            else:
                clauses.append(word)
        elif word in SUBQUERY_EXPRESSIONS and nxt == "{":
            clauses.append(word + " {}")
    return tuple(clauses)


# ------------------------------------------------------------------ the shared parser (branch 43)


def clauses_from_shared_parser(text: str) -> tuple[str, ...] | None:
    """The clauses of `text` from the compiler's shared Cypher parser, or None when the image
    does not hold it yet.

    The interface this adapter needs from branch 43 (delivery plan, 43: "one module that the
    compiler and the steward-mode supervisor share"; proposed in libs/ifp_common/):

        ifp_common.cypher.clauses(text: str) -> list[str]
            every clause of the one statement in `text`, nested ones included (inside EXISTS,
            COUNT and COLLECT subquery expressions), as upper-case names: "MATCH",
            "OPTIONAL MATCH", "WHERE", "WITH", "UNWIND", "RETURN", "ORDER BY", "SKIP",
            "LIMIT", "CALL", "CREATE", "SHOW", "USE", "EXPLAIN", ... (prefixes count as
            clauses); subquery expressions as "EXISTS {}", "COUNT {}", "COLLECT {}".
        ifp_common.cypher.CypherSyntaxError
            raised for a text that does not parse, or holds more than one statement.

    Until integration/phase-h this is a thin adapter: if the module is absent the lexer stands
    alone. If the module is there but does not offer this interface, everything is refused.
    Integration/phase-h added clauses() to ifp_common.cypher (cypher/outline.py) on branch 43's
    parse(); a form that parser leaves out raises its CypherRefused (shared_parser_refused,
    reason clause_not_allowed), so the steward route accepts no more than the closed grammar.
    """
    try:
        from ifp_common import cypher as shared  # type: ignore[attr-defined]
    except ImportError:
        return None
    clauses = getattr(shared, "clauses", None)
    syntax_error = getattr(shared, "CypherSyntaxError", None)
    if not callable(clauses) or not (isinstance(syntax_error, type) and issubclass(syntax_error, Exception)):
        raise Refused("shared_parser_interface")
    # Branch 43's parser also refuses forms off its closed grammar (CALL, a map projection, ...)
    # with CypherRefused: a clause or form not allowed, not a crash.
    refused_error = getattr(shared, "CypherRefused", None)
    try:
        found = clauses(text)
    except syntax_error:
        raise Refused("syntax") from None
    except Exception as error:
        if isinstance(refused_error, type) and isinstance(error, refused_error):
            raise Refused("shared_parser_refused") from None
        raise Refused("shared_parser_failed") from None
    if not isinstance(found, (list, tuple)) or not all(isinstance(c, str) for c in found):
        raise Refused("shared_parser_interface")
    return tuple(c.upper() for c in found)


_SHARED_ALLOWED = frozenset(ALLOWED_CLAUSES) | {w + " {}" for w in SUBQUERY_EXPRESSIONS}


def check(text: str, *, max_chars: int = 8000) -> Checked:
    """Guard 1. Raises Refused; returns the clauses found when the text passes."""
    if not isinstance(text, str) or not text.strip():
        raise Refused("empty")
    if len(text) > max_chars:
        raise Refused("too_long")
    found = check_lexer(text)
    shared = clauses_from_shared_parser(text)
    if shared is None:
        return Checked(found, "lexer")
    if not shared:
        raise Refused("shared_parser_interface")
    for clause in shared:
        if clause not in _SHARED_ALLOWED:
            raise Refused("clause_not_allowed", clause)
    if shared[0] not in ("MATCH", "OPTIONAL MATCH", "WITH", "UNWIND", "RETURN"):
        raise Refused("must_start_with_a_reading_clause", shared[0])
    return Checked(found, "lexer+shared-parser")
