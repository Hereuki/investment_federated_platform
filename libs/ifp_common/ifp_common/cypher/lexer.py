"""The tokens of a Cypher text (the closed subset of `ifp_common.cypher`).

Anything the lexer does not know is a syntax error: unquoted names are ASCII letters, digits and
`_`; white space is ASCII white space; numbers are decimal (no hex, no octal, no `.5`); a string
escape that is not one of Cypher's is refused. Being stricter than Neo4j is the point: a text
this lexer reads is read the same way by Neo4j, and a text it cannot read is refused.
"""

from __future__ import annotations

from dataclasses import dataclass

from .errors import CypherSyntaxError

# Kinds of token.
NAME = "name"          # an unquoted name (keywords too; compared case-insensitively)
QNAME = "qname"        # a `quoted` name
STRING = "string"
INTEGER = "integer"
FLOAT = "float"
PARAM = "param"        # $name; the value is the name
PUNCT = "punct"
EOF = "eof"

# Punctuation, longest first. "<-" and "->" are NOT single tokens: in Cypher "1<-1" is "1 < -1",
# and an arrow may have white space inside ("< -"), so arrows are read from "<", "-" and ">".
_PUNCT = ("<>", "<=", ">=", "=~", "..", "!=", "||",
          "(", ")", "[", "]", "{", "}", ",", ":", ";", ".", "|", "+", "-", "*", "/", "%", "^", "=", "<", ">",
          "&", "!", "?")
_ESCAPES = {"\\": "\\", "'": "'", '"': '"', "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_WHITE = " \t\r\n\f\v"


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    pos: int

    def is_word(self, *words: str) -> bool:
        """An unquoted name equal to one of `words`, case ignored."""
        return self.kind == NAME and self.value.upper() in words

    def is_punct(self, *marks: str) -> bool:
        return self.kind == PUNCT and self.value in marks


def _name_start(char: str) -> bool:
    return char == "_" or ("a" <= char <= "z") or ("A" <= char <= "Z")


def _name_char(char: str) -> bool:
    return _name_start(char) or ("0" <= char <= "9")


def tokenize(text: str) -> list[Token]:
    if not isinstance(text, str):
        raise CypherSyntaxError("the query is not text", 0)
    out: list[Token] = []
    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if char in _WHITE:
            i += 1
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end < 0 else end + 1
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            if end < 0:
                raise CypherSyntaxError("a comment is not closed", i)
            i = end + 2
            continue
        if char in "'\"":
            value, i2 = _string(text, i)
            out.append(Token(STRING, value, i))
            i = i2
            continue
        if char == "`":
            value, i2 = _quoted_name(text, i)
            out.append(Token(QNAME, value, i))
            i = i2
            continue
        if char == "$":
            if i + 1 < n and text[i + 1] == "`":
                value, i2 = _quoted_name(text, i + 1)
            elif i + 1 < n and _name_start(text[i + 1]):
                j = i + 1
                while j < n and _name_char(text[j]):
                    j += 1
                value, i2 = text[i + 1:j], j
            else:
                raise CypherSyntaxError("a parameter is $ and a name", i)
            out.append(Token(PARAM, value, i))
            i = i2
            continue
        if "0" <= char <= "9":
            token, i = _number(text, i)
            out.append(token)
            continue
        if _name_start(char):
            j = i
            while j < n and _name_char(text[j]):
                j += 1
            out.append(Token(NAME, text[i:j], i))
            i = j
            continue
        for mark in _PUNCT:
            if text.startswith(mark, i):
                out.append(Token(PUNCT, mark, i))
                i += len(mark)
                break
        else:
            raise CypherSyntaxError(f"the character {char!r} is not allowed here", i)
    out.append(Token(EOF, "", n))
    return out


def _string(text: str, start: int) -> tuple[str, int]:
    quote = text[start]
    out = []
    i, n = start + 1, len(text)
    while i < n:
        char = text[i]
        if char == quote:
            return "".join(out), i + 1
        if char == "\\":
            if i + 1 >= n:
                break
            code = text[i + 1]
            if code in _ESCAPES:
                out.append(_ESCAPES[code])
                i += 2
                continue
            width = 4 if code == "u" else 8 if code == "U" else 0
            digits = text[i + 2:i + 2 + width]
            if width and len(digits) == width and all(c in "0123456789abcdefABCDEF" for c in digits):
                point = int(digits, 16)
                if point > 0x10FFFF or 0xD800 <= point <= 0xDFFF:
                    raise CypherSyntaxError("a string escape names no character", i)
                out.append(chr(point))
                i += 2 + width
                continue
            raise CypherSyntaxError(f"the string escape \\{code} is not allowed", i)
        out.append(char)
        i += 1
    raise CypherSyntaxError("a string is not closed", start)


def _quoted_name(text: str, start: int) -> tuple[str, int]:
    out = []
    i, n = start + 1, len(text)
    while i < n:
        if text[i] == "`":
            if i + 1 < n and text[i + 1] == "`":
                out.append("`")
                i += 2
                continue
            if not out:
                raise CypherSyntaxError("a quoted name is empty", start)
            return "".join(out), i + 1
        out.append(text[i])
        i += 1
    raise CypherSyntaxError("a quoted name is not closed", start)


def _number(text: str, start: int) -> tuple[Token, int]:
    n = len(text)
    i = start
    while i < n and text[i].isdigit() and text[i].isascii():
        i += 1
    kind = INTEGER
    # "1..3" is 1, "..", 3: a dot starts decimals only when a digit follows it.
    if i + 1 < n and text[i] == "." and text[i + 1].isascii() and text[i + 1].isdigit():
        kind = FLOAT
        i += 1
        while i < n and text[i].isascii() and text[i].isdigit():
            i += 1
    if i < n and text[i] in "eE":
        j = i + 1
        if j < n and text[j] in "+-":
            j += 1
        if j < n and text[j].isascii() and text[j].isdigit():
            kind = FLOAT
            i = j
            while i < n and text[i].isascii() and text[i].isdigit():
                i += 1
    if i < n and _name_char(text[i]):
        raise CypherSyntaxError("a number runs into a name (hex, octal and suffixes are not allowed)", start)
    value = text[start:i]
    if kind == INTEGER and len(value) > 1 and value[0] == "0":
        raise CypherSyntaxError("an integer starts with 0 (octal is not allowed)", start)
    return Token(kind, value, start), i
