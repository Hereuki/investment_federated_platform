"""A very small reader for the few YAML lines the runner needs.

The generators and this package use the standard library only, and the
standard library has no YAML reader. The runner needs four values of a data
product: its id, its residency kind and its ingest mode (product.yaml) and its
contract version (contract.odcs.yaml). All four are written on one line at
the top level of their file:

    product: internal.holdings
    residency: { kind: cell }
    ingest: { mode: batch }
    version: 1.0.0

This reader reads top-level lines of that form and nothing else. Lines that
start a nested block are skipped. A check in tests/semantics/ compares what it
reads with a full YAML reader for every product, so a file written in another
style fails the check instead of being misread.
"""

from __future__ import annotations


class MiniYamlError(ValueError):
    pass


def _strip_comment(value: str) -> str:
    quote = None
    for index, char in enumerate(value):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == "#" and (index == 0 or value[index - 1] in " \t"):
            return value[:index]
    return value


def _scalar(value: str):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    if value == "true":
        return True
    if value == "false":
        return False
    if value in ("null", "~", ""):
        return None
    return value


def _flow_map(value: str, where: str) -> dict:
    inner = value[1:-1].strip()
    out = {}
    if not inner:
        return out
    depth = 0
    parts = [""]
    for char in inner:
        if char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("")
        else:
            parts[-1] += char
    for part in parts:
        key, colon, rest = part.partition(":")
        if not colon:
            raise MiniYamlError(f"{where}: cannot read {part.strip()!r}")
        rest = rest.strip()
        # A list or a map inside is kept as written; the runner needs none.
        out[key.strip()] = rest if rest[:1] in ("[", "{") else _scalar(rest)
    return out


def top_level(text: str, where: str = "file") -> dict:
    """The top-level `key: value` lines of a YAML text, as a dictionary."""
    out = {}
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip() or line[0] in " \t#-":
            continue
        key, colon, rest = line.partition(":")
        if not colon:
            raise MiniYamlError(f"{where}, line {number}: not a key and a value")
        value = _strip_comment(rest).strip()
        if value == "":
            continue  # the start of a nested block
        if value[0] == "{":
            if value[-1] != "}":
                raise MiniYamlError(f"{where}, line {number}: a map must end on the same line")
            out[key.strip()] = _flow_map(value, f"{where}, line {number}")
        elif value[0] in "[>|&*!":
            out[key.strip()] = value
        else:
            out[key.strip()] = _scalar(value)
    return out
