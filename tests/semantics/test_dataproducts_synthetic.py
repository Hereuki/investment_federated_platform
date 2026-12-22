"""Data products: the generated data is plainly invented.

Test cases DPR-11 and DPR-18 of docs/test-plans/data-products.md. No licence
for a commercial taxonomy is held and no real issuer, person or client may
appear. The lists of what to look for are kept in this folder:
denylist.yaml (licensed schemes) and fixtures/data-products/real_patterns.yaml.
"""

import re

import pytest

import dplib
import semlib
from dplib import CELLS, FIXTURES, SCOPES

semlib.require_folder("data-products")

WORLD = dplib.world()
REAL = semlib.load_yaml(FIXTURES / "real_patterns.yaml")

NO_CROSSWALK = (
    "expected to fail until a contract change: docs/contracts/demo-world.md plants no dated identifier crosswalk, "
    "and the row budget of reference.security_master (274) is used up by 90 instruments, their 180 links and 4 venues"
)


def texts(scope):
    """Every text value of a pack: (product, object, column, value)."""
    for ident, name, _, row in dplib.all_rows(scope):
        for column, value in row.items():
            if isinstance(value, str):
                yield ident, name, column, value


@pytest.mark.parametrize("scope", SCOPES)
def test_dpr11_no_name_of_a_licensed_scheme_in_generated_data(scope, denylist):
    found = semlib.scan_denylist(dplib.all_text(scope), denylist)
    assert not found, found


def test_dpr11_the_search_for_licensed_names_finds_a_planted_one(denylist):
    """The search is not empty: a made-up row with such a name is found."""
    line = dplib.raw_lines("global", "reference.issuers", "issuers.jsonl")[0]
    assert semlib.scan_denylist(line, denylist) == []
    assert semlib.scan_denylist(line.replace("Northwind", "Canary Category Name"), denylist)
    assert semlib.scan_denylist(line.replace("Northwind", denylist["acronyms"][0]), denylist)


@pytest.mark.parametrize("scope", SCOPES)
@pytest.mark.parametrize("pattern", REAL["patterns"], ids=[pattern["name"] for pattern in REAL["patterns"]])
def test_dpr11_no_real_looking_contact_detail_in_generated_data(scope, pattern):
    found = re.findall(pattern["regex"], dplib.all_text(scope))
    assert not found, found[:5]


def test_dpr11_the_search_for_contact_details_finds_planted_ones():
    samples = {
        "an e-mail address": "write to someone@example.org today",
        "a web address": "see https://example.org/page",
        "a telephone number": "call +49 30 1234567",
        "a street address": "at 12 Example Street",
    }
    assert sorted(samples) == sorted(pattern["name"] for pattern in REAL["patterns"])
    for pattern in REAL["patterns"]:
        assert re.search(pattern["regex"], samples[pattern["name"]]), pattern["name"]


@pytest.mark.parametrize("scope", SCOPES)
def test_dpr11_no_real_company_name_in_generated_data(scope):
    text = dplib.all_text(scope)
    found = [name for name in REAL["company_names"] if re.search(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", text, re.IGNORECASE)]
    assert not found, found


def test_dpr11_sector_codes_have_no_licensed_form(denylist):
    """Stand-in codes have 2, 4 or 6 digits. No code has the 8 or 10 digits of a licensed scheme."""
    digits = [pattern for pattern in denylist["code_patterns"] if "digit code" in pattern["name"]]
    assert len(digits) == 2
    rows = dplib.rows("global", "reference.sector_classification", "sector_nodes")
    assert sorted({len(row["code"]) for row in rows}) == [2, 4, 6]
    for scope in SCOPES:
        text = dplib.all_text(scope)
        for pattern in digits:
            assert not re.search(pattern["regex"], text), pattern["name"]
    for structure in denylist["forbidden_structures"]:
        levels = {row["hierarchy_level"] for row in rows}
        top = [row for row in rows if row["hierarchy_level"] == 1]
        assert (len(levels), len(top)) != (structure["levels"], structure["top_level_count"])
    assert all(row["name"].startswith("Stand-in ") for row in rows)


def test_dpr11_stand_in_lists_say_that_they_are_stand_ins():
    for ident, name in (
        ("reference.risk_factors", "risk_factors"),
        ("alternative.macro_linkages", "indicators"),
        ("reference.funds", "regulations"),
        ("reference.funds", "benchmarks"),
        ("reference.security_master", "venues"),
    ):
        for row in dplib.rows("global", ident, name):
            assert row["name"].startswith("Stand-in "), f"{ident}/{name}: {row['name']}"


def test_dpr11_public_identifiers_are_plainly_invented():
    """ISIN and LEI are public ISO identifiers. Ours start with letters no country and no issuing unit has."""
    prefixes = REAL["identifier_prefixes"]
    instruments = dplib.rows("global", "reference.security_master", "instruments")
    issuers = dplib.rows("global", "reference.issuers", "issuers")
    isins = [row["isin"] for row in instruments]
    leis = [row["lei"] for row in issuers]
    assert all(re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", isin) and isin.startswith(prefixes["isin"]) for isin in isins)
    assert all(re.fullmatch(r"[A-Z0-9]{18}[0-9]{2}", lei) and lei.startswith(prefixes["lei"]) for lei in leis)
    assert len(set(isins)) == len(isins) == 90, "one identifier names one instrument"
    assert len(set(leis)) == len(leis) == 60


def test_dpr11_venue_codes_are_not_registered_market_codes():
    venues = dplib.rows("global", "reference.security_master", "venues")
    codes = [row["venue_id"][4:] for row in venues]
    assert len(codes) == 4 and all(re.fullmatch(r"XST[A-Z]", code) for code in codes)
    assert not set(codes) & set(REAL["registered_venue_codes"])
    assert WORLD["anchors"]["venue"]["id"][4:] in codes
    for row in venues:
        assert row["mic"] in (None, row["venue_id"][4:])


def test_dpr11_names_of_people_and_clients_are_the_planted_ones_or_made_up():
    """Clients and contacts: only the planted names. Officers: made-up names, each used once."""
    for cell in CELLS:
        clients = {row["name"] for row in dplib.rows(cell, "internal.clients", "clients")[:2]}
        contacts = {row["name"] for row in dplib.rows(cell, "internal.clients", "contacts")}
        assert clients == {mandate["client"]["name"] for mandate in WORLD["mandates"][cell]}
        assert contacts == {mandate["contact"]["name"] for mandate in WORLD["mandates"][cell]}
    persons = [row["name"] for row in dplib.rows("global", "reference.officers", "persons")]
    assert len(set(persons)) == len(persons) == 60
    assert all(re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+", name) for name in persons), persons
    issuers = [row["name"] for row in dplib.rows("global", "reference.issuers", "issuers")]
    assert len(set(issuers)) == len(issuers) == 60
    first_words = [name.split()[0] for name in issuers]
    assert len(set(first_words)) == len(first_words), "two issuers share their coined first word"


def test_dpr11_generated_names_are_built_from_the_syllable_tables():
    """Every issuer and person the contract does not name has a name built from made-up syllables.

    The list of real company names (real_patterns.yaml) is short and cannot
    show that no real name is used. This check closes the other side: a name
    typed in by hand, real or not, fits no table and fails here. A built name
    that happens to exist somewhere is still possible.*
    """
    package = dplib.seedlib()
    world = package.world
    planted_issuers = {issuer: item["name"] for issuer, item in WORLD["anchors"]["issuers"].items()}
    words = {start + end for start in world._NAME_STARTS for end in world._NAME_ENDS} - set(world._NAMES_NOT_USED)
    business = {word for words_of_sector in world._BUSINESS.values() for word in words_of_sector}
    legal_forms = {legal_form for _, _, legal_form in world._COUNTRIES}
    built = 0
    for row in dplib.rows("global", "reference.issuers", "issuers"):
        if row["issuer_id"] in planted_issuers:
            assert row["name"] == planted_issuers[row["issuer_id"]]
            continue
        parts = row["name"].split(" ")
        assert len(parts) == 3, row["name"]
        assert parts[0] in words and parts[1] in business and parts[2] in legal_forms, row["name"]
        built += 1
    assert built == 60 - len(planted_issuers)

    officers = dplib.generator_module("reference.officers")
    planted_people = {item["person"]: item["name"] for people in WORLD["anchors"]["officers_of"].values() for item in people}
    family_names = {start + end for start in officers._FAMILY_STARTS for end in officers._FAMILY_ENDS}
    built = 0
    for row in dplib.rows("global", "reference.officers", "persons"):
        if row["person_id"] in planted_people:
            assert row["name"] == planted_people[row["person_id"]]
            continue
        first, family = row["name"].split(" ")
        assert first in officers._FIRST_NAMES and family in family_names, row["name"]
        built += 1
    assert built == 60 - len(planted_people)
    # No table holds a word of the list of real company names.
    table_words = words | business | family_names | set(officers._FIRST_NAMES)
    assert not {name.lower() for name in REAL["company_names"]} & {word.lower() for word in table_words}


def test_dpr11_every_text_is_plain_ascii():
    """Not asked by the contract; it keeps the demo free of look-alike characters."""
    for scope in SCOPES:
        for ident, name, column, value in texts(scope):
            assert value.isascii() and value == value.strip(), f"{ident}/{name}/{column}: {value!r}"


# --- DPR-18 ----------------------------------------------------------------------------------------


def test_dpr18_identifiers_of_the_security_master_are_dated():
    """The half of DPR-18 that exists: each identifier sits on a dated row of its instrument or issuer."""
    for ident, name, column in (
        ("reference.security_master", "instruments", "isin"),
        ("reference.issuers", "issuers", "lei"),
        ("reference.security_master", "venues", "mic"),
    ):
        time = dplib.products()[ident]["mapping"]["objects"][name]["time"]
        assert time["valid_from"] and time["known_at"]
        assert dplib.column(ident, name, column)["required"] is False
        for row in dplib.rows("global", ident, name):
            assert row[time["valid_from"]] and row[time["known_at"]]


@pytest.mark.skip(reason=NO_CROSSWALK)
def test_dpr18_an_identifier_is_reused_by_another_instrument_at_a_later_date():
    """DPR-18, second half: at least one identifier is reused by a different instrument later."""
