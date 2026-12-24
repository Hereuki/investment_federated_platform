"""EP1 for ticks: validation and tags (docs/contracts/api/stream.md, sections 4 and 6.3). Pure.

In this order; the first failure decides:

  1  shape      the value is one JSON object with schema_version 1 and every required field of
                section 4 (but walls, which rule 2 decides) of the stated type   shape_violation
  2  wall tag   walls is present and an array (no default: a message without it
                is refused, never stored as "behind no wall")                     missing_wall_tag
                every entry is a wall in ctl.wall                                 unknown_wall
  3  content    kind is trade_price or mandate_mark; value is a decimal greater
                than 0 with at most 8 decimals (numeric(20,8)); seq is 0 or more
                (and a bigint); every "required" check of severity reject of
                generated/checks/market.ticks.checks.json                         shape_violation
  3b subject    the subject is the one the series names (TICK-<instrument>,
                MARK-<portfolio>, of the class the kind writes) and an
                instrument or mandate portfolio of the demo world                 unresolved_entity
  4  time       ts is a timestamp (UTC, seconds, Z) not more than
                TICK_MAX_FUTURE_SECONDS ahead of the clock                        bad_time

Rule 3b is not in stream.md 6.3; it is the "resolve the instrument" of
docs/test-plans/tick-ingest.md ("What it must do" 2, TIN-04). tick_writer may read no record
table but ctl.wall and ctl.data_product, so the subjects come from the product's own generator
package (seedlib), baked into the image.

A refused message becomes one row of quarantine.rejected_record: reason_detail = the rule's id
followed by @<partition>:<offset>; payload = the message as it arrived (not JSON: {"raw": text}).
Nothing of a tick is ever logged or audited.
"""

from __future__ import annotations

import datetime
import decimal
import json
import re
from dataclasses import dataclass, field

from app.generated import KIND_SUBJECT, PRODUCT, Generated

REQUIRED = {  # field -> accepted types (walls is decided by rule 2)
    "schema_version": (int,),
    "series_id": (str,),
    "subject_class": (str,),
    "subject_id": (str,),
    "kind": (str,),
    "ts": (str,),
    "seq": (int,),
    "value": (str,),
    "unit": (str, type(None)),
}
_VALUE = re.compile(r"^[0-9]{1,12}(\.[0-9]{1,8})?$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
MAX_BIGINT = 2**63 - 1
MAX_RAW_CHARS = 4000


@dataclass(frozen=True)
class Message:
    """One message as the consumer read it."""

    partition: int
    offset: int
    key: bytes | None
    value: bytes | None
    received_at: datetime.datetime  # receipt time, UTC


@dataclass(frozen=True)
class Tick:
    """An accepted tick with its tags, ready for ts.tick."""

    series_id: str
    subject_class: str
    subject_id: str
    kind: str
    ts: datetime.datetime
    seq: int
    value: decimal.Decimal
    unit: str | None
    walls: tuple[str, ...]
    residency: str
    known_at: datetime.datetime
    source: str
    batch_id: str
    partition: int
    offset: int
    payload: dict = field(compare=False, repr=False)

    @property
    def key(self) -> tuple:
        return (self.series_id, self.ts, self.seq)


@dataclass(frozen=True)
class Reject:
    """A refused message, ready for quarantine.rejected_record."""

    reason: str
    rule: str
    partition: int
    offset: int
    payload: dict = field(repr=False)

    @property
    def detail(self) -> str:
        return f"{self.rule}@{self.partition}:{self.offset}"


def _payload(message: Message):
    """(parsed object or None, payload for the quarantine)."""
    raw = message.value if message.value is not None else b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, {"raw": raw.decode("utf-8", "replace")[:MAX_RAW_CHARS]}
    try:
        parsed = json.loads(text, parse_float=decimal.Decimal, parse_constant=_no_constant)
    except (ValueError, RecursionError):
        return None, {"raw": text[:MAX_RAW_CHARS]}
    if not isinstance(parsed, dict):
        return None, {"raw": text[:MAX_RAW_CHARS]}
    return parsed, _plain(parsed)


def _no_constant(name: str):
    raise ValueError("NaN and Infinity are not JSON")


def _plain(value):
    """The parsed message as JSON for jsonb (a decimal as text, never a float)."""
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _is(value, types) -> bool:
    if isinstance(value, bool):
        return False  # true/false is not a number here
    return isinstance(value, types)


def parse_ts(text: str) -> datetime.datetime | None:
    if not isinstance(text, str) or not _TS.fullmatch(text):
        return None
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def check(message: Message, *, generated: Generated, walls: frozenset[str], region: str, window_id: str,
          now: datetime.datetime, max_future_seconds: int) -> Tick | Reject:
    """Rules 1 to 4 for one message; the tags of an accepted tick (stream.md 6.3)."""
    obj, payload = _payload(message)

    def refuse(reason: str, rule: str) -> Reject:
        return Reject(reason=reason, rule=rule, partition=message.partition, offset=message.offset, payload=payload)

    # 1 shape
    if obj is None:
        return refuse("shape_violation", "tick.shape.not_an_object")
    if not _is(obj.get("schema_version"), (int,)) or obj["schema_version"] != 1:
        return refuse("shape_violation", "tick.shape.schema_version")
    for name, types in REQUIRED.items():
        if name not in obj or not _is(obj[name], types):
            return refuse("shape_violation", f"tick.shape.{name}")
    # 2 wall tag
    if "walls" not in obj or not isinstance(obj["walls"], list):
        return refuse("missing_wall_tag", "tick.walls.missing")
    for wall in obj["walls"]:
        if not isinstance(wall, str) or wall not in walls:
            return refuse("unknown_wall", "tick.walls.unknown")
    # 3 content, and the "required" checks of severity reject
    if obj["kind"] not in KIND_SUBJECT:
        return refuse("shape_violation", "tick.kind")
    if not _VALUE.fullmatch(obj["value"]) or decimal.Decimal(obj["value"]) <= 0:
        return refuse("shape_violation", "tick.value.positive")
    if not 0 <= obj["seq"] <= MAX_BIGINT:
        return refuse("shape_violation", "tick.seq")
    for check_ in generated.checks:
        if check_["kind"] == "required" and obj.get(check_["column"]) is None:
            return refuse("shape_violation", check_["id"])
    # 3b subject
    subject_class, prefix = KIND_SUBJECT[obj["kind"]]
    known = generated.instruments if subject_class == "Instrument" else generated.portfolios
    if (obj["subject_class"] != subject_class or obj["series_id"] != prefix + obj["subject_id"]
            or obj["subject_id"] not in known):
        return refuse("unresolved_entity", "tick.subject")
    # 4 time
    moment = parse_ts(obj["ts"])
    if moment is None:
        return refuse("bad_time", "tick.ts.format")
    if moment > now + datetime.timedelta(seconds=max_future_seconds):
        return refuse("bad_time", "tick.ts.future")

    return Tick(
        series_id=obj["series_id"], subject_class=obj["subject_class"], subject_id=obj["subject_id"],
        kind=obj["kind"], ts=moment, seq=obj["seq"], value=decimal.Decimal(obj["value"]), unit=obj["unit"],
        walls=tuple(sorted(set(obj["walls"]))), residency=region, known_at=message.received_at, source=PRODUCT,
        batch_id=window_id, partition=message.partition, offset=message.offset, payload=payload,
    )


def newest_per_series(ticks: list[Tick]) -> list[Tick]:
    """For each series, the accepted tick with the greatest (ts, seq) (stream.md 6.2, step 6)."""
    best: dict[str, Tick] = {}
    for tick in ticks:
        held = best.get(tick.series_id)
        if held is None or (tick.ts, tick.seq) > (held.ts, held.seq):
            best[tick.series_id] = tick
    return [best[name] for name in sorted(best)]


def without_repeats(ticks: list[Tick]) -> tuple[list[Tick], int]:
    """The ticks of a window without a second copy of the same (series_id, ts, seq), and how
    many copies were left out (counted as duplicates)."""
    seen: set[tuple] = set()
    out = []
    for tick in ticks:
        if tick.key in seen:
            continue
        seen.add(tick.key)
        out.append(tick)
    return out, len(ticks) - len(out)
