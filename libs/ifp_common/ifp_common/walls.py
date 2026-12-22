"""Wall sets (README.md glossary; data-model.md, 2.5; generated-layout.md, section 5).

A wall is an information barrier around one mandate or one restricted list. A row carries
the SET of walls it lies behind; the empty set means "behind no wall". A wall scope is a
named set of walls. The one rule, used by every service and every test:

    a row is visible in a scope only if EVERY wall of the row is in the scope

In SQL this is `walls <@ scope`. visible() is the same rule in Python.

The all-walls scope of a cell (<cell>-all) sees every row of the cell. Its wall set is
every wall registered for the cell.

Fail closed: a row whose walls are unknown (None) is never visible, and a text where a set
is expected is refused, because "M-EU-001" read as a set would be its single letters.

default_scopes() gives the registered scopes of the image a service runs in. The session
token functions use it when they are given no scopes, so that a token is compared with the
registered scopes unless a service says, with NOT_HELD, that its image holds none.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass

from ifp_common.errors import INTERNAL_ERROR_MESSAGE, IfpError
from ifp_common.logging import log_event

DEFAULT_POLICY_DATA = "/app/generated/policy/data.json"
REGION_OF_CELL = {"eu": "EU", "us": "US"}


class _NotHeld:
    """Marks "the image of this service holds no policy data" (ifp/audit-service,
    ifp/catalog-api, ifp/ontop: generated-layout.md, 7.1). Saying it is a decision:
    nothing in this package assumes it."""

    def __repr__(self) -> str:
        return "<no policy data in this image>"


NOT_HELD = _NotHeld()


class PolicyDataError(IfpError):
    """The generated policy data of the image is missing or cannot be used.

    At start a service lets this stop the process: str(error) is a plain message that names
    the file. If it is raised while a request is handled, the caller gets 500 internal_error
    and no detail: a check that cannot be made refuses.
    """

    def __init__(self, detail: str):
        super().__init__(500, "internal_error", INTERNAL_ERROR_MESSAGE)
        self.detail = detail

    def __str__(self) -> str:
        return self.detail


def wall_set(walls: Iterable[str]) -> frozenset[str]:
    """A set of wall ids from a list, a tuple or a set. Refuses None, a text, and anything
    that is not a non-empty text inside."""
    if walls is None:
        raise TypeError("a wall set is a list or set of wall ids, not None")
    if isinstance(walls, (str, bytes)):
        raise TypeError("a wall set is a list or set of wall ids, not one text")
    if isinstance(walls, dict):
        raise TypeError("a wall set is a list or set of wall ids, not an object")
    out = frozenset(walls)
    for wall in out:
        if not isinstance(wall, str) or not wall:
            raise TypeError("a wall id is a non-empty text")
    return out


def visible(row_walls: Iterable[str], scope_walls: Iterable[str], *, all_walls: bool = False) -> bool:
    """True if a row behind `row_walls` may be seen in a scope with `scope_walls`: every wall
    of the row is in the scope. With `all_walls` (an all-walls session) every row is seen.

    A row whose walls are None is never seen, whatever the scope.
    """
    if not isinstance(all_walls, bool):
        raise TypeError("all_walls is true or false")
    if row_walls is None:
        return False
    row = wall_set(row_walls)
    if all_walls:
        return True
    return row <= wall_set(scope_walls)


class UnknownWallScope(KeyError):
    """No wall scope with this id is registered."""


@dataclass(frozen=True)
class WallScope:
    """One named wall scope (policy/wall_scopes.yaml)."""

    id: str  # "eu-m001"
    slug: str  # "m001"
    cell: str  # "eu"
    region: str  # "EU"
    walls: frozenset[str]  # for the all-walls scope: every wall of the cell
    all_walls: bool
    label: str = ""

    def sees(self, row_walls: Iterable[str]) -> bool:
        """True if a row behind `row_walls` is visible in this scope."""
        return visible(row_walls, self.walls, all_walls=self.all_walls)

    def token_walls(self) -> list[str]:
        """The claim "walls" of a session token for this scope: the walls sorted; [] for the
        all-walls scope (tokens.md, 3.2, rule 5)."""
        return [] if self.all_walls else sorted(self.walls)


class WallScopes:
    """Every wall scope and wall, as the generated policy data lists them."""

    def __init__(self, scopes: dict[str, WallScope], walls_of_cell: dict[str, frozenset[str]]):
        self._scopes = dict(scopes)
        self._walls_of_cell = dict(walls_of_cell)

    @classmethod
    def from_policy_data(cls, data: dict) -> "WallScopes":
        """From the content of generated/policy/data.json (with or without its top key
        "ifp"): the maps "wall_scopes" and "walls" (generated-layout.md, 7.8).

        Refuses data that contradicts itself: a scope id that is not <cell>-<slug>, a region
        that does not belong to the cell, a wall that is not registered for the scope's cell.
        """
        if not isinstance(data, dict):
            raise ValueError("policy data is a JSON object")
        if "ifp" in data and isinstance(data["ifp"], dict):
            data = data["ifp"]
        raw_scopes = data.get("wall_scopes", {})
        raw_walls = data.get("walls", {})
        if not isinstance(raw_scopes, dict) or not isinstance(raw_walls, dict):
            raise ValueError('policy data: "wall_scopes" and "walls" are objects')

        walls_of_cell: dict[str, set[str]] = {cell: set() for cell in REGION_OF_CELL}
        for wall_id, wall in raw_walls.items():
            if not isinstance(wall, dict) or wall.get("cell") not in REGION_OF_CELL or not wall_id:
                raise ValueError(f"policy data: wall {wall_id!r} names no known cell")
            walls_of_cell[wall["cell"]].add(wall_id)

        scopes: dict[str, WallScope] = {}
        for scope_id, scope in raw_scopes.items():
            if not isinstance(scope, dict):
                raise ValueError(f"policy data: wall scope {scope_id!r} is not an object")
            cell, slug, region = scope.get("cell"), scope.get("slug"), scope.get("region")
            if cell not in REGION_OF_CELL or not isinstance(slug, str) or scope_id != f"{cell}-{slug}":
                raise ValueError(f"policy data: wall scope {scope_id!r} is not <cell>-<slug> of a known cell")
            if region != REGION_OF_CELL[cell]:
                raise ValueError(f"policy data: wall scope {scope_id!r} has a region of another cell")
            all_walls = scope_id == f"{cell}-all"
            if "all_walls" in scope and scope["all_walls"] is not all_walls:
                raise ValueError(
                    f"policy data: wall scope {scope_id!r}: only <cell>-all is the all-walls scope"
                )
            if all_walls:
                walls = frozenset(walls_of_cell[cell])
                listed = scope.get("walls")
                if listed is not None and wall_set(listed) != walls:
                    raise ValueError(f"policy data: {scope_id!r} does not list every wall of its cell")
            else:
                walls = wall_set(scope.get("walls"))
                outside = walls - walls_of_cell[cell]
                if outside:
                    raise ValueError(
                        f"policy data: wall scope {scope_id!r} names a wall that is not registered "
                        f"for cell {cell}"
                    )
            label = scope.get("label") if isinstance(scope.get("label"), str) else ""
            scopes[scope_id] = WallScope(
                id=scope_id, slug=slug, cell=cell, region=region, walls=walls, all_walls=all_walls, label=label
            )
        return cls(scopes, {cell: frozenset(walls) for cell, walls in walls_of_cell.items()})

    @classmethod
    def load(cls, path: str | None = None) -> "WallScopes":
        """Read the generated policy data file an image holds
        (default: /app/generated/policy/data.json)."""
        with open(path or DEFAULT_POLICY_DATA, "rb") as handle:
            return cls.from_policy_data(json.loads(handle.read().decode("utf-8")))

    def ids(self) -> list[str]:
        return sorted(self._scopes)

    def get(self, scope_id: str) -> WallScope:
        """The scope with this id. UnknownWallScope if there is none."""
        scope = self._scopes.get(scope_id) if isinstance(scope_id, str) else None
        if scope is None:
            raise UnknownWallScope(scope_id)
        return scope

    def walls_of(self, scope_id: str) -> frozenset[str]:
        """Wall scope name -> its set of wall ids. For <cell>-all: every wall of the cell."""
        return self.get(scope_id).walls

    def walls_of_cell(self, cell: str) -> frozenset[str]:
        """Every wall registered for a cell."""
        if cell not in self._walls_of_cell:
            raise ValueError("a cell is eu or us")
        return self._walls_of_cell[cell]

    def sees(self, scope_id: str, row_walls: Iterable[str]) -> bool:
        """True if a row behind `row_walls` is visible in the named scope."""
        return self.get(scope_id).sees(row_walls)


# ------------------------------------------------------------------ the scopes of the image

_default_lock = threading.Lock()
_default: tuple[str, tuple, WallScopes] | None = None


def default_scopes() -> WallScopes:
    """The registered wall scopes of the image this process runs in: DEFAULT_POLICY_DATA,
    read once and again only when the file changed.

    Raises PolicyDataError when the file is missing or is not policy data. A service whose
    image holds no policy data says so with NOT_HELD where scopes are asked for.
    """
    global _default
    path = DEFAULT_POLICY_DATA
    try:
        info = os.stat(path)
    except OSError:
        log_event("policy_data_unreadable", "error")
        raise PolicyDataError(
            f"The policy data file {path} is missing. Session tokens are checked against the "
            "wall scopes it registers. An image that holds no policy data must say so: "
            "ifp_common.walls.NOT_HELD."
        ) from None
    signature = (info.st_ino, info.st_size, info.st_mtime_ns)
    with _default_lock:
        if _default is not None and _default[0] == path and _default[1] == signature:
            return _default[2]
    try:
        scopes = WallScopes.load(path)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        log_event("policy_data_unreadable", "error")
        reason = "it is not UTF-8 text" if isinstance(exc, UnicodeDecodeError) else str(exc)
        raise PolicyDataError(f"The policy data file {path} cannot be used: {reason}") from None
    with _default_lock:
        _default = (path, signature, scopes)
    return scopes
