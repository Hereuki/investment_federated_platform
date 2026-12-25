"""The planted cases of the demo world.

Every value here is copied from docs/contracts/demo-world.md, section 7. A
planted value is binding: tests in other parts of the platform assert it. Do
not change one without changing the contract first.

The checks in tests/semantics/ keep their own copy of these values
(fixtures/data-products/demo_world.yaml), so a typing mistake here is found.

Everything is invented. No real person, client, issuer or fund appears.
"""

from __future__ import annotations

SEED = 20261221

# Cell -> region (section 1).
CELLS = {"eu": "EU", "us": "US"}


def region_of(cell: str) -> str:
    return CELLS[cell]


# --- 7.1 Anchor entities (global, behind no wall) ---------------------------

# Issuer id -> name, country, currency of its shares, sector code (level 3).
# Country and currency are our choice where the contract gives none; the
# currencies of INS-GL-0001, INS-GL-0003 and INS-GL-0042 are planted.
ISSUERS = {
    "ISS-GL-0001": {"name": "Northwind Energy SE", "country": "DE", "currency": "EUR", "sector": "A1a"},
    "ISS-GL-0002": {"name": "Brightwater Utilities plc", "country": "GB", "currency": "GBP", "sector": "A1a"},
    "ISS-GL-0003": {"name": "Cobalt Semiconductors Inc", "country": "US", "currency": "USD", "sector": "B1a"},
    "ISS-GL-0005": {"name": "Meridian Power SA", "country": "FR", "currency": "EUR", "sector": "A1a"},
    "ISS-GL-0006": {"name": "Tessel Precision KK", "country": "JP", "currency": "JPY", "sector": "B1b"},
    "ISS-GL-0042": {"name": "Halcyon Robotics AG", "country": "CH", "currency": "CHF", "sector": "B1b"},
}

# Issuers that take part in a planted peer or supply link. They get no other
# link of those kinds.
LINK_ANCHORS = ("ISS-GL-0001", "ISS-GL-0002", "ISS-GL-0003", "ISS-GL-0005", "ISS-GL-0006", "ISS-GL-0042")

# Northwind Energy SE has exactly these two peers.
PEERS = (("ISS-GL-0001", "ISS-GL-0002"), ("ISS-GL-0001", "ISS-GL-0005"))

# (supplier, customer, share of the supplier's revenue in percent).
# Halcyon Robotics AG has exactly these two suppliers. Cobalt Semiconductors Inc
# has exactly one supplier, Meridian Power SA: the second step of Halcyon's
# supply chain (research-q11, branch 39).
SUPPLY_LINKS = (
    ("ISS-GL-0003", "ISS-GL-0042", "35.0"),
    ("ISS-GL-0005", "ISS-GL-0003", "4.0"),
    ("ISS-GL-0006", "ISS-GL-0042", "20.0"),
)

# The venue of INS-GL-0001. The other venues are our choice (seedlib.world).
VENUE_OF_NORTHWIND = "VEN-XSTA"
VENUE_NAME = "Stand-in Exchange A"

# Closing price on the demo date.
LAST_CLOSE = {
    "INS-GL-0001": "48.20",
    "INS-GL-0003": "131.75",
    "INS-GL-0042": "88.40",
}

# (person, name, issuer, role title, governance body). The two people are the
# only officers of ISS-GL-0001. Henrik Daalgaard also leads ISS-GL-0060, so
# that every issuer has one chief executive. The two issuers get no other
# officer.
OFFICERS = (
    ("PER-GL-0001", "Ingrid Solberg", "ISS-GL-0001", "Chief Executive Officer", "executive"),
    ("PER-GL-0002", "Henrik Daalgaard", "ISS-GL-0001", "Chair of the Board", "board"),
    ("PER-GL-0002", "Henrik Daalgaard", "ISS-GL-0060", "Chief Executive Officer", "executive"),
)

# Northwind Energy SE has exactly one macro sensitivity: (issuer, indicator, beta).
MACRO_SENSITIVITY = ("ISS-GL-0001", "MAC-0005", "0.75")

# ESG assessment ESG-GL-0001 of Northwind Energy SE.
ESG_NORTHWIND = {"assessment": "ESG-GL-0001", "total_score": "62", "valid_from": "2026-11-30"}

AURORA = {
    "fund": "FND-GL-0001",
    "name": "Aurora Global Equity Fund",
    "portfolio": "PRT-FND-GL-0001",
    "domicile": "JUR-IE",
    "regulation": "REG-GL-01",
    "benchmark": "BMK-GL-0001",
}

BENCHMARKS = (
    ("BMK-GL-0001", "Stand-in World Index", "USD"),
    ("BMK-GL-0002", "Stand-in Euro Bond Index", "EUR"),
)

# (id, name, country code).
JURISDICTIONS = (
    ("JUR-LU", "Luxembourg", "LU"),
    ("JUR-IE", "Ireland", "IE"),
    ("JUR-DE", "Germany", "DE"),
    ("JUR-GB", "United Kingdom", "GB"),
    ("JUR-US", "United States", "US"),
    ("JUR-KY", "Cayman Islands", "KY"),
)

# --- 7.2 P1: the restatement -------------------------------------------------

RESTATEMENT_HOLDING = "HLD-PRT-FND-GL-0001-INS-GL-0003"

# (valid_from, known_at, weight_pct, quantity). valid_to is open on all three.
RESTATEMENT_ROWS = (
    ("2026-06-30", "2026-06-30T18:00:00Z", "4.0", 100000),
    ("2026-06-30", "2026-07-15T09:00:00Z", "4.2", 100000),
    ("2026-09-30", "2026-09-30T18:00:00Z", "4.5", 104000),
)

# --- 7.3 P2: walled facts, with markers unique to each wall ------------------

MANDATES = {
    "eu": (
        {
            "wall": "M-EU-001",
            "mandate": "MND-EU-001",
            "name": "Lindqvist Pension Mandate",
            "objective": "Long-term real return for pension liabilities. WALLMARK-MEU001-K7Q2",
            "portfolio": "PRT-EU-M001",
            "nav_amount": "710001.11",
            "currency": "EUR",
            "client": "CLI-EU-0001",
            "client_name": "Lindqvist Pension Trust",
            "client_type": "pension_fund",
            "contact": "CCT-EU-0001",
            "contact_name": "Maja Lindqvist",
            "benchmark": "BMK-GL-0001",
            "regulation": "REG-EU-01",
            "excluded_sector": "SEC-C2b",
            "exclusion_text": "No investments in Stand-in Industry C2b",
            "issuer_limit": "5",
            "limit_text": "At most 5 percent of portfolio value in one issuer",
        },
        {
            "wall": "M-EU-002",
            "mandate": "MND-EU-002",
            "name": "Okafor Family Office Mandate",
            "objective": "Capital preservation with income. WALLMARK-MEU002-P4X9",
            "portfolio": "PRT-EU-M002",
            "nav_amount": "720002.22",
            "currency": "EUR",
            "client": "CLI-EU-0002",
            "client_name": "Okafor Family Office",
            "client_type": "family_office",
            "contact": "CCT-EU-0002",
            "contact_name": "Chidi Okafor",
            "benchmark": "BMK-GL-0002",
            "regulation": "REG-EU-01",
            "excluded_sector": "SEC-B1a",
            "exclusion_text": "No investments in Stand-in Industry B1a",
            "issuer_limit": "10",
            "limit_text": "At most 10 percent of portfolio value in one issuer",
        },
    ),
    "us": (
        {
            "wall": "M-US-001",
            "mandate": "MND-US-001",
            "name": "Harcourt Endowment Mandate",
            "objective": "Perpetual endowment growth. WALLMARK-MUS001-B3N6",
            "portfolio": "PRT-US-M001",
            "nav_amount": "810001.44",
            "currency": "USD",
            "client": "CLI-US-0001",
            "client_name": "Harcourt University Endowment",
            "client_type": "endowment",
            "contact": "CCT-US-0001",
            "contact_name": "Eleanor Harcourt",
            "benchmark": "BMK-GL-0001",
            "regulation": "REG-US-01",
            "excluded_sector": "SEC-C2b",
            "exclusion_text": "No investments in Stand-in Industry C2b",
            "issuer_limit": "5",
            "limit_text": "At most 5 percent of portfolio value in one issuer",
        },
        {
            "wall": "M-US-002",
            "mandate": "MND-US-002",
            "name": "Delgado Foundation Mandate",
            "objective": "Grant funding with low volatility. WALLMARK-MUS002-H5V1",
            "portfolio": "PRT-US-M002",
            "nav_amount": "820002.55",
            "currency": "USD",
            "client": "CLI-US-0002",
            "client_name": "Delgado Foundation",
            "client_type": "foundation",
            "contact": "CCT-US-0002",
            "contact_name": "Rafael Delgado",
            "benchmark": "BMK-GL-0002",
            "regulation": "REG-US-01",
            "excluded_sector": "SEC-B1a",
            "exclusion_text": "No investments in Stand-in Industry B1a",
            "issuer_limit": "10",
            "limit_text": "At most 10 percent of portfolio value in one issuer",
        },
    ),
}

# Deal events behind the restricted list of the cell. The first one carries
# the two markers of the wall. The second one must carry no marker.
DEALS = {
    "eu": {
        "wall": "RL-EU-01",
        "currency": "EUR",
        "first": {
            "deal": "DEAL-EU-0001",
            "target": "ISS-GL-0002",
            "status": "pending",
            "headline": "Project WALLMARK-RLEU01-D8T5: possible offer for Brightwater Utilities plc",
            "indicative_value": "730001.33",
        },
        "second": {"deal": "DEAL-EU-0002", "target": "ISS-GL-0017", "status": "pending"},
    },
    "us": {
        "wall": "RL-US-01",
        "currency": "USD",
        "first": {
            "deal": "DEAL-US-0001",
            "target": "ISS-GL-0003",
            "status": "pending",
            "headline": "Project WALLMARK-RLUS01-J2C8: possible offer for Cobalt Semiconductors Inc",
            "indicative_value": "830001.66",
        },
        "second": {"deal": "DEAL-US-0002", "target": "ISS-GL-0021", "status": "pending"},
    },
}

# Planted holdings of the first mandate portfolio, the same in both cells:
# (instrument, quantity, weight in percent). The quantities follow from the
# rule below; the generator computes them and stops when they differ.
MANDATE_1_HOLDINGS = (
    ("INS-GL-0001", 457, "3.1"),
    ("INS-GL-0042", 182, "2.4"),
)

# The quantity of a mandate holding (section 7.3):
#   quantity = weight / 100 x portfolio value / value of one unit,
# rounded half up, at least 1. The value of one unit is the close of the demo
# date, turned into euro with these invented rates, and for a portfolio in
# US dollars multiplied by USD_PER_EUR. One unit is one share, or 100 of face
# value of a bond (a bond's close is a percent of its face value). The rates
# are no data product; they are fixed here.
EUR_VALUE_OF_ONE = {"EUR": "1", "CHF": "1.06", "GBP": "1.17", "SEK": "0.088", "JPY": "0.0061"}
USD_PER_EUR = "1.14"

# The weights of the twenty holdings of a mandate portfolio add up to a
# number in this range: the holdings are a part of the portfolio.
WEIGHT_SUM_RANGE = ("30.0", "65.0")

# Instruments a mandate portfolio must not hold.
MANDATE_1_NEVER = ("INS-GL-0003",)
MANDATE_2_NEVER = ("INS-GL-0001", "INS-GL-0042")

# Weight bands (operation holding_totals): "large" is 3.0 or more, "other" is
# below 3.0. No weight is above 5.0. Counts per mandate portfolio, planted
# holdings included.
BAND_LIMIT = "3.0"
MAX_WEIGHT = "5.0"
HOLDINGS_PER_MANDATE = 20
LARGE_HOLDINGS = {1: 3, 2: 6}

# Factor exposures, the same in both cells:
# (factor code, value on 11 December, value on 18 December).
# The change over the week is not typed here: the generator takes the
# difference of the two values.
EXPOSURES = {
    1: (
        ("VALUE", "0.37", "0.42"),
        ("MOMENTUM", "-0.19", "-0.31"),
        ("SIZE", "0.10", "0.18"),
        ("GROWTH", "0.13", "0.09"),
        ("QUALITY", "0.04", "0.07"),
        ("LOWVOL", "-0.03", "-0.05"),
        ("CARRY", "0.02", "0.03"),
        ("TERM", "-0.02", "-0.02"),
    ),
    2: (
        ("QUALITY", "0.28", "0.33"),
        ("MOMENTUM", "0.33", "0.27"),
        ("LOWVOL", "0.11", "0.21"),
        ("CARRY", "0.19", "0.15"),
        ("VALUE", "-0.05", "-0.12"),
        ("GROWTH", "-0.11", "-0.08"),
        ("SIZE", "0.07", "0.05"),
        ("TERM", "0.00", "0.01"),
    ),
}

# The two record versions of every exposure: (valid_from, computed_at).
EXPOSURE_WEEK_BEFORE = ("2026-12-11", "2026-12-11T06:00:00Z")
EXPOSURE_DEMO_DATE = ("2026-12-18", "2026-12-18T06:00:00Z")

# --- 7.4 P3: region-resident rows --------------------------------------------

# (fund, name, registration number = the residency marker, domicile, regulation, currency).
# The currency is our choice.
REGIONAL_FUNDS = {
    "eu": (
        ("FND-EU-0001", "Atlas Europe Equity Fund", "RESMARK-EU-R6L3", "JUR-LU", "REG-EU-02", "EUR"),
        ("FND-EU-0002", "Borealis Euro Bond Fund", "RESMARK-EU-T2H8", "JUR-LU", "REG-EU-02", "EUR"),
        ("FND-EU-0003", "Cassini Ireland Income Fund", "RESMARK-EU-V5N1", "JUR-IE", "REG-EU-02", "EUR"),
    ),
    "us": (
        ("FND-US-0001", "Liberty US Equity Fund", "RESMARK-US-W9G4", "JUR-US", "REG-US-02", "USD"),
        ("FND-US-0002", "Monument Core Bond Fund", "RESMARK-US-Y3K7", "JUR-US", "REG-US-02", "USD"),
        ("FND-US-0003", "Pioneer Cayman Growth Fund", "RESMARK-US-Z6M2", "JUR-KY", "REG-US-02", "USD"),
    ),
}

# Domiciles no global fund may use: the ops questions expect exactly the two
# regional funds there (section 8, ops-q1).
DOMICILES_KEPT_FOR_REGIONAL_FUNDS = ("JUR-LU", "JUR-US")

# --- 7.5 P4: rows that ingestion must reject ---------------------------------


def rejected_holdings(cell: str) -> list[dict]:
    """The four planted bad rows of internal.holdings, with the reason for each.

    Each row is wrong in the one way its reason names. The second one cannot
    avoid a second fault: its portfolio does not exist either. The wall stage
    comes first, so the reason is still unknown_wall.
    """
    region = region_of(cell)
    return [
        {
            "reason": "missing_wall_tag",
            "holding_id": f"HLD-PRT-{region}-M001-INS-GL-0050",
            "mandate_id": "",
            "portfolio_id": f"PRT-{region}-M001",
            "instrument_id": "INS-GL-0050",
            "quantity": 1000,
            "weight_pct": "1.0",
        },
        {
            "reason": "unknown_wall",
            "holding_id": f"HLD-PRT-{region}-M999-INS-GL-0051",
            "mandate_id": f"M-{region}-999",
            "portfolio_id": f"PRT-{region}-M999",
            "instrument_id": "INS-GL-0051",
            "quantity": 1000,
            "weight_pct": "1.0",
        },
        {
            "reason": "shape_violation",
            "holding_id": f"HLD-PRT-{region}-M001-INS-GL-0053",
            "mandate_id": f"M-{region}-001",
            "portfolio_id": f"PRT-{region}-M001",
            "instrument_id": "INS-GL-0053",
            "quantity": 1000,
            "weight_pct": "-3.0",
        },
        {
            "reason": "unresolved_entity",
            "holding_id": f"HLD-PRT-{region}-M002-INS-GL-9999",
            "mandate_id": f"M-{region}-002",
            "portfolio_id": f"PRT-{region}-M002",
            "instrument_id": "INS-GL-9999",
            "quantity": 1000,
            "weight_pct": "1.0",
        },
    ]


# Instruments named by a planted bad row. No good holding of the first
# mandate portfolio uses them, so no holding id appears twice.
REJECT_INSTRUMENTS = ("INS-GL-0050", "INS-GL-0051", "INS-GL-0053")


def rejected_client(cell: str) -> dict:
    """The planted bad row of internal.clients: resident in the other region."""
    region = region_of(cell)
    other = "US" if region == "EU" else "EU"
    return {
        "reason": "wrong_residency",
        "client_id": f"CLI-{region}-0099",
        "mandate_id": f"M-{region}-001",
        "domicile_region": other,
    }


# --- 7.6 The planted quality case --------------------------------------------

ESG_FUTURE = ("ESG-GL-0058", "ESG-GL-0059", "ESG-GL-0060")
# Far in the future, so that the demo has no last day on which it is valid.
ESG_FUTURE_DATE = "2099-12-31"

# --- 7.8 Stewardship engagements and ESG topics --------------------------------

# The first engagement of each cell, ENG-<R>-0001. It names Halcyon Robotics
# AG, the issuer a test restricts later (case P5).
ENGAGEMENT = {
    "number": 1,
    "issuer": "ISS-GL-0042",
    "subject": "executive pay",
    "status": "open",
    "date": "2026-03-30",
}

# The subject at the end of a summary decides the topic of the engagement:
# subject -> code of the stand-in ESG topic. No subject maps to XA3.
ENGAGEMENT_SUBJECTS = {
    "emissions reporting": "XA1",
    "water use": "XA2",
    "workplace safety": "XB1",
    "labour standards at suppliers": "XB2",
    "data privacy": "XB3",
    "board independence": "XC1",
    "executive pay": "XC2",
    "lobbying disclosure": "XC3",
}


def engagement_summary(issuer_name: str, subject: str) -> str:
    return f"Dialogue with {issuer_name} on {subject}."


def named_issuers() -> frozenset[str]:
    """Every issuer the demo world names: the planted issuers, the issuers of
    the planted officers and the targets of the planted deal events of both
    cells. A generated engagement is held with none of them."""
    named = set(ISSUERS)
    named.update(issuer for _person, _name, issuer, _title, _body in OFFICERS)
    for deals in DEALS.values():
        named.update(deals[key]["target"] for key in ("first", "second"))
    return frozenset(named)

# --- Ticks (section 8, "Ticks", and docs/contracts/api/stream.md, 5.2) -------

TICK_INSTRUMENTS = ("INS-GL-0001", "INS-GL-0002", "INS-GL-0003", "INS-GL-0004", "INS-GL-0005")
TICK_PRICE_BAND = "0.10"   # a price stays within 10 percent of the last close
TICK_MARK_BAND = "0.01"    # the mark stays within 1 percent of the planted portfolio value
BAD_TICK_NUMBER = 50       # the 50th tick after each start has value -1
BAD_TICK_VALUE = "-1"

# --- Markers -----------------------------------------------------------------


def wall_markers(cell: str) -> dict[str, tuple[str, str]]:
    """Wall id -> (text marker, number marker) of that cell."""
    out = {}
    for mandate in MANDATES[cell]:
        out[mandate["wall"]] = (mandate["objective"].split()[-1], mandate["nav_amount"])
    deal = DEALS[cell]
    text = deal["first"]["headline"].split(":")[0].split()[-1]
    out[deal["wall"]] = (text, deal["first"]["indicative_value"])
    return out


def residency_markers(cell: str) -> tuple[str, ...]:
    return tuple(fund[2] for fund in REGIONAL_FUNDS[cell])
