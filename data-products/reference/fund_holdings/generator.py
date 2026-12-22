"""Synthetic generator of reference.fund_holdings.

Sixty holdings of the four global funds. One holding is the planted
restatement (case P1 of docs/contracts/demo-world.md, 7.2): the position of
the Aurora Global Equity Fund in Cobalt Semiconductors Inc ordinary shares
has three rows - the first report, the restated figure, the next report.

The weights of a fund add up to 100.0 percent, counted with the latest row of
each holding. For the Aurora fund that is the planted 4.5 percent; with the
two earlier planted figures (4.0 and 4.2) its sum is 99.5 and 99.7.

A bond fund holds bonds in its own currency only. A quantity is drawn on its
own: a fund states no value in the demo, so its quantities and weights are
not tied to each other (docs/contracts/demo-world.md, 7.2). The quantities of
the mandate holdings are: see internal.holdings.

Sixty holdings and the two extra versions of the restated one are 62 lines.
A line is a holding and its two links, so the product has 186 record rows.
"""

from __future__ import annotations

import pathlib

from seedlib import Stream, landing, planted, world

PRODUCT = "reference.fund_holdings"

HOLDINGS = ("holding_id", "portfolio_id", "instrument_id", "quantity", "weight_pct", "valid_from", "reported_at")

# How many instruments each global fund holds. The bond fund holds fewer:
# the demo world has fourteen bonds in its currency.
HOLDING_COUNT = {"FND-GL-0001": 15, "FND-GL-0002": 14, "FND-GL-0003": 16, "FND-GL-0004": 15}
HOLDING_TOTAL = 60

# All weights of a fund together, in tenths of a percent.
FULL_WEIGHT = 1000

# The quarterly report every other holding comes from.
REPORT_DATE = "2026-06-30"
REPORT_KNOWN = "2026-06-30T18:00:00Z"

RESTATED_PORTFOLIO = "PRT-FND-GL-0001"
RESTATED_INSTRUMENT = "INS-GL-0003"


def _picks(rng: Stream, seed: int, holds: str, currency: str, count: int, never: set[str]) -> list[str]:
    shares = [row["id"] for row in world.shares(seed) if row["id"] not in never]
    bonds = [row["id"] for row in world.bonds(seed) if row["id"] not in never]
    if holds == "shares":
        return rng.sample(shares, count)
    if holds == "bonds":
        own = [row["id"] for row in world.bonds(seed) if row["id"] not in never and row["currency"] == currency]
        if len(own) < count:
            raise RuntimeError(f"only {len(own)} bonds in {currency}; the bond fund needs {count}")
        return rng.sample(own, count)
    half = count // 2
    return rng.sample(shares, half) + rng.sample(bonds, count - half)


def split_weight(rng: Stream, count: int, total: int) -> list[int]:
    """`count` weights in tenths of a percent that add up to exactly `total`.

    Each weight is drawn from 1 to 6 parts and then scaled, so the largest is
    at most six times the smallest. What rounding leaves over goes to the
    weights that lost most by it.
    """
    parts = [rng.between(10, 60) for _ in range(count)]
    whole = sum(parts)
    weights = [part * total // whole for part in parts]
    lost = sorted(range(count), key=lambda index: (-(parts[index] * total % whole), index))
    for index in lost[: total - sum(weights)]:
        weights[index] += 1
    if sum(weights) != total or min(weights) < 1:
        raise RuntimeError("the weights of a fund do not add up")
    return weights


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write holdings.jsonl. A global product: cell and region are not used."""
    if sum(HOLDING_COUNT.values()) != HOLDING_TOTAL:
        raise ValueError(f"the global funds must hold {HOLDING_TOTAL} instruments together")
    rows = []
    for fund_id, _name, currency, _domicile, _regulation, _benchmark, holds in world.GLOBAL_FUNDS:
        portfolio = world.fund_portfolio_id(fund_id)
        rng = Stream(seed, PRODUCT, fund_id)
        count = HOLDING_COUNT[fund_id]
        left = FULL_WEIGHT
        if portfolio == RESTATED_PORTFOLIO:
            count -= 1
            for valid_from, known_at, weight, quantity in planted.RESTATEMENT_ROWS:
                rows.append(
                    {
                        "holding_id": planted.RESTATEMENT_HOLDING,
                        "portfolio_id": portfolio,
                        "instrument_id": RESTATED_INSTRUMENT,
                        "quantity": quantity,
                        "weight_pct": weight,
                        "valid_from": valid_from,
                        "reported_at": known_at,
                    }
                )
            # The other holdings take what the latest planted figure leaves.
            latest = planted.RESTATEMENT_ROWS[-1][2]
            whole, _, tenth = latest.partition(".")
            left -= int(whole) * 10 + int(tenth or "0")
            picks = _picks(rng, seed, holds, currency, count, {RESTATED_INSTRUMENT})
        else:
            picks = _picks(rng, seed, holds, currency, count, set())
        weights = split_weight(rng, count, left)
        for instrument, weight in zip(picks, weights):
            rows.append(
                {
                    "holding_id": f"HLD-{portfolio}-{instrument}",
                    "portfolio_id": portfolio,
                    "instrument_id": instrument,
                    "quantity": rng.between(10, 400) * 500,
                    "weight_pct": f"{weight // 10}.{weight % 10}",
                    "valid_from": REPORT_DATE,
                    "reported_at": REPORT_KNOWN,
                }
            )
    if f"HLD-{RESTATED_PORTFOLIO}-{RESTATED_INSTRUMENT}" != planted.RESTATEMENT_HOLDING:
        raise ValueError("the planted holding id does not fit its portfolio and instrument")
    rows.sort(key=lambda row: (row["holding_id"], row["valid_from"], row["reported_at"]))
    landing.write(out_dir, PRODUCT, "holdings.jsonl", HOLDINGS, rows)
