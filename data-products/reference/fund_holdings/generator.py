"""Synthetic generator of reference.fund_holdings.

Sixty holdings: fifteen per global fund. One holding is the planted
restatement (case P1 of docs/contracts/demo-world.md, 7.2): the position of
the Aurora Global Equity Fund in Cobalt Semiconductors Inc ordinary shares
has three rows - the first report, the restated figure, the next report.
"""

from __future__ import annotations

import pathlib

from seedlib import Stream, landing, planted, world

PRODUCT = "reference.fund_holdings"

HOLDINGS = ("holding_id", "portfolio_id", "instrument_id", "quantity", "weight_pct", "valid_from", "reported_at")

HOLDINGS_PER_FUND = 15

# The quarterly report every other holding comes from.
REPORT_DATE = "2026-06-30"
REPORT_KNOWN = "2026-06-30T18:00:00Z"

RESTATED_PORTFOLIO = "PRT-FND-GL-0001"
RESTATED_INSTRUMENT = "INS-GL-0003"


def _picks(rng: Stream, seed: int, holds: str, never: set[str]) -> list[str]:
    shares = [row["id"] for row in world.shares(seed) if row["id"] not in never]
    bonds = [row["id"] for row in world.bonds(seed) if row["id"] not in never]
    if holds == "shares":
        return rng.sample(shares, HOLDINGS_PER_FUND)
    if holds == "bonds":
        return rng.sample(bonds, HOLDINGS_PER_FUND)
    return rng.sample(shares, 8) + rng.sample(bonds, HOLDINGS_PER_FUND - 8)


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write holdings.jsonl. A global product: cell and region are not used."""
    rows = []
    for fund_id, _name, _currency, _domicile, _regulation, _benchmark, holds in world.GLOBAL_FUNDS:
        portfolio = world.fund_portfolio_id(fund_id)
        rng = Stream(seed, PRODUCT, fund_id)
        if portfolio == RESTATED_PORTFOLIO:
            picks = _picks(rng, seed, holds, {RESTATED_INSTRUMENT})[: HOLDINGS_PER_FUND - 1]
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
        else:
            picks = _picks(rng, seed, holds, set())
        for instrument in picks:
            rows.append(
                {
                    "holding_id": f"HLD-{portfolio}-{instrument}",
                    "portfolio_id": portfolio,
                    "instrument_id": instrument,
                    "quantity": rng.between(10, 400) * 500,
                    "weight_pct": landing.text(rng.scaled(10, 60, 1), 1),
                    "valid_from": REPORT_DATE,
                    "reported_at": REPORT_KNOWN,
                }
            )
    if f"HLD-{RESTATED_PORTFOLIO}-{RESTATED_INSTRUMENT}" != planted.RESTATEMENT_HOLDING:
        raise ValueError("the planted holding id does not fit its portfolio and instrument")
    rows.sort(key=lambda row: (row["holding_id"], row["valid_from"], row["reported_at"]))
    landing.write(out_dir, PRODUCT, "holdings.jsonl", HOLDINGS, rows)
