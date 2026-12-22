"""The facts of the global demo world that several generators must agree on.

Sixty issuers, their ninety instruments, four venues and the last closing
price of every instrument. A generator of a cell (holdings, deal events,
ticks) reads them here, so that it names the same issuers and instruments as
the global reference products.

Everything is invented. Company names are built from made-up syllables. They
were not checked against a company register.*

The identifiers ISIN, LEI and MIC are public ISO forms, not licensed
taxonomies. Every value is invented and starts with letters that mark it as
such: "ZZ" for an ISIN (a country code that ISO keeps free for private use)
and "ZZZZ00IFPSYNTH" for an LEI.*
"""

from __future__ import annotations

import functools
from decimal import Decimal

from . import planted, standin
from .rng import Stream

ISSUER_COUNT = 60
SHARE_COUNT = 60
BOND_COUNT = 30

# (country, currency, legal form). The planted issuers use the same pairs.
_COUNTRIES = (
    ("DE", "EUR", "AG"),
    ("FR", "EUR", "SA"),
    ("GB", "GBP", "plc"),
    ("US", "USD", "Inc"),
    ("JP", "JPY", "KK"),
    ("NL", "EUR", "NV"),
    ("CH", "CHF", "AG"),
    ("SE", "SEK", "AB"),
    ("IT", "EUR", "SpA"),
    ("ES", "EUR", "SA"),
)

# Made-up syllables for the first word of a company name.
_NAME_STARTS = (
    "Ald", "Bryn", "Cald", "Dren", "Esk", "Fyr", "Gant", "Hesk", "Ivor", "Jast", "Kest", "Lund",
    "Morv", "Nyth", "Orl", "Pryd", "Quen", "Rask", "Sund", "Tarv", "Ulm", "Vesk", "Wyst", "Yend", "Zarn",
)
_NAME_ENDS = ("ara", "eon", "ica", "ova", "une", "yra", "elle", "omar", "astra", "ivo")
# Built words that are known names of something real.
_NAMES_NOT_USED = frozenset({"Aldara"})

# What a company does, by the letter of its sector (the first character of
# its sector code). The stand-in sector labels say nothing about a line of
# business; these words only make the companies of one sector look alike.
_BUSINESS = {
    "A": ("Power", "Grid", "Hydro", "Wind", "Solar", "Heat", "Gasworks"),
    "B": ("Semiconductors", "Robotics", "Precision", "Sensors", "Optics", "Automation", "Circuits"),
    "C": ("Foods", "Textiles", "Brewing", "Dairy", "Apparel", "Beverages", "Homeware"),
    "D": ("Logistics", "Shipping", "Rail", "Freight", "Harbour", "Aviation", "Cement"),
}

# (id, name, country, market code). VEN-XSTA is planted. The codes of the
# other three were chosen so that none is a market code registered under
# ISO 10383 (list read on 2026-12-22): the letter C is skipped for that reason.
VENUES = (
    ("VEN-XSTA", "Stand-in Exchange A", "DE", "XSTA"),
    ("VEN-XSTB", "Stand-in Exchange B", "GB", "XSTB"),
    ("VEN-XSTD", "Stand-in Exchange D", "US", "XSTD"),
    ("VEN-XSTG", "Stand-in Exchange G", "JP", "XSTG"),
)

_VENUE_OF_CURRENCY = {
    "EUR": "VEN-XSTA",
    "CHF": "VEN-XSTA",
    "SEK": "VEN-XSTA",
    "GBP": "VEN-XSTB",
    "USD": "VEN-XSTD",
    "JPY": "VEN-XSTG",
}

# The four global funds: (fund, name, currency, domicile, regulation, benchmark, what it holds).
# The first one is planted. No global fund is domiciled in JUR-LU or JUR-US:
# the ops questions expect exactly the two regional funds there.
GLOBAL_FUNDS = (
    (
        planted.AURORA["fund"],
        planted.AURORA["name"],
        "USD",
        planted.AURORA["domicile"],
        planted.AURORA["regulation"],
        planted.AURORA["benchmark"],
        "shares",
    ),
    ("FND-GL-0002", "Castellan Euro Bond Fund", "EUR", "JUR-DE", "REG-GL-01", "BMK-GL-0002", "bonds"),
    ("FND-GL-0003", "Dunmore Global Income Fund", "USD", "JUR-GB", "REG-GL-02", "BMK-GL-0001", "mixed"),
    ("FND-GL-0004", "Fennick Offshore Growth Fund", "USD", "JUR-KY", "REG-GL-02", "BMK-GL-0001", "shares"),
)


def fund_portfolio_id(fund_id: str) -> str:
    return f"PRT-{fund_id}"


# The day five issuers moved to another sector node.
SECTOR_MOVE_DAY = "2026-04-01"
SECTOR_MOVES = 5


def issuer_id(number: int) -> str:
    return f"ISS-GL-{number:04d}"


def share_id(number: int) -> str:
    return f"INS-GL-{number:04d}"


def bond_id(number: int) -> str:
    return f"INS-GL-{100 + number:04d}"


def _letters_as_digits(value: str) -> str:
    return "".join(str(int(char, 36)) for char in value)


def lei(number: int) -> str:
    """An invented LEI with correct check digits (ISO 17442)."""
    base = f"ZZZZ00IFPSYNTH{number:04d}"
    check = 98 - int(_letters_as_digits(base) + "00") % 97
    return f"{base}{check:02d}"


def isin(kind: str, number: int) -> str:
    """An invented ISIN with a correct check digit (ISO 6166). `kind` is E (share) or B (bond)."""
    base = f"ZZIFP{kind}{number:05d}"
    digits = _letters_as_digits(base)
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char) * (2 if position % 2 == 0 else 1)
        total += value // 10 + value % 10
    return f"{base}{(10 - total % 10) % 10}"


@functools.lru_cache(maxsize=8)
def issuers(seed: int) -> tuple[dict, ...]:
    """The sixty issuers: id, number, name, country, currency, sector, previous_sector, lei."""
    rng = Stream(seed, "world", "issuers")
    words = [
        start + end
        for start in _NAME_STARTS
        for end in _NAME_ENDS
        if start + end not in _NAMES_NOT_USED
    ]
    words = rng.shuffled(words)
    leaves = rng.shuffled(standin.SECTOR_LEAVES)
    out = []
    generated = 0
    for number in range(1, ISSUER_COUNT + 1):
        ident = issuer_id(number)
        if ident in planted.ISSUERS:
            fixed = planted.ISSUERS[ident]
            row = {
                "name": fixed["name"],
                "country": fixed["country"],
                "currency": fixed["currency"],
                "sector": fixed["sector"],
            }
        else:
            sector = leaves[generated % len(leaves)]
            country, currency, legal_form = rng.choice(_COUNTRIES)
            business = rng.choice(_BUSINESS[sector[0]])
            row = {
                "name": f"{words[generated]} {business} {legal_form}",
                "country": country,
                "currency": currency,
                "sector": sector,
            }
            generated += 1
        row.update({"id": ident, "number": number, "previous_sector": None, "lei": lei(number)})
        out.append(row)
    free = [row for row in out if row["id"] not in planted.ISSUERS]
    for row in rng.sample(free, SECTOR_MOVES):
        row["previous_sector"] = rng.choice([leaf for leaf in standin.SECTOR_LEAVES if leaf != row["sector"]])
    names = [row["name"] for row in out]
    if len(set(names)) != len(names):
        raise RuntimeError("two issuers got the same name")
    return tuple(out)


def issuer(seed: int, ident: str) -> dict:
    for row in issuers(seed):
        if row["id"] == ident:
            return row
    raise KeyError(ident)


@functools.lru_cache(maxsize=8)
def instruments(seed: int) -> tuple[dict, ...]:
    """The ninety instruments: id, name, type, currency, issuer, venue, isin.

    INS-GL-0001 to 0060 are the ordinary shares of the issuer with the same
    number. INS-GL-0101 to 0130 are bonds of the issuers 1 to 30.
    """
    all_issuers = issuers(seed)
    out = []
    for number in range(1, SHARE_COUNT + 1):
        owner = all_issuers[number - 1]
        out.append(
            {
                "id": share_id(number),
                "name": f"{owner['name']} ordinary shares",
                "type": "equity",
                "currency": owner["currency"],
                "issuer": owner["id"],
                "venue": _VENUE_OF_CURRENCY[owner["currency"]],
                "isin": isin("E", number),
            }
        )
    for number in range(1, BOND_COUNT + 1):
        owner = all_issuers[number - 1]
        rng = Stream(seed, "world", "bond", str(number))
        coupon = Decimal(rng.between(5, 23)) / 4
        year = rng.between(2028, 2036)
        out.append(
            {
                "id": bond_id(number),
                "name": f"{owner['name']} {coupon:.2f}% notes {year}",
                "type": "bond",
                "currency": owner["currency"],
                "issuer": owner["id"],
                "venue": _VENUE_OF_CURRENCY[owner["currency"]],
                "isin": isin("B", number),
            }
        )
    if out[0]["venue"] != planted.VENUE_OF_NORTHWIND:
        raise RuntimeError("INS-GL-0001 must be listed on the planted venue")
    return tuple(out)


def instrument(seed: int, ident: str) -> dict:
    for row in instruments(seed):
        if row["id"] == ident:
            return row
    raise KeyError(ident)


def shares(seed: int) -> tuple[dict, ...]:
    return tuple(row for row in instruments(seed) if row["type"] == "equity")


def bonds(seed: int) -> tuple[dict, ...]:
    return tuple(row for row in instruments(seed) if row["type"] == "bond")


def sector_of_instrument(seed: int, ident: str) -> str:
    """The sector code (level 3) of the issuer of an instrument, as of the demo date."""
    return issuer(seed, instrument(seed, ident)["issuer"])["sector"]


# A share in this currency is quoted in whole units, and a hundred times
# higher than in the others.
_WHOLE_UNIT_CURRENCIES = frozenset({"JPY"})


def price_step(seed: int, instrument_id: str) -> Decimal:
    """The smallest step of a price of an instrument: 0.01, or 1 for a share quoted in whole units.

    A bond is quoted in percent of its face value, with two decimals, in every currency.
    """
    row = instrument(seed, instrument_id)
    if row["type"] == "equity" and row["currency"] in _WHOLE_UNIT_CURRENCIES:
        return Decimal("1")
    return Decimal("0.01")


def last_close(seed: int, instrument_id: str) -> Decimal:
    """The closing price of an instrument on the demo date.

    Read by market.eod_prices (the last point of each series) and by
    market.ticks (the middle of each price walk).
    """
    if instrument_id in planted.LAST_CLOSE:
        return Decimal(planted.LAST_CLOSE[instrument_id])
    row = instrument(seed, instrument_id)
    rng = Stream(seed, "world", "last_close", instrument_id)
    if row["type"] == "bond":
        return rng.scaled(9200, 10800, 2)
    if price_step(seed, instrument_id) == 1:
        return rng.scaled(800, 40000, 0)
    return rng.scaled(800, 40000, 2)
