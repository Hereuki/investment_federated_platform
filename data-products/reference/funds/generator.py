"""Synthetic generator of reference.funds.

Six jurisdictions, the six regulations of the stand-in regulation list, two
benchmarks, and four global funds with one portfolio each. The first fund and
all jurisdictions, regulations and benchmarks are planted.
"""

from __future__ import annotations

import pathlib

from seedlib import dates, landing, planted, standin, world

PRODUCT = "reference.funds"

JURISDICTIONS = ("jurisdiction_id", "name", "country_code", "valid_from", "published_at")
REGULATIONS = ("regulation_id", "code", "name", "valid_from", "published_at")
BENCHMARKS = ("benchmark_id", "name", "currency", "valid_from", "published_at")
FUNDS = (
    "fund_id",
    "name",
    "registration_number",
    "currency",
    "portfolio_id",
    "portfolio_name",
    "domicile_id",
    "regulation_id",
    "benchmark_id",
    "valid_from",
    "published_at",
)


def generate(cell: str | None, region: str | None, seed: int, out_dir: pathlib.Path) -> None:
    """Write the four landing files. A global product: cell and region are not used."""
    times = {"valid_from": dates.REFERENCE_FROM, "published_at": dates.REFERENCE_PUBLISHED}

    jurisdictions = [
        {"jurisdiction_id": ident, "name": name, "country_code": country, **times}
        for ident, name, country in planted.JURISDICTIONS
    ]
    landing.write(out_dir, PRODUCT, "jurisdictions.jsonl", JURISDICTIONS, jurisdictions)

    regulations = [
        {"regulation_id": standin.regulation_id(code), "code": code, "name": name, **times}
        for code, name in standin.REGULATIONS
    ]
    landing.write(out_dir, PRODUCT, "regulations.jsonl", REGULATIONS, regulations)

    benchmarks = [
        {"benchmark_id": ident, "name": name, "currency": currency, **times}
        for ident, name, currency in planted.BENCHMARKS
    ]
    landing.write(out_dir, PRODUCT, "benchmarks.jsonl", BENCHMARKS, benchmarks)

    funds = []
    for fund_id, name, currency, domicile, regulation, benchmark, _holds in world.GLOBAL_FUNDS:
        if domicile in planted.DOMICILES_KEPT_FOR_REGIONAL_FUNDS:
            raise ValueError(f"{fund_id}: a global fund must not be domiciled in {domicile}")
        funds.append(
            {
                "fund_id": fund_id,
                "name": name,
                "registration_number": f"GLF-REG-{fund_id[-4:]}",
                "currency": currency,
                "portfolio_id": world.fund_portfolio_id(fund_id),
                "portfolio_name": f"{name} portfolio",
                "domicile_id": domicile,
                "regulation_id": regulation,
                "benchmark_id": benchmark,
                **times,
            }
        )
    landing.write(out_dir, PRODUCT, "funds.jsonl", FUNDS, funds)
