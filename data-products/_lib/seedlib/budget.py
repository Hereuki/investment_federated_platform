"""Row budgets of the data products (docs/contracts/demo-world.md, section 6).

RECORD_ROWS is the budget of the contract: record rows per cell, all tables
together. One landing line can become several record rows (an entity and its
links), so the budget a generator can check while it writes is counted in
lines. LINES holds, per product and landing file, the most lines the file may
have. The planted rows that ingestion must reject are lines too.

A generator that writes more lines than its budget stops with an error, and
the run writes no manifest for that product.
"""

from __future__ import annotations

RECORD_ROWS = {
    "reference.issuers": 60,
    "reference.security_master": 274,
    "reference.sector_classification": 141,
    "reference.funds": 38,
    "reference.fund_holdings": 190,
    "reference.officers": 150,
    "reference.risk_factors": 8,
    "reference.regional_funds": 15,
    "market.eod_prices": 2700,
    "market.factor_returns": 240,
    "market.macro_series": 96,
    "alternative.esg_scores": 120,
    "alternative.supply_chain": 220,
    "alternative.macro_linkages": 68,
    "internal.clients": 6,
    "internal.mandates": 22,
    "internal.holdings": 120,
    "internal.engagements": 12,
    "internal.deal_events": 4,
    "derived.factor_exposures": 48,
}

LINES = {
    "reference.issuers": {"issuers.jsonl": 60},
    "reference.security_master": {"venues.jsonl": 4, "instruments.jsonl": 90},
    "reference.sector_classification": {
        "sector_nodes.jsonl": 40,
        "sector_hierarchy.jsonl": 36,
        "issuer_sectors.jsonl": 65,
    },
    "reference.funds": {"jurisdictions.jsonl": 6, "regulations.jsonl": 6, "benchmarks.jsonl": 2, "funds.jsonl": 4},
    # 60 holdings and the two extra versions of the restated one; a line is
    # three record rows, so 63 lines is the most the budget of 190 allows.
    "reference.fund_holdings": {"holdings.jsonl": 63},
    "reference.officers": {"persons.jsonl": 60, "roles.jsonl": 90},
    "reference.risk_factors": {"risk_factors.jsonl": 8},
    "reference.regional_funds": {"funds.jsonl": 3},
    "market.eod_prices": {"prices.jsonl": 2700},
    "market.factor_returns": {"returns.jsonl": 240},
    "market.macro_series": {"observations.jsonl": 96},
    "alternative.esg_scores": {"assessments.jsonl": 60},
    "alternative.supply_chain": {"supplier_links.jsonl": 120, "peer_links.jsonl": 100},
    "alternative.macro_linkages": {"indicators.jsonl": 8, "sensitivities.jsonl": 60},
    # 2 clients and the planted row with the wrong residency.
    "internal.clients": {"clients.jsonl": 3, "contacts.jsonl": 2},
    "internal.mandates": {"mandates.jsonl": 2, "restrictions.jsonl": 4, "restriction_sectors.jsonl": 2},
    # 40 holdings and the four planted rows that must be rejected.
    "internal.holdings": {"holdings.jsonl": 44},
    "internal.engagements": {"engagements.jsonl": 6},
    "internal.deal_events": {"deal_events.jsonl": 2},
    "derived.factor_exposures": {"exposures.jsonl": 16},
}


class BudgetExceeded(RuntimeError):
    """A generator tried to write more lines than its row budget allows."""


def line_budget(product: str, file_name: str) -> int:
    try:
        return LINES[product][file_name]
    except KeyError:
        raise BudgetExceeded(
            f"{product}: no row budget for the file {file_name}; add one to seedlib/budget.py"
        ) from None
