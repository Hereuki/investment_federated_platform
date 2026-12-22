"""The invented stand-in taxonomies, as plain lists for the generators.

The source of these lists is ontology/taxonomies/<scheme>.ttl. A check in
tests/semantics/ fails when a list here differs from its scheme, so the two
cannot drift apart.

The contract plans a generated copy for the generators
(generated/taxonomies/<scheme>.json, docs/contracts/generated-layout.md, 7.1).
Its format is not written down yet and no compiler exists in this branch.
When it exists, this module can read those files instead.*

No licence for a commercial taxonomy is held. Every name and code here is
invented.
"""

from __future__ import annotations


def _sector_nodes() -> tuple[dict, ...]:
    """Scheme sector-standin: 4 sectors, 3 groups each, 2 industries each (40 nodes)."""
    nodes = []
    for sector_number, letter in enumerate("ABCD", start=1):
        sector = f"{sector_number}0"
        nodes.append({"code": sector, "name": f"Stand-in Sector {letter}", "level": 1, "parent": None})
        for group_number in (1, 2, 3):
            group = f"{sector}{group_number}0"
            group_key = f"{letter}{group_number}"
            nodes.append({"code": group, "name": f"Stand-in Group {group_key}", "level": 2, "parent": sector})
            for industry_number, small in enumerate("ab", start=1):
                nodes.append(
                    {
                        "code": f"{group}{industry_number}0",
                        "name": f"Stand-in Industry {group_key}{small}",
                        "level": 3,
                        "parent": group,
                    }
                )
    return tuple(nodes)


SECTOR_NODES = _sector_nodes()

# The level-3 codes: an issuer is classified at the lowest level.
SECTOR_LEAVES = tuple(node["code"] for node in SECTOR_NODES if node["level"] == 3)

# Scheme riskfactor-standin: (code, name).
RISK_FACTORS = (
    ("VALUE", "Stand-in Value Factor"),
    ("MOMENTUM", "Stand-in Momentum Factor"),
    ("SIZE", "Stand-in Size Factor"),
    ("QUALITY", "Stand-in Quality Factor"),
    ("LOWVOL", "Stand-in Low Volatility Factor"),
    ("GROWTH", "Stand-in Growth Factor"),
    ("YIELD", "Stand-in Yield Factor"),
    ("LIQUIDITY", "Stand-in Liquidity Factor"),
)

# Scheme regulation-standin: (code, name).
REGULATIONS = (
    ("GL-01", "Stand-in cross-border fund rule"),
    ("GL-02", "Stand-in disclosure rule"),
    ("EU-01", "Stand-in EU suitability rule"),
    ("EU-02", "Stand-in EU retail fund rule"),
    ("US-01", "Stand-in US adviser rule"),
    ("US-02", "Stand-in US registered fund rule"),
)

# Scheme macro-standin: (code, name, unit). The unit is not part of the
# scheme; it is the unit in which the generator states the indicator's values.
MACRO_INDICATORS = (
    ("0001", "Stand-in Policy Rate", "pct"),
    ("0002", "Stand-in Price Rise Rate", "pct"),
    ("0003", "Stand-in Output Growth", "pct"),
    ("0004", "Stand-in Jobless Rate", "pct"),
    ("0005", "Stand-in Energy Price Index", "index"),
    ("0006", "Stand-in Currency Index", "index"),
    ("0007", "Stand-in Credit Spread", "pct"),
    ("0008", "Stand-in Business Confidence Index", "index"),
)


def sector_id(code: str) -> str:
    return f"SEC-{code}"


def factor_id(code: str) -> str:
    return f"FAC-{code}"


def regulation_id(code: str) -> str:
    return f"REG-{code}"


def indicator_id(code: str) -> str:
    return f"MAC-{code}"
