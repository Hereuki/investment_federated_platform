"""The invented stand-in taxonomies, as plain lists for the generators.

The source of these lists is ontology/taxonomies/<scheme>.ttl. A check in
tests/semantics/ fails when a list here differs from its scheme, so the two
cannot drift apart.

The contract plans a generated copy for the generators
(generated/taxonomies/<scheme>.json, docs/contracts/generated-layout.md,
7.12): per concept its code, id, label, level and the code of its broader
concept. No compiler exists yet. Until it does, this module holds the same
lists (generated-layout.md, 3.5).

The id of a concept's entity is the id prefix of its scheme plus its code:
SEC-, EST-, FAC-, REG-, MAC-.

No licence for a commercial taxonomy is held. Every name and code here is
invented, and no code has the form of the codes of a real scheme: sector
codes are a letter, a digit and a small letter (A, A1, A1a); the codes of the
ESG topics start with XA, XB or XC, which are no initials.
"""

from __future__ import annotations


def _sector_nodes() -> tuple[dict, ...]:
    """Scheme sector-standin: 4 sectors, 3 groups each, 2 industries each (40 nodes).

    The code of a node is the key at the end of its label: A, A1, A1a.
    """
    nodes = []
    for sector in "ABCD":
        nodes.append({"code": sector, "name": f"Stand-in Sector {sector}", "level": 1, "parent": None})
        for group_number in (1, 2, 3):
            group = f"{sector}{group_number}"
            nodes.append({"code": group, "name": f"Stand-in Group {group}", "level": 2, "parent": sector})
            for small in "ab":
                industry = f"{group}{small}"
                nodes.append({"code": industry, "name": f"Stand-in Industry {industry}", "level": 3, "parent": group})
    return tuple(nodes)


SECTOR_NODES = _sector_nodes()

# The level-3 codes: an issuer is classified at the lowest level.
SECTOR_LEAVES = tuple(node["code"] for node in SECTOR_NODES if node["level"] == 3)

# How many characters of a level-3 code name its sector and its group.
SECTOR_CODE_LENGTH = {1: 1, 2: 2}


def _esg_topics() -> tuple[dict, ...]:
    """Scheme esg-standin: 3 pillars, 3 topics each (12 nodes)."""
    nodes = []
    for pillar in ("XA", "XB", "XC"):
        nodes.append({"code": pillar, "name": f"Stand-in Pillar {pillar}", "level": 1, "parent": None})
        for topic_number in (1, 2, 3):
            topic = f"{pillar}{topic_number}"
            nodes.append({"code": topic, "name": f"Stand-in Topic {topic}", "level": 2, "parent": pillar})
    return tuple(nodes)


ESG_TOPICS = _esg_topics()

# Scheme riskfactor-standin: (code, name).
RISK_FACTORS = (
    ("VALUE", "Stand-in Value Factor"),
    ("MOMENTUM", "Stand-in Momentum Factor"),
    ("SIZE", "Stand-in Size Factor"),
    ("QUALITY", "Stand-in Quality Factor"),
    ("LOWVOL", "Stand-in Low Volatility Factor"),
    ("GROWTH", "Stand-in Growth Factor"),
    ("CARRY", "Stand-in Carry Factor"),
    ("TERM", "Stand-in Term Factor"),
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


def topic_id(code: str) -> str:
    return f"EST-{code}"


def factor_id(code: str) -> str:
    return f"FAC-{code}"


def regulation_id(code: str) -> str:
    return f"REG-{code}"


def indicator_id(code: str) -> str:
    return f"MAC-{code}"
