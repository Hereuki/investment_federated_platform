"""The two refusals of the parser. Both mean: the text is not run."""

from __future__ import annotations


class CypherError(ValueError):
    """A text the parser does not accept. `code` names the reason, `pos` the character."""

    code = "cypher_syntax"

    def __init__(self, message: str, pos: int = 0, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.pos = pos
        if code is not None:
            self.code = code

    def __str__(self) -> str:
        return f"{self.code}: {self.message} (at character {self.pos})"


class CypherSyntaxError(CypherError):
    """Not Cypher of the closed subset: an unknown character, token or form."""

    code = "cypher_syntax"


class CypherRefused(CypherError):
    """Cypher, but a clause or form that the closed list leaves out (CREATE, CALL, SHOW, UNION ...)."""

    code = "clause_not_allowed"
