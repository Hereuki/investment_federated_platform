"""Data products: the generated data is plainly invented.

Test cases DPR-11 and DPR-18 of docs/test-plans/data-products.md, and the
free-text rule of "What it must refuse". No licence for a commercial taxonomy
is held and no real issuer, person or client may appear. The lists of what to
look for are kept in this folder: denylist.yaml (licensed schemes) and
fixtures/data-products/real_patterns.yaml.
"""

import re

import pytest

import dplib
import semlib
from dplib import CELLS, FIXTURES, SCOPES

semlib.require_folder("data-products")

WORLD = dplib.world()
REAL = semlib.load_yaml(FIXTURES / "real_patterns.yaml")

PRODUCTS = dplib.products()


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


def test_dpr11_sector_codes_have_the_form_of_the_stand_in_scheme(denylist):
    """A letter, then a digit, then a small letter: A, A1, A1a. No code is made of digits, as licensed schemes are."""
    scheme = WORLD["sector_scheme"]
    digits = [pattern for pattern in denylist["code_patterns"] if "digit code" in pattern["name"]]
    assert len(digits) == 2
    rows = dplib.rows("global", "reference.sector_classification", "sector_nodes")
    per_level = {}
    for row in rows:
        assert re.fullmatch(scheme["code_pattern"], row["code"]), row["code"]
        assert semlib.refused_code("sector-standin", row["code"], denylist) == [], row["code"]
        assert len(row["code"]) == row["hierarchy_level"], "one more character per level"
        assert row["name"].endswith(" " + row["code"]), "the code of a node is the key in its label"
        per_level[row["hierarchy_level"]] = per_level.get(row["hierarchy_level"], 0) + 1
    assert per_level == scheme["nodes_per_level"]
    names = {row["code"]: row["name"] for row in rows}
    assert {code: names[code] for code in scheme["examples"]} == scheme["examples"]
    for name in ("sector_hierarchy", "issuer_sectors"):
        for row in dplib.rows("global", "reference.sector_classification", name):
            for column in ("sector_id", "parent_sector_id"):
                if column in row:
                    assert re.fullmatch(WORLD["id_patterns"]["SectorNode"], row[column]), row[column]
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
        ("internal.engagements", "esg_topics"),
    ):
        for scope in dplib.scopes_of(ident):
            for row in dplib.rows(scope, ident, name):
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


# --- A generated text names only what its row is linked to ---------------------------------------------


def unlinked_names(lines, issuers: dict, instruments: dict) -> list[tuple]:
    """Texts that name an issuer or an instrument their row has no link to.

    `lines` yields (product, object, line number, row); `issuers` maps an
    issuer id to its name; `instruments` maps an instrument id to (name,
    issuer id). A text names an issuer when it holds the issuer's full name or
    the coined first word of that name as a whole word. That is allowed when
    the row is that issuer or has its id in a column, or when the text is the
    name of an instrument of that issuer and the row is, or points at, that
    instrument. Returns (product, object, line, column, issuer).
    """
    words = {issuer: re.compile(rf"(?<![A-Za-z0-9]){re.escape(name.split()[0])}(?![A-Za-z0-9])") for issuer, name in issuers.items()}
    found = []
    for ident, name, number, row in lines:
        ids = {value for value in row.values() if isinstance(value, str)}
        for column, value in row.items():
            if not isinstance(value, str) or value in issuers or value in instruments:
                continue
            for issuer, word in words.items():
                if not word.search(value):
                    continue
                linked = issuer in ids or any(
                    instrument in ids and owner == issuer and label in value
                    for instrument, (label, owner) in instruments.items()
                )
                if not linked:
                    found.append((ident, name, number, column, issuer))
    return found


def names_of_the_world():
    issuers = {row["issuer_id"]: row["name"] for row in dplib.rows("global", "reference.issuers", "issuers")}
    instruments = {
        row["instrument_id"]: (row["name"], row["issuer_id"])
        for row in dplib.rows("global", "reference.security_master", "instruments")
    }
    return issuers, instruments


@pytest.mark.parametrize("scope", SCOPES)
def test_a_generated_text_names_an_issuer_only_in_a_row_linked_to_it(scope):
    """docs/contracts/demo-world.md, 7.7: a name, headline, summary, objective or restriction text.

    Every text column of every landing line is read, the planted bad rows too.
    """
    issuers, instruments = names_of_the_world()
    assert unlinked_names(dplib.all_rows(scope), issuers, instruments) == []


def test_the_search_for_unlinked_names_finds_planted_ones():
    """The search is not empty: a summary or a headline that names another issuer is found."""
    issuers, instruments = names_of_the_world()
    row = dict(dplib.rows("eu", "internal.engagements", "engagements")[1])
    assert row["issuer_id"] != "ISS-GL-0042" and "Halcyon" not in row["summary"]
    assert unlinked_names([("internal.engagements", "engagements", 2, row)], issuers, instruments) == []
    for text, issuer in (
        ("Dialogue with Halcyon Robotics AG on water use.", "ISS-GL-0042"),
        ("Asked how the Halcyon case affects suppliers.", "ISS-GL-0042"),
        ("Compared with Northwind Energy SE ordinary shares.", "ISS-GL-0001"),
    ):
        bad = {**row, "summary": text}
        assert unlinked_names([("internal.engagements", "engagements", 2, bad)], issuers, instruments) == [
            ("internal.engagements", "engagements", 2, "summary", issuer)
        ]
    # A holding of an instrument may carry that instrument's name, and no other.
    holding = dict(dplib.rows("eu", "internal.holdings", "holdings")[0])
    assert holding["instrument_id"] == "INS-GL-0001"
    named = {**holding, "note": "Northwind Energy SE ordinary shares"}
    assert unlinked_names([("internal.holdings", "holdings", 1, named)], issuers, instruments) == []
    other = {**holding, "note": "Halcyon Robotics AG ordinary shares"}
    assert unlinked_names([("internal.holdings", "holdings", 1, other)], issuers, instruments) == [
        ("internal.holdings", "holdings", 1, "note", "ISS-GL-0042")
    ]


# --- DPR-18 ----------------------------------------------------------------------------------------


def test_dpr18_every_instrument_and_issuer_has_one_platform_id():
    """INS-GL-<nnnn> and ISS-GL-<nnnn>: one row, one id, used once."""
    for ident, name, column, cls in (
        ("reference.security_master", "instruments", "instrument_id", "Instrument"),
        ("reference.issuers", "issuers", "issuer_id", "Issuer"),
    ):
        rows = dplib.rows("global", ident, name)
        ids = [row[column] for row in rows]
        assert len(set(ids)) == len(ids), f"{ident}: an id is used twice"
        assert all(re.fullmatch(WORLD["id_patterns"][cls], value) for value in ids)
        assert dplib.primary_key(ident, name) == [column]
        entity = PRODUCTS[ident]["mapping"]["objects"][name]["entities"][0]
        assert (entity["class"], entity["id"]) == (f"ifp:{cls}", "{" + column + "}"), "the platform id is the entity id"


def test_dpr18_the_invented_isin_and_lei_are_properties_each_used_once():
    """The public identifiers are values of the entity, not its key; each value names one entity."""
    for ident, name, column, prop in (
        ("reference.security_master", "instruments", "isin", "isin"),
        ("reference.issuers", "issuers", "lei", "lei"),
    ):
        item = PRODUCTS[ident]["mapping"]["objects"][name]
        assert item["entities"][0]["properties"][prop] == column
        assert column not in dplib.primary_key(ident, name)
        assert dplib.column(ident, name, column)["required"] is False
        for end in [relation[side] for relation in item["relations"] for side in ("from", "to")] + [item["entities"][0]]:
            assert column not in dplib.placeholders(end["id"]), "no id is built from the public identifier"
        values = [row[column] for row in dplib.rows("global", ident, name)]
        assert all(values) and len(set(values)) == len(values), f"{column}: a value is missing or used twice"
        time = item["time"]
        for row in dplib.rows("global", ident, name):
            assert row[time["valid_from"]] and row[time["known_at"]], "the identifier sits on a dated row"


def test_dpr18_every_reference_between_products_uses_the_platform_id():
    """Every link to an instrument or an issuer, and every series subject, names it by its platform id.

    No landing line outside the two reference products holds an ISIN or an LEI.
    """
    form = {"ifp:Instrument": WORLD["id_patterns"]["Instrument"], "ifp:Issuer": WORLD["id_patterns"]["Issuer"]}
    checked = 0
    for scope in SCOPES:
        for ident, name, number, row in dplib.all_rows(scope):
            item = PRODUCTS[ident]["mapping"]["objects"][name]
            ends = [relation[side] for relation in item["relations"] for side in ("from", "to")]
            ends += [series["subject"] for series in item["series"]]
            for end in ends:
                if end["class"] in form:
                    # The planted row with the unknown instrument has the form too: INS-GL-9999.
                    assert re.fullmatch(form[end["class"]], dplib.fill(end["id"], row)), f"{ident}/{name}, line {number}"
                    checked += 1
    assert checked > 3000
    isins = {row["isin"] for row in dplib.rows("global", "reference.security_master", "instruments")}
    leis = {row["lei"] for row in dplib.rows("global", "reference.issuers", "issuers")}
    homes = {"isin": ("reference.security_master", "instruments"), "lei": ("reference.issuers", "issuers")}
    for scope in SCOPES:
        for ident, name, number, row in dplib.all_rows(scope):
            for column, value in row.items():
                if isinstance(value, str) and (value in isins or value in leis):
                    kind = "isin" if value in isins else "lei"
                    assert (ident, name, column) == (*homes[kind], kind), f"{ident}/{name}, line {number}: {column}"
    text = "".join(dplib.all_text(scope) for scope in SCOPES)
    assert text.count(REAL["identifier_prefixes"]["lei"]) == len(leis), "an LEI stands in one place only"


def test_dpr18_this_build_has_no_dated_crosswalk_and_no_reused_identifier():
    """No schema object maps an identifier to an entity over time, and no identifier names two entities."""
    names = [name for ident in PRODUCTS for name in dplib.objects(ident)]
    assert not [name for name in names if "crosswalk" in name or "identifier" in name]
    for ident, name, column in (
        ("reference.security_master", "instruments", "isin"),
        ("reference.issuers", "issuers", "lei"),
    ):
        rows = dplib.rows("global", ident, name)
        key = dplib.primary_key(ident, name)[0]
        owners = {}
        for row in rows:
            owners.setdefault(row[column], set()).add(row[key])
        assert all(len(entities) == 1 for entities in owners.values()), f"{column}: an identifier is reused"
        assert len(rows) == len({row[key] for row in rows}), "one row per entity: no later version re-assigns an identifier"
