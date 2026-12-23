"""The welcome banner (docs/contracts/demo-world.md, section 9). Plain text, at most 100
characters per line.
"""

from __future__ import annotations

from app.status import CellBuilds
from app.users import DemoUser

MAX_WIDTH = 100
RULE = "=" * 90

# The addresses a person opens on this machine (docs/contracts/topology.yaml: the only
# published ports, all on 127.0.0.1).
ADDRESSES = {
    "EU portal": "http://localhost:8080",
    "US portal": "http://localhost:8081",
    "Sign-in": "http://localhost:8082",
    "EU systems": "http://localhost:8090",
    "US systems": "http://localhost:8091",
}


def waited_text(seconds: int) -> str:
    """The time limit in minutes: WELCOME_TIMEOUT_SECONDS / 60."""
    minutes = seconds / 60
    number = str(int(minutes)) if minutes == int(minutes) else f"{minutes:.1f}"
    return f"{number} minute" + ("" if number == "1" else "s")


def _wrap(parts: list[str], width: int, joiner: str = "; ") -> list[str]:
    """Join parts into lines of at most `width` characters. A part is never cut."""
    lines: list[str] = []
    current = ""
    for part in parts:
        candidate = part if not current else current + joiner + part
        if current and len(candidate) > width:
            lines.append(current + joiner.rstrip())
            current = part
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


VIEWS_LABEL = " Views built:   "
ROUTES_LABEL = " Model routes:  "
GAP = "    "


def _cell_text(builds: CellBuilds) -> str:
    """One cell of the line "Views built:" (docs/contracts/api/jobs.md, section 6)."""
    name = builds.cell.upper()
    if not builds.known:
        return f"{name} unknown"
    text = f"{name} {builds.live} of {builds.total} live"
    if builds.failed:
        text += " (failed: " + ", ".join(builds.failed) + ")"
    if builds.pending:
        text += " (still building: " + ", ".join(builds.pending) + ")"
    return text


def _labelled(label: str, texts: list[str]) -> list[str]:
    """`label` and the texts on one line if that fits in 100 characters. Otherwise one text
    per line under the label's column; a text that is still too long is continued at a comma,
    three characters further in. Nothing is cut and nothing is left out."""
    one_line = label + GAP.join(texts)
    if len(one_line) <= MAX_WIDTH:
        return [one_line]
    indent = " " * len(label)
    lines: list[str] = []
    for text in texts:
        pieces = _wrap(text.split(", "), MAX_WIDTH - len(label) - 3, ", ")
        lines.append((label if not lines else indent) + pieces[0])
        lines += [indent + "   " + more for more in pieces[1:]]
    return lines


def _local_model_text(not_ready_cells: list[str], route: str = "llama") -> str:
    """The local route. With IFP_LOCAL_ROUTE=stub the gateways answer with fixed stand-in texts,
    not with a model; the banner says so, so that nobody takes those answers for a model's."""
    cells = ", ".join(cell.upper() for cell in not_ready_cells)
    if route == "stub":
        return f"local model: stub, not ready ({cells})" if cells else "local model: stub (IFP_LOCAL_ROUTE=stub)"
    return f"local model: not ready ({cells})" if cells else "local model: ready"


def _user_lines(users: list[DemoUser]) -> list[str]:
    headers = ("USER", "PASSWORD", "ROLE", "CELLS")
    rows = [
        (user.username, user.password, user.role or "none", ", ".join(user.regions) or "-")
        for user in users
    ]
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) + 2 for i in range(4)]
    indent = 1 + sum(widths)
    context_width = max(MAX_WIDTH - indent, 20)

    def start(cells: tuple[str, ...]) -> str:
        return " " + "".join(cell.ljust(widths[i]) for i, cell in enumerate(cells))

    lines = [start(headers) + "WORKING CONTEXTS"]
    for row, user in zip(rows, users):
        contexts = _wrap(list(user.contexts), context_width) or ["-"]
        lines.append(start(row) + contexts[0])
        lines += [" " * indent + more for more in contexts[1:]]
    return lines


def render(
    users: list[DemoUser],
    cells: list[CellBuilds],
    *,
    hosted_route: bool,
    not_ready: list[str],
    waited_seconds: int,
    local_model_not_ready: list[str] | tuple[str, ...] = (),
    local_route: str = "llama",
) -> str:
    """The whole banner as one text. `not_ready`: the doors that did not pass in time.
    `local_model_not_ready`: the cells whose portal did not report the local model ready.
    `local_route`: "llama" (the local model) or "stub" (WELCOME_LOCAL_ROUTE)."""
    lines: list[str] = []
    if not_ready:
        # The first line, as the contract words it. Long lists of doors continue on the next line.
        first = f"WARNING: not ready after {waited_text(waited_seconds)}: "
        wrapped = _wrap(not_ready, MAX_WIDTH - len(first), ", ")
        lines.append(first + wrapped[0])
        lines += [" " * len(first) + more for more in wrapped[1:]]
    hosted = "configured" if hosted_route else "not configured (set ANTHROPIC_API_KEY)"
    lines += [
        RULE,
        " Investment federated platform - DEMO. Synthetic data only. These are demo logins.",
        RULE,
        f" Open:   EU portal   {ADDRESSES['EU portal']}",
        f"         US portal   {ADDRESSES['US portal']}",
        f"         Sign-in     {ADDRESSES['Sign-in']}   (you are sent there automatically)",
        f" Other internal systems:  EU {ADDRESSES['EU systems']}   US {ADDRESSES['US systems']}",
        "",
        *_labelled(ROUTES_LABEL, [_local_model_text(list(local_model_not_ready), local_route),
                                  f"hosted model: {hosted}"]),
        "",
        *_labelled(VIEWS_LABEL, [_cell_text(builds) for builds in cells]),
        "",
        *_user_lines(users),
        "",
        " Passwords are fixed demo values. Do not put real data into this system.",
        ' To stop: Ctrl+C, then "docker compose down". To reset everything: "docker compose down -v".',
        RULE,
    ]
    lines = [line.rstrip() for line in lines]
    too_long = [line for line in lines if len(line) > MAX_WIDTH]
    if too_long:  # found by the tests; never cut a line silently
        raise ValueError(f"a banner line has {len(too_long[0])} characters; the limit is {MAX_WIDTH}")
    return "\n".join(lines) + "\n"
