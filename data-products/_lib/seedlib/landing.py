"""Writing landing files (docs/contracts/generated-layout.md, section 3.6).

One JSON object per line, UTF-8, LF. The keys of a line are the property
names of the contract, in the contract's order. A decimal value is written as
text, so that no digit is lost; a whole number may be a JSON number.

No moment in a landing file is later than dates.LAST_KNOWN_AT
(docs/contracts/demo-world.md, section 1): write() refuses a later one. A
moment is a text of the form 2026-12-18T18:00:00Z; a date alone is not one.

A generator writes the data files only. The manifest is written last by the
runner (seedlib.runner), as docs/contracts/api/ingest.md, B4, asks.
"""

from __future__ import annotations

import json
import pathlib
import re
from decimal import Decimal

from . import budget, dates

_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


class TooLate(ValueError):
    """A landing row holds a moment after the last one the demo world allows."""


def text(value: Decimal, places: int) -> str:
    """A decimal as the landing files write it: fixed number of places, no exponent."""
    if not isinstance(value, Decimal):
        raise TypeError("give a Decimal; a float would lose digits")
    return f"{value:.{places}f}"


def _check_value(product: str, file_name: str, key: str, value) -> None:
    if isinstance(value, str) and _MOMENT.fullmatch(value) and value > dates.LAST_KNOWN_AT:
        raise TooLate(
            f"{product}/{file_name}: {key} is {value}; no moment may be later than {dates.LAST_KNOWN_AT}"
        )
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return
    raise TypeError(
        f"{product}/{file_name}: the value of {key} is a {type(value).__name__}; "
        "write text, a whole number, true or false, a list of texts, or nothing"
    )


def write(out_dir: pathlib.Path, product: str, file_name: str, columns: tuple[str, ...], rows) -> int:
    """Write one landing file and return the number of lines.

    `columns` are the contract's property names, in order. Every row must
    have exactly these keys. The row budget of the file is checked first.
    Nothing is written when a row is refused.
    """
    rows = list(rows)
    limit = budget.line_budget(product, file_name)
    if len(rows) > limit:
        raise budget.BudgetExceeded(
            f"{product}/{file_name}: {len(rows)} lines, but the row budget allows {limit}"
        )
    lines = []
    for number, row in enumerate(rows, start=1):
        if set(row) != set(columns):
            raise ValueError(
                f"{product}/{file_name}, line {number}: keys {sorted(row)} are not the "
                f"contract's property names {sorted(columns)}"
            )
        for key in columns:
            _check_value(product, file_name, key, row[key])
        ordered = {key: row[key] for key in columns}
        lines.append(json.dumps(ordered, ensure_ascii=False, separators=(",", ":")))
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / file_name).open("w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            handle.write(line + "\n")
    return len(lines)
