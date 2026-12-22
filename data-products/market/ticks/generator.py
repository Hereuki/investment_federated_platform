"""Synthetic generator of market.ticks: the messages of the tick stream.

market.ticks is a stream product. It has no landing file, so generate()
writes nothing. The container tick-replay-<cell> calls messages() and
publishes what it yields (docs/contracts/api/stream.md, sections 4 and 5.2).

Six series, always in this order: five public price series and one mark
series behind the first mandate's wall. A price stays within 10 percent of
the instrument's last close; the mark stays within 1 percent of the planted
portfolio value. The 50th message after each start is the planted bad tick:
its value is -1, and tick ingestion must reject it.
"""

from __future__ import annotations

import datetime
import pathlib
from collections.abc import Callable, Iterator
from decimal import ROUND_HALF_EVEN, Decimal

from seedlib import Stream, landing, planted, world

PRODUCT = "market.ticks"

# The fields of a message, in the order of the contract.
TICKS = (
    "schema_version",
    "series_id",
    "subject_class",
    "subject_id",
    "kind",
    "ts",
    "seq",
    "value",
    "unit",
    "walls",
)

SCHEMA_VERSION = 1

# A walk has this many steps to each side of its middle and uses nine tenths
# of the allowed band, so that rounding can never carry a value outside it.
_STEPS = 40
_PART_OF_BAND = Decimal("0.9")
_CENT = Decimal("0.01")


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """A stream product has no landing file: nothing is written."""
    return None


def series(cell: str, region: str, seed: int) -> list[dict]:
    """The six series of one cell, in publishing order, each with the middle, the band and the price step of its walk."""
    if cell not in planted.CELLS or planted.CELLS[cell] != region:
        raise ValueError(f"{PRODUCT} is generated per cell; got cell {cell!r}, region {region!r}")
    out = []
    for instrument_id in planted.TICK_INSTRUMENTS:
        out.append(
            {
                "series_id": f"TICK-{instrument_id}",
                "subject_class": "Instrument",
                "subject_id": instrument_id,
                "kind": "trade_price",
                "unit": world.instrument(seed, instrument_id)["currency"],
                "walls": [],
                "middle": world.last_close(seed, instrument_id),
                "band": Decimal(planted.TICK_PRICE_BAND),
                "step": world.price_step(seed, instrument_id),
            }
        )
    mandate = planted.MANDATES[cell][0]
    out.append(
        {
            "series_id": f"MARK-{mandate['portfolio']}",
            "subject_class": "Portfolio",
            "subject_id": mandate["portfolio"],
            "kind": "mandate_mark",
            "unit": mandate["currency"],
            "walls": [mandate["wall"]],
            "middle": Decimal(mandate["nav_amount"]),
            "band": Decimal(planted.TICK_MARK_BAND),
            "step": _CENT,
        }
    )
    return out


def utc_now() -> str:
    """The moment of publishing, as the message writes it: UTC, whole seconds."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def messages(
    cell: str,
    region: str,
    seed: int,
    start_ms: int,
    clock: Callable[[], str] = utc_now,
) -> Iterator[dict]:
    """Yield tick messages without end, the next series each time.

    `start_ms` is the start time of the publishing process in milliseconds
    since 1970. The sequence number of a message is start_ms plus the number
    of messages of its series since the start, so it never goes back, also
    across restarts. `clock` gives the event time of each message.
    """
    all_series = series(cell, region, seed)
    walks = [Stream(seed, PRODUCT, cell, item["series_id"]) for item in all_series]
    positions = [0] * len(all_series)
    sent = [0] * len(all_series)
    count = 0
    while True:
        index = count % len(all_series)
        item = all_series[index]
        count += 1
        sent[index] += 1
        positions[index] = max(-_STEPS, min(_STEPS, positions[index] + walks[index].between(-3, 3)))
        if count == planted.BAD_TICK_NUMBER:
            value = planted.BAD_TICK_VALUE
        else:
            move = item["band"] * _PART_OF_BAND * positions[index] / _STEPS
            value = landing.text((item["middle"] * (1 + move)).quantize(item["step"], rounding=ROUND_HALF_EVEN), 2)
        yield {
            "schema_version": SCHEMA_VERSION,
            "series_id": item["series_id"],
            "subject_class": item["subject_class"],
            "subject_id": item["subject_id"],
            "kind": item["kind"],
            "ts": clock(),
            "seq": start_ms + sent[index],
            "value": value,
            "unit": item["unit"],
            "walls": list(item["walls"]),
        }
