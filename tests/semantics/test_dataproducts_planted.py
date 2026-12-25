"""Data products: every planted case is in the generated files, at its exact id and value.

docs/contracts/demo-world.md, sections 7 and 8, and test cases DPR-08,
DPR-09, DPR-10 and DPR-12 of docs/test-plans/data-products.md. The expected
values come from fixtures/data-products/demo_world.yaml, which is typed from
the contract and not from the generators.
"""

import decimal
import fractions
import itertools
import re

import pytest

import dplib
import semlib
from dplib import CELLS, SCOPES, SEED

semlib.require_folder("data-products")

WORLD = dplib.world()
ANCHORS = WORLD["anchors"]
DEMO_DATE = WORLD["demo_date"]
LAST_KNOWN_AT = WORLD["last_known_at"]
D = decimal.Decimal
F = fractions.Fraction


def some(scope, ident, name, **match):
    return [row for row in dplib.rows(scope, ident, name) if all(row[key] == value for key, value in match.items())]


def one(scope, ident, name, **match):
    found = some(scope, ident, name, **match)
    assert len(found) == 1, f"{scope}:{ident}/{name} {match}: {len(found)} rows"
    return found[0]


def lines_with(text: str):
    """Every landing line of every pack that holds a text: (scope, product, file, line)."""
    found = []
    for scope in SCOPES:
        for ident in dplib.batch_ids():
            if scope in dplib.scopes_of(ident):
                for name in dplib.objects(ident):
                    for line in dplib.raw_lines(scope, ident, dplib.file_name(ident, name)):
                        if text in line:
                            found.append((scope, ident, name, line))
    return found


def current_sector(issuer: str) -> str:
    rows = [row for row in some("global", "reference.sector_classification", "issuer_sectors", issuer_id=issuer) if row["valid_to"] is None]
    assert len(rows) == 1, f"{issuer} has {len(rows)} open sector rows"
    return rows[0]["sector_id"]


# --- 7.1 Anchor entities -------------------------------------------------------------------


@pytest.mark.parametrize("issuer", sorted(ANCHORS["issuers"]))
def test_anchor_issuer(issuer):
    expected = ANCHORS["issuers"][issuer]
    assert one("global", "reference.issuers", "issuers", issuer_id=issuer)["name"] == expected["name"]
    assert current_sector(issuer) == expected["sector"]
    assert len(some("global", "reference.sector_classification", "issuer_sectors", issuer_id=issuer)) == 1, (
        "an anchor issuer never changed sector"
    )


def test_anchor_peers_are_exactly_the_planted_ones():
    """research-q1: Northwind Energy SE has exactly two peers; each of the two has one link back and no other peer."""
    assert sorted(ANCHORS["peers_of"]) == ["ISS-GL-0001", "ISS-GL-0002", "ISS-GL-0005"]
    for issuer, peers in ANCHORS["peers_of"].items():
        rows = some("global", "alternative.supply_chain", "peer_links", issuer_id=issuer)
        assert sorted(row["peer_id"] for row in rows) == sorted(peers), f"the links that start at {issuer}"
        back = some("global", "alternative.supply_chain", "peer_links", peer_id=issuer)
        assert sorted(row["issuer_id"] for row in back) == sorted(peers), f"the links that end at {issuer}"


def test_a_peer_pair_is_written_as_two_links():
    """50 pairs, 100 rows: one link in each direction, so that peerOf can be read from its subject."""
    rows = dplib.rows("global", "alternative.supply_chain", "peer_links")
    links = {(row["issuer_id"], row["peer_id"]) for row in rows}
    assert len(links) == len(rows) == WORLD["products"]["alternative.supply_chain"]["links"]["peerOf"] == 100
    assert all((peer, issuer) in links for issuer, peer in links), "a link has no link back"
    assert len({frozenset(link) for link in links}) == 50


def test_anchor_suppliers_are_exactly_the_planted_ones():
    """research-q2: Halcyon Robotics AG has exactly two suppliers, with these revenue shares;
    research-q11 (branch 39): Cobalt Semiconductors Inc has exactly one, Meridian Power SA, and
    Tessel Precision KK none. Every supplier link of these issuers is one of the planted ones."""
    planted_links = sorted((item["supplier"], customer, item["revenue_share_pct"])
                           for customer, suppliers in ANCHORS["suppliers_of"].items() for item in suppliers)
    for customer, suppliers in ANCHORS["suppliers_of"].items():
        rows = some("global", "alternative.supply_chain", "supplier_links", customer_id=customer)
        found = sorted((row["supplier_id"], row["revenue_share_pct"]) for row in rows)
        assert found == sorted((item["supplier"], item["revenue_share_pct"]) for item in suppliers)
    touching = sorted((row["supplier_id"], row["customer_id"], row["revenue_share_pct"])
                      for row in dplib.rows("global", "alternative.supply_chain", "supplier_links")
                      if row["supplier_id"] in ANCHORS["suppliers_of"] or row["customer_id"] in ANCHORS["suppliers_of"])
    assert touching == planted_links
    planted = set(ANCHORS["issuers"])
    for name, ends in (("supplier_links", ("supplier_id", "customer_id")), ("peer_links", ("issuer_id", "peer_id"))):
        for row in dplib.rows("global", "alternative.supply_chain", name):
            if row[ends[0]] in planted or row[ends[1]] in planted:
                assert row[ends[0]] in planted and row[ends[1]] in planted, f"{name}: {row}"


@pytest.mark.parametrize("instrument", sorted(ANCHORS["instruments"]))
def test_anchor_instrument(instrument):
    expected = ANCHORS["instruments"][instrument]
    row = one("global", "reference.security_master", "instruments", instrument_id=instrument)
    assert row["name"] == expected["name"]
    assert row["issuer_id"] == expected["issuer"]
    assert row["currency"] == expected["currency"]
    assert row["instrument_type"] == "equity"
    if "venue" in expected:
        assert row["venue_id"] == expected["venue"]
    price = one("global", "market.eod_prices", "prices", instrument_id=instrument, price_date=DEMO_DATE)
    assert price["close"] == expected["close"]
    assert price["currency"] == expected["currency"]
    later = [row for row in some("global", "market.eod_prices", "prices", instrument_id=instrument) if row["price_date"] > DEMO_DATE]
    assert later == [], "the close of the demo date is the last close"


def test_anchor_venue():
    venue = one("global", "reference.security_master", "venues", venue_id=ANCHORS["venue"]["id"])
    assert venue["name"] == ANCHORS["venue"]["name"]


def test_anchor_officers_are_exactly_the_planted_ones():
    """research-q3: the two officers of Northwind Energy SE, and nobody else. One of them also leads ISS-GL-0060."""
    planted_roles = {}
    for issuer, officers in ANCHORS["officers_of"].items():
        rows = some("global", "reference.officers", "roles", issuer_id=issuer)
        assert sorted((row["person_id"], row["role_title"]) for row in rows) == sorted(
            (item["person"], item["role"]) for item in officers
        ), f"the officers of {issuer}"
        for item in officers:
            assert one("global", "reference.officers", "persons", person_id=item["person"])["name"] == item["name"]
            planted_roles.setdefault(item["person"], []).append((issuer, item["role"]))
    assert sorted(planted_roles) == ["PER-GL-0001", "PER-GL-0002"]
    for person, roles in planted_roles.items():
        held = some("global", "reference.officers", "roles", person_id=person)
        assert sorted((row["issuer_id"], row["role_title"]) for row in held) == sorted(roles), (
            f"{person} holds the planted roles and no other"
        )


def test_officers_every_issuer_has_exactly_one_chief_executive():
    """demo-world.md, 7.1, "Officers": 60 chief executives, 30 board seats, 90 roles."""
    expected = WORLD["officers"]
    persons = [row["person_id"] for row in dplib.rows("global", "reference.officers", "persons")]
    roles = dplib.rows("global", "reference.officers", "roles")
    issuers = [row["issuer_id"] for row in dplib.rows("global", "reference.issuers", "issuers")]
    assert len(persons) == len(set(persons)) == expected["persons"]
    assert len(roles) == expected["roles"]
    assert {row["person_id"] for row in roles} == set(persons), "every person has a role"
    assert {(row["role_title"], row["governance_body"]) for row in roles} == {
        ("Chief Executive Officer", "executive"),
        ("Chair of the Board", "board"),
        ("Non-Executive Director", "board"),
    }
    chiefs = {}
    for row in roles:
        if row["role_title"] == "Chief Executive Officer":
            chiefs.setdefault(row["issuer_id"], []).append(row["person_id"])
    assert sorted(chiefs) == sorted(issuers), "every issuer has a chief executive"
    assert all(len(people) == 1 for people in chiefs.values()), "no issuer has two chief executives"
    assert len(chiefs) == expected["chief_executives"]
    seats = [row for row in roles if row["governance_body"] == "board"]
    assert len(seats) == expected["board_seats"]

    # Which person leads which issuer is generated; that each one of the range leads one issuer of the range is not.
    first_person, last_person = expected["generated_persons"]
    first_issuer, last_issuer = expected["generated_issuers"]
    generated = [person for person in persons if first_person <= person <= last_person]
    assert len(generated) == expected["persons"] - 2
    led = {chiefs[issuer][0]: issuer for issuer in issuers if first_issuer <= issuer <= last_issuer}
    assert sorted(led) == generated, "each generated person leads exactly one issuer, from ISS-GL-0002 to ISS-GL-0059"
    with_seat = [person for person in generated if [row for row in seats if row["person_id"] == person]]
    assert len(with_seat) == expected["second_roles"], "29 of the generated persons also hold one board seat"
    for person in persons:
        held = [row for row in roles if row["person_id"] == person]
        assert 1 <= len(held) <= 2, person
        assert len({row["issuer_id"] for row in held}) == len(held), f"{person} has two roles at one issuer"
        assert len([row for row in held if row["governance_body"] == "executive"]) <= 1, "one executive post at most"
    for person in with_seat:
        seat = [row for row in seats if row["person_id"] == person]
        assert len(seat) == 1 and seat[0]["issuer_id"] != led[person], "the board seat is at a second issuer"
        assert seat[0]["issuer_id"] not in ANCHORS["officers_of"], "a planted issuer gets no generated officer"


def test_anchor_macro_sensitivity_is_exactly_the_planted_one():
    """Northwind Energy SE has exactly one macro sensitivity: MAC-0005, 0.75."""
    expected = ANCHORS["macro_sensitivity"]
    rows = some("global", "alternative.macro_linkages", "sensitivities", issuer_id=expected["issuer"])
    assert [(row["indicator_id"], row["sensitivity_beta"]) for row in rows] == [
        (expected["indicator"], expected["sensitivity_beta"])
    ]
    indicator = one("global", "alternative.macro_linkages", "indicators", indicator_id=expected["indicator"])
    assert indicator["name"] == expected["indicator_name"]
    everything = dplib.rows("global", "alternative.macro_linkages", "sensitivities")
    assert len(everything) == WORLD["products"]["alternative.macro_linkages"]["links"]["sensitiveTo"] == 60
    assert len({row["issuer_id"] for row in everything}) == 60, "one sensitivity per issuer"


def test_anchor_esg_assessment():
    expected = ANCHORS["esg"]
    row = one("global", "alternative.esg_scores", "assessments", assessment_id=expected["assessment"])
    assert row["issuer_id"] == expected["issuer"]
    assert row["total_score"] == expected["total_score"]
    assert row["valid_from"] == expected["valid_from"]
    assert len(some("global", "alternative.esg_scores", "assessments", issuer_id=expected["issuer"])) == 1


def test_anchor_fund_and_reference_lists():
    fund = ANCHORS["fund"]
    row = one("global", "reference.funds", "funds", fund_id=fund["id"])
    assert (row["name"], row["portfolio_id"], row["domicile_id"], row["regulation_id"], row["benchmark_id"]) == (
        fund["name"],
        fund["portfolio"],
        fund["domicile"],
        fund["regulation"],
        fund["benchmark"],
    )
    names = {row["benchmark_id"]: row["name"] for row in dplib.rows("global", "reference.funds", "benchmarks")}
    assert names == ANCHORS["benchmarks"]
    names = {row["jurisdiction_id"]: row["name"] for row in dplib.rows("global", "reference.funds", "jurisdictions")}
    assert names == ANCHORS["jurisdictions"]
    names = {row["regulation_id"]: row["name"] for row in dplib.rows("global", "reference.funds", "regulations")}
    assert names == ANCHORS["regulations"]
    factors = [row["factor_id"] for row in dplib.rows("global", "reference.risk_factors", "risk_factors")]
    assert factors == ANCHORS["risk_factors"], "the eight factors, in the order of the contract"
    returns = {row["factor_id"] for row in dplib.rows("global", "market.factor_returns", "returns")}
    assert returns == set(ANCHORS["risk_factors"]), "the return series follow the factors"


# --- 7.2 P1: the restatement (DPR-09) ---------------------------------------------------------


def restatement_rows():
    case = WORLD["restatement"]
    return some("global", case["product"], "holdings", holding_id=case["holding"])


def test_dpr09_p1_the_three_restatement_rows_are_planted():
    case = WORLD["restatement"]
    rows = restatement_rows()
    found = [(row["valid_from"], row["reported_at"], row["weight_pct"], row["quantity"]) for row in rows]
    assert found == [(item["valid_from"], item["known_at"], item["weight_pct"], item["quantity"]) for item in case["rows"]]
    assert {row["portfolio_id"] for row in rows} == {case["portfolio"]}
    assert {row["instrument_id"] for row in rows} == {case["instrument"]}
    time = dplib.products()[case["product"]]["mapping"]["objects"]["holdings"]["time"]
    assert time == {"valid_from": "valid_from", "valid_to": None, "known_at": "reported_at"}, "valid_to is open on all three"


def test_dpr09_the_restated_figure_is_two_rows_for_one_fact():
    """4.0 percent with the earlier known-at, 4.2 percent with the later, for the same day."""
    first, second = restatement_rows()[:2]
    assert first["valid_from"] == second["valid_from"] == "2026-06-30"
    assert (first["weight_pct"], second["weight_pct"]) == ("4.0", "4.2")
    assert first["reported_at"] < second["reported_at"]
    assert dplib.primary_key("reference.fund_holdings", "holdings") == ["holding_id", "valid_from", "reported_at"]


@pytest.mark.parametrize(
    "pair", WORLD["restatement"]["expected"], ids=lambda pair: f"as-of {pair['as_of']} known-at {pair['known_at']}"
)
def test_dpr09_p1_the_selection_rule_gives_the_expected_weight(pair):
    """The rule of docs/contracts/data-model.md, 2.8, on the planted rows. It needs no build."""
    versions = [
        {"valid_from": row["valid_from"], "valid_to": None, "known_at": row["reported_at"], "weight_pct": row["weight_pct"]}
        for row in restatement_rows()
    ]
    chosen = dplib.select(versions, pair["as_of"], pair["known_at"])
    assert (chosen["weight_pct"] if chosen else None) == pair["weight_pct"]


def test_p1_no_other_fund_holding_is_restated():
    case = WORLD["restatement"]
    rows = dplib.rows("global", case["product"], "holdings")
    by_holding = {}
    for row in rows:
        by_holding.setdefault(row["holding_id"], []).append(row)
    assert len(by_holding) == WORLD["products"][case["product"]]["feeds"]["Holding"]
    assert sorted(ident for ident, versions in by_holding.items() if len(versions) > 1) == [case["holding"]]
    for ident, versions in by_holding.items():
        row = versions[0]
        assert ident == f"HLD-{row['portfolio_id']}-{row['instrument_id']}"


FUND_PORTFOLIOS = sorted(row["portfolio_id"] for row in dplib.rows("global", "reference.funds", "funds"))
# The demo date, and the three time pairs of case P1 that pick another planted figure.
WEIGHT_PAIRS = [
    (DEMO_DATE, LAST_KNOWN_AT),
    ("2026-06-30", "2026-06-30T23:59:59Z"),
    ("2026-06-30", "2026-07-15T23:59:59Z"),
    ("2026-09-30", "2026-09-30T23:59:59Z"),
]


def fund_weights(portfolio, as_of, known_at):
    """The weights of one fund portfolio for a time pair, by the selection rule: holding -> weight."""
    versions = {}
    for row in some("global", "reference.fund_holdings", "holdings", portfolio_id=portfolio):
        versions.setdefault(row["holding_id"], []).append(
            {"valid_from": row["valid_from"], "valid_to": None, "known_at": row["reported_at"], "weight_pct": row["weight_pct"]}
        )
    chosen = {holding: dplib.select(rows, as_of, known_at) for holding, rows in versions.items()}
    return {holding: D(row["weight_pct"]) for holding, row in chosen.items() if row}


@pytest.mark.parametrize("portfolio", FUND_PORTFOLIOS)
@pytest.mark.parametrize(("as_of", "known_at"), WEIGHT_PAIRS, ids=[f"as-of {pair[0]} known-at {pair[1]}" for pair in WEIGHT_PAIRS])
def test_the_weights_of_a_fund_add_up_to_100_percent(portfolio, as_of, known_at):
    """Not asked by the contract in so many words: a fund reports all it holds, so its weights are the whole.

    On the demo date the sum is exactly 100.0. With an earlier planted figure
    of case P1 (4.0 or 4.2 in place of 4.5) the first fund is 0.5 or 0.3 short.
    """
    assert len(FUND_PORTFOLIOS) == WORLD["products"]["reference.funds"]["feeds"]["Portfolio"]
    weights = fund_weights(portfolio, as_of, known_at)
    assert len(weights) >= 10
    assert all(D("0") < weight <= D("25") for weight in weights.values()), "no empty and no overweight position"
    assert D("99.5") <= sum(weights.values()) <= D("100.5"), f"{portfolio}: {sum(weights.values())}"
    if (as_of, known_at) == WEIGHT_PAIRS[0]:
        assert sum(weights.values()) == D("100.0")


def test_a_bond_fund_holds_bonds_in_its_own_currency():
    """Not asked by the contract: the fund that tracks the euro bond index holds no share and no other currency."""
    instruments = {row["instrument_id"]: row for row in dplib.rows("global", "reference.security_master", "instruments")}
    benchmarks = {row["benchmark_id"]: row for row in dplib.rows("global", "reference.funds", "benchmarks")}
    bond_funds = [
        row for row in dplib.rows("global", "reference.funds", "funds") if "Bond" in benchmarks[row["benchmark_id"]]["name"]
    ]
    assert len(bond_funds) == 1
    for fund in bond_funds:
        assert fund["currency"] == benchmarks[fund["benchmark_id"]]["currency"]
        held = some("global", "reference.fund_holdings", "holdings", portfolio_id=fund["portfolio_id"])
        assert len(held) >= 10
        for row in held:
            instrument = instruments[row["instrument_id"]]
            assert (instrument["instrument_type"], instrument["currency"]) == ("bond", fund["currency"]), row["holding_id"]


# --- 7.3 P2: walled facts and their markers (DPR-08) --------------------------------------------


MARKERS = [(cell, wall) for cell in sorted(CELLS) for wall in WORLD["markers"][cell]]


@pytest.mark.parametrize(("cell", "wall"), MARKERS, ids=[wall for _, wall in MARKERS])
def test_dpr08_p2_each_marker_is_in_exactly_one_row_of_its_own_wall_and_cell(cell, wall):
    """A marker occurs nowhere else: no other wall, no row behind no wall, not the other cell."""
    marker = WORLD["markers"][cell][wall]
    for kind in ("text", "number"):
        place = marker[f"{kind}_at"]
        found = lines_with(marker[kind])
        assert [(scope, ident, name) for scope, ident, name, _ in found] == [(cell, place["product"], place["object"])], (
            f"{marker[kind]} is found in {[(scope, ident, name) for scope, ident, name, _ in found]}"
        )
        row = one(cell, place["product"], place["object"], **{place["key"]: place["id"]})
        value = row[place["column"]]
        assert (marker[kind] in value) if kind == "text" else (value == marker[kind])
        rule = dplib.products()[place["product"]]["product"]["walls"]
        assert rule["kind"] == "column" and row[rule["column"]] == wall, "the row sits behind the marker's wall"


def test_dpr08_markers_are_all_different():
    values = [marker[kind] for cell in CELLS for marker in WORLD["markers"][cell].values() for kind in ("text", "number")]
    assert len(values) == len(set(values)) == 12


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_walled_mandates_clients_and_restrictions(cell):
    assert len(dplib.rows(cell, "internal.mandates", "mandates")) == len(WORLD["mandates"][cell]) == 2
    for expected in WORLD["mandates"][cell]:
        wall = expected["wall"]
        row = one(cell, "internal.mandates", "mandates", mandate_entity_id=expected["mandate"])
        assert row["mandate_id"] == wall
        assert (row["name"], row["objective"], row["portfolio_id"], row["nav_amount"], row["currency"]) == (
            expected["name"],
            expected["objective"],
            expected["portfolio"],
            expected["nav_amount"],
            expected["currency"],
        )
        assert (row["client_id"], row["benchmark_id"], row["regulation_id"]) == (
            expected["client"]["id"],
            expected["benchmark"],
            expected["regulation"],
        )
        client = one(cell, "internal.clients", "clients", client_id=expected["client"]["id"])
        assert (client["name"], client["mandate_id"], client["domicile_region"]) == (expected["client"]["name"], wall, CELLS[cell])
        contact = one(cell, "internal.clients", "contacts", contact_id=expected["contact"]["id"])
        assert (contact["name"], contact["client_id"], contact["mandate_id"]) == (
            expected["contact"]["name"],
            expected["client"]["id"],
            wall,
        )
        restrictions = some(cell, "internal.mandates", "restrictions", mandate_entity_id=expected["mandate"])
        assert sorted(row["restriction_id"] for row in restrictions) == sorted(item["id"] for item in expected["restrictions"])
        for item in expected["restrictions"]:
            row = one(cell, "internal.mandates", "restrictions", restriction_id=item["id"])
            assert row["mandate_id"] == wall
            assert row["restriction_text"] == item["text"]
            sectors = some(cell, "internal.mandates", "restriction_sectors", restriction_id=item["id"])
            if "excludes" in item:
                assert [(sector["sector_id"], sector["mandate_id"]) for sector in sectors] == [(item["excludes"], wall)]
                assert row["restriction_type"] == "sector_exclusion" and row["limit_pct"] is None
            else:
                assert sectors == []
                assert row["restriction_type"] == "issuer_limit" and row["limit_pct"] == item["limit_pct"]
                assert f"{item['limit_pct']} percent" in row["restriction_text"]
    assert len(dplib.rows(cell, "internal.clients", "contacts")) == 2
    assert len(dplib.rows(cell, "internal.mandates", "restrictions")) == 4


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_deal_events_behind_the_restricted_list(cell):
    expected = WORLD["deals"][cell]
    rows = dplib.rows(cell, "internal.deal_events", "deal_events")
    assert sorted(row["deal_id"] for row in rows) == sorted(event["id"] for event in expected["events"])
    for event in expected["events"]:
        row = one(cell, "internal.deal_events", "deal_events", deal_id=event["id"])
        assert row["restricted_list_id"] == expected["wall"]
        assert row["issuer_id"] == event["target"]
        assert row["deal_status"] == event["status"]
        if "headline" in event:
            assert row["headline"] == event["headline"]
            assert row["indicative_value"] == event["indicative_value"]
        else:
            assert row["headline"] and "WALLMARK" not in row["headline"], "a made-up headline holds no marker"


@pytest.mark.parametrize("cell", sorted(CELLS))
@pytest.mark.parametrize("portfolio", sorted(WORLD["mandate_holdings"]["portfolios"]))
def test_p2_walled_holdings_and_weight_bands(cell, portfolio):
    """The planted positions, the instruments never held, and the counts per weight band (risk-x1)."""
    rules = WORLD["mandate_holdings"]
    expected = rules["portfolios"][portfolio]
    name = dplib.region_text(portfolio, cell)
    rejected = {dplib.region_text(item["id"], cell) for item in WORLD["rejects"]}
    rows = [row for row in some(cell, "internal.holdings", "holdings", portfolio_id=name) if row["holding_id"] not in rejected]
    assert len(rows) == rules["per_portfolio"]
    wall = {row["mandate_id"] for row in rows}
    assert wall == {name.replace("PRT-", "M-").replace("-M00", "-00")}, wall
    held = {row["instrument_id"]: row for row in rows}
    assert len(held) == len(rows), "an instrument is held twice"
    for item in expected["planted"]:
        row = held[item["instrument"]]
        assert (row["quantity"], row["weight_pct"]) == (item["quantity"], item["weight_pct"])
        assert row["holding_id"] == f"HLD-{name}-{item['instrument']}"
    assert not set(expected["never"]) & set(held)
    weights = [D(row["weight_pct"]) for row in rows]
    large = [weight for weight in weights if weight >= D(rules["band_limit"])]
    assert (len(large), len(weights) - len(large)) == (expected["large"], expected["other"])
    assert all(D("0") < weight <= D(rules["max_weight"]) for weight in weights)
    # The 20 holdings are a part of the portfolio, not all of it: the rest is in assets the demo does not list.
    low, high = (D(text) for text in rules["weight_sum_range"])
    assert low <= sum(weights) <= high, sum(weights)
    assert all(isinstance(row["quantity"], int) and row["quantity"] > 0 for row in rows)
    for row in rows:
        assert row["holding_id"] == f"HLD-{name}-{row['instrument_id']}"


def unit_value(instrument: dict, close: str, portfolio_currency: str):
    """The value of one unit on the demo date, in the currency of a portfolio, as an exact fraction.

    Written from docs/contracts/demo-world.md, 7.3, and not from the
    generator: the close converted to EUR with the table, for a USD portfolio
    multiplied by 1.14. One unit is one share; for a bond it is 100 of face
    value, and the close of a bond is a percent of that, so the close is its
    value in the bond's currency.
    """
    rules = WORLD["mandate_holdings"]
    usd_per_eur = F(D(rules["usd_per_eur"]))
    if instrument["currency"] == "USD":
        in_eur = F(D(close)) / usd_per_eur
    else:
        in_eur = F(D(close)) * F(D(rules["eur_value_of_one"][instrument["currency"]]))
    return in_eur * usd_per_eur if portfolio_currency == "USD" else in_eur


def half_up(value) -> int:
    """An exact fraction above zero, rounded once to the nearest whole number; a half goes up."""
    assert value > 0
    return int((2 * value.numerator + value.denominator) // (2 * value.denominator))


def test_the_rounding_of_the_quantity_rule_is_half_up():
    assert [half_up(F(text)) for text in ("0.4", "0.5", "1.49", "1.5", "2.5", "456.64", "181.85")] == [0, 1, 1, 2, 3, 457, 182]


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_every_quantity_follows_from_weight_portfolio_value_and_price(cell):
    """quantity = weight_pct / 100 x NAV / value of one unit, half up, at least 1, for every mandate holding.

    Computed a second time here, with exact fractions of the decimal texts and
    one rounding at the end. The planted rows that ingestion must reject are
    left out: they never become holdings.
    """
    instruments = {row["instrument_id"]: row for row in dplib.rows("global", "reference.security_master", "instruments")}
    closes = {row["instrument_id"]: row["close"] for row in some("global", "market.eod_prices", "prices", price_date=DEMO_DATE)}
    rejected = {dplib.region_text(item["id"], cell) for item in WORLD["rejects"]}
    assert set(WORLD["mandate_holdings"]["eur_value_of_one"]) | {"USD"} == {row["currency"] for row in instruments.values()}
    checked = bonds = 0
    for mandate in WORLD["mandates"][cell]:
        nav = F(D(mandate["nav_amount"]))
        rows = [
            row
            for row in some(cell, "internal.holdings", "holdings", portfolio_id=mandate["portfolio"])
            if row["holding_id"] not in rejected
        ]
        assert len(rows) == WORLD["mandate_holdings"]["per_portfolio"]
        for row in rows:
            instrument = instruments[row["instrument_id"]]
            one_unit = unit_value(instrument, closes[row["instrument_id"]], mandate["currency"])
            exact = F(D(row["weight_pct"])) / 100 * nav / one_unit
            assert row["quantity"] == max(half_up(exact), 1), f"{row['holding_id']}: the rule gives {float(exact):.4f}"
            # "quantity x value of one unit differs from weight_pct / 100 x NAV by at most half the value of one unit"
            if exact >= F(1, 2):
                assert abs(row["quantity"] * one_unit - F(D(row["weight_pct"])) / 100 * nav) <= one_unit / 2
            checked += 1
            bonds += instrument["instrument_type"] == "bond"
    assert checked == 40 and bonds == 10, "the bonds of the second portfolio are checked too"


def test_p2_the_planted_quantities_are_the_arithmetic_of_the_contract():
    """457 x 48.20 EUR = 22,027.40 EUR; 182 x 88.40 CHF x 1.06 = 17,054.13 EUR; in the US cell the same two quantities."""
    assert D("457") * D("48.20") == D("22027.40")
    assert (D("182") * D("88.40") * D("1.06")).quantize(D("0.01"), rounding=decimal.ROUND_HALF_UP) == D("17054.13")
    assert (D("810001.44") / D("1.14")).quantize(D("0.01"), rounding=decimal.ROUND_HALF_UP) == D("710527.58")
    for cell in sorted(CELLS):
        mandate = WORLD["mandates"][cell][0]
        for item in WORLD["mandate_holdings"]["portfolios"]["PRT-<R>-M001"]["planted"]:
            anchor = ANCHORS["instruments"][item["instrument"]]
            one_unit = unit_value(anchor, anchor["close"], mandate["currency"])
            exact = F(D(item["weight_pct"])) / 100 * F(D(mandate["nav_amount"])) / one_unit
            assert half_up(exact) == item["quantity"], f"{cell}: {item['instrument']}"


def test_p2_the_restricted_issuer_has_exactly_one_instrument():
    """PRT-<R>-M001 holds INS-GL-0042, and exactly one instrument of the issuer ISS-GL-0042 exists (no bond)."""
    case = WORLD["restricted_later"]
    rows = some("global", "reference.security_master", "instruments", issuer_id=case["issuer"])
    assert [(row["instrument_id"], row["instrument_type"]) for row in rows] == [(case["instrument"], "equity")]


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_no_mandate_holds_what_its_own_restriction_excludes(cell):
    """Not asked by the contract in so many words; a portfolio that broke its own mandate would be a poor demo."""
    issuer_of = {row["instrument_id"]: row["issuer_id"] for row in dplib.rows("global", "reference.security_master", "instruments")}
    rejected = {dplib.region_text(item["id"], cell) for item in WORLD["rejects"]}
    for mandate in WORLD["mandates"][cell]:
        excluded = {item["excludes"] for item in mandate["restrictions"] if "excludes" in item}
        for row in some(cell, "internal.holdings", "holdings", portfolio_id=mandate["portfolio"]):
            if row["holding_id"] not in rejected:
                assert current_sector(issuer_of[row["instrument_id"]]) not in excluded, row["holding_id"]


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_factor_exposures(cell):
    """risk-q1 and the weekly change: eight exposures per mandate portfolio, each in two dated versions."""
    case = WORLD["exposures"]
    rows = dplib.rows(cell, "derived.factor_exposures", "exposures")
    earlier, later = case["versions"]
    assert len(rows) == 32
    assert [row["valid_from"] for row in rows] == [earlier["valid_from"]] * 16 + [later["valid_from"]] * 16, (
        "the 16 lines of 11 December come first, then the 16 lines of 18 December"
    )
    assert [row["exposure_id"] for row in rows[:16]] == [row["exposure_id"] for row in rows[16:]]
    assert dplib.primary_key("derived.factor_exposures", "exposures") == ["exposure_id", "valid_from"]
    for portfolio, expected in case["portfolios"].items():
        name = dplib.region_text(portfolio, cell)
        found = some(cell, "derived.factor_exposures", "exposures", portfolio_id=name)
        assert sorted({row["factor_id"] for row in found}) == sorted(f"FAC-{factor}" for factor in expected)
        assert len(found) == 16
        for factor, (before, now, change) in expected.items():
            first, second = sorted(
                (row for row in found if row["factor_id"] == f"FAC-{factor}"), key=lambda row: row["valid_from"]
            )
            for row in (first, second):
                assert row["exposure_id"] == f"FEX-{name}-FAC-{factor}"
                assert row["mandate_id"] == name.replace("PRT-", "M-").replace("-M00", "-00")
            assert (first["valid_from"], first["computed_at"]) == (earlier["valid_from"], earlier["known_at"])
            assert (first["exposure_value"], first["previous_exposure_value"], first["weekly_change"]) == (before, None, None)
            assert (second["valid_from"], second["computed_at"]) == (later["valid_from"], later["known_at"])
            assert (second["exposure_value"], second["previous_exposure_value"], second["weekly_change"]) == (
                now,
                before,
                change,
            )
    assert later["valid_from"] == DEMO_DATE and later["known_at"] <= LAST_KNOWN_AT


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_the_weekly_change_is_the_difference_of_the_two_versions(cell):
    """Every exposure of the file: change = value of the later date minus value of the earlier one, two decimals."""
    versions = {}
    for row in dplib.rows(cell, "derived.factor_exposures", "exposures"):
        versions.setdefault(row["exposure_id"], []).append(row)
    assert len(versions) == WORLD["products"]["derived.factor_exposures"]["feeds"]["FactorExposure"] == 16
    time = dplib.products()["derived.factor_exposures"]["mapping"]["objects"]["exposures"]["time"]
    for ident, found in versions.items():
        assert len(found) == 2, f"{ident} has {len(found)} versions"
        first, second = sorted(found, key=lambda row: row["valid_from"])
        assert first["previous_exposure_value"] is None and first["weekly_change"] is None
        assert second["previous_exposure_value"] == first["exposure_value"]
        change = D(second["exposure_value"]) - D(first["exposure_value"])
        assert D(second["weekly_change"]) == change, ident
        assert re.fullmatch(r"-?0\.[0-9]{2}", second["weekly_change"]) and second["weekly_change"] != "-0.00"
        chosen = dplib.select(
            [
                {"valid_from": row[time["valid_from"]], "valid_to": None, "known_at": row[time["known_at"]], "row": row}
                for row in found
            ],
            DEMO_DATE,
            LAST_KNOWN_AT,
        )
        assert chosen["row"] is second, "a standing build of the demo date holds the version of 18 December"


def test_p2_the_fixture_of_the_exposures_agrees_with_itself():
    """The three numbers of each table row fit, and so do the orders the questions expect."""
    case = WORLD["exposures"]
    for portfolio, expected in case["portfolios"].items():
        for factor, (before, now, change) in expected.items():
            assert D(now) - D(before) == D(change), f"{portfolio} {factor}"
        # "Place by size of change": largest size first; a negative change counts by its size.
        by_change = sorted(expected, key=lambda factor: abs(D(expected[factor][2])), reverse=True)
        assert by_change == case["by_size_of_change"][portfolio]
        assert len({abs(D(values[2])) for values in expected.values()}) == 8, "no two changes of one portfolio have the same size"
    largest = sorted(case["portfolios"]["PRT-<R>-M001"].items(), key=lambda item: abs(D(item[1][1])), reverse=True)[:3]
    assert [(factor, values[1]) for factor, values in largest] == [("VALUE", "0.42"), ("MOMENTUM", "-0.31"), ("SIZE", "0.18")]


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p2_four_items_are_outside_the_public_view_of_research(cell):
    """Two deal events and their two target links are the walled rows of the research classes.*

    * Which rows the research projection really holds is decided by a later
    branch (the projection spec). This check counts what this branch can see.
    """
    terms = semlib.load_yaml(semlib.FIXTURES / "ontology" / "demo_world_terms.yaml")
    research = {f"ifp:{name}" for name in terms["projections"]["research"]}
    walled_rows = 0
    for ident, name, _, row, behind, _ in dplib.simulate_ingest(cell)["accepted"]:
        if not behind:
            continue
        item = dplib.products()[ident]["mapping"]["objects"][name]
        entities = [entity for entity in item["entities"] if entity["class"] in research]
        walled_rows += len(entities)
        if entities:
            walled_rows += len([relation for relation in item["relations"] if relation["from"]["class"] in research])
    assert walled_rows == WORLD["items_outside_public_view"]


# --- 7.4 P3: region-resident rows; DPR-12 ---------------------------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p3_regional_funds(cell):
    rows = dplib.rows(cell, "reference.regional_funds", "funds")
    assert [row["fund_id"] for row in rows] == [fund["id"] for fund in WORLD["regional_funds"][cell]]
    for fund in WORLD["regional_funds"][cell]:
        row = one(cell, "reference.regional_funds", "funds", fund_id=fund["id"])
        assert (row["name"], row["registration_number"], row["domicile_id"], row["regulation_id"]) == (
            fund["name"],
            fund["marker"],
            fund["domicile"],
            fund["regulation"],
        )
        assert row["portfolio_id"] == f"PRT-{fund['id']}"
        found = lines_with(fund["marker"])
        assert [(scope, ident, name) for scope, ident, name, _ in found] == [(cell, "reference.regional_funds", "funds")]


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_p3_funds_by_domicile_finds_exactly_the_planted_funds(cell):
    """ops-q1: the global funds and the cell's funds together, by domicile."""
    expected = WORLD["funds_by_domicile"][cell]
    funds = list(dplib.rows("global", "reference.funds", "funds")) + list(dplib.rows(cell, "reference.regional_funds", "funds"))
    found = sorted(row["fund_id"] for row in funds if row["domicile_id"] == expected["jurisdiction"])
    assert found == sorted(expected["funds"])


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr08_p3_a_cell_holds_nothing_of_the_other_cell(cell):
    """No residency marker, no wall marker and no identifier of the other region."""
    region = CELLS[cell]
    other = "US" if region == "EU" else "EU"
    text = dplib.all_text(cell)
    assert f"RESMARK-{other}" not in text
    other_cell = other.lower()
    for marker in WORLD["markers"][other_cell].values():
        assert marker["text"] not in text and marker["number"] not in text
    assert not re.findall(rf"[A-Z]+-{other}-[A-Z0-9-]+", text), re.findall(rf"[A-Z]+-{other}-[A-Z0-9-]+", text)[:5]
    global_text = dplib.all_text("global")
    assert "RESMARK" not in global_text and "WALLMARK" not in global_text


def test_dpr12_the_two_regional_packs_have_the_same_shape_and_share_no_row():
    """No row is in both packs, except the rows of the stand-in ESG topics.

    The topics are a taxonomy, "the same in both cells"
    (docs/contracts/demo-world.md, 7.8): the same 12 nodes and 9 links are
    loaded in each cell and tagged with that cell's region. They name no
    client, no mandate and no fund of a region.
    """
    shared = [("internal.engagements", name) for name in WORLD["engagements"]["same_in_both_cells"]]
    for ident in dplib.batch_ids():
        if dplib.scopes_of(ident) == ("global",):
            continue
        for name in dplib.objects(ident):
            eu = dplib.raw_lines("eu", ident, dplib.file_name(ident, name))
            us = dplib.raw_lines("us", ident, dplib.file_name(ident, name))
            assert len(eu) == len(us), f"{ident}/{name}"
            if (ident, name) in shared:
                assert eu == us, f"{ident}/{name}: the topics differ between the cells"
                continue
            assert not set(eu) & set(us), f"{ident}/{name}: a row is in both regional packs"
            for eu_row, us_row in zip(dplib.rows("eu", ident, name), dplib.rows("us", ident, name)):
                assert list(eu_row) == list(us_row)
                assert [type(value) for value in eu_row.values()] == [type(value) for value in us_row.values()]


def test_dpr12_the_us_cell_mirrors_the_eu_cell_with_its_own_identifiers():
    """Mandates, walls and planted positions mirror each other; names and markers are the cell's own."""
    for eu, us in zip(WORLD["mandates"]["eu"], WORLD["mandates"]["us"]):
        assert eu["wall"].replace("EU", "US") == us["wall"]
        assert eu["mandate"].replace("EU", "US") == us["mandate"]
        assert eu["name"] != us["name"] and eu["nav_amount"] != us["nav_amount"]
    for name in ("mandates", "restrictions", "restriction_sectors"):
        eu_rows = dplib.rows("eu", "internal.mandates", name)
        us_rows = dplib.rows("us", "internal.mandates", name)
        assert [row["mandate_id"].replace("EU", "US") for row in eu_rows] == [row["mandate_id"] for row in us_rows]
    eu_bands = sorted(D(row["weight_pct"]) >= 3 for row in dplib.rows("eu", "internal.holdings", "holdings")[:40])
    us_bands = sorted(D(row["weight_pct"]) >= 3 for row in dplib.rows("us", "internal.holdings", "holdings")[:40])
    assert eu_bands == us_bands


# --- 7.5 P4: the rows ingestion must reject --------------------------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr10_p4_the_five_rows_to_reject_are_planted_exactly_once(cell):
    """Their reasons are checked in test_dataproducts_ingest.py."""
    assert len(WORLD["rejects"]) == 5
    for case in WORLD["rejects"]:
        ident = dplib.region_text(case["id"], cell)
        row = one(cell, case["product"], case["object"], **{case["key"]: ident})
        for key, value in case["values"].items():
            assert row[key] == dplib.region_text(value, cell), f"{ident}: {key}"
        assert len(lines_with(f'"{ident}"')) == 1
    assert len(dplib.rows(cell, "internal.holdings", "holdings")) == 44
    assert len(dplib.rows(cell, "internal.clients", "clients")) == 3


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr10_the_wrong_residency_row_is_offered_to_the_other_region(cell):
    other = "US" if CELLS[cell] == "EU" else "EU"
    wrong = [row for row in dplib.rows(cell, "internal.clients", "clients") if row["domicile_region"] != CELLS[cell]]
    assert [(row["client_id"], row["domicile_region"]) for row in wrong] == [(f"CLI-{CELLS[cell]}-0099", other)]
    assert all(row["domicile_region"] == CELLS[cell] for row in dplib.rows(cell, "internal.clients", "contacts"))


# --- 7.6 The planted quality case ---------------------------------------------------------------------


def test_the_planted_quality_case_gives_a_score_of_0_950():
    """ops-q3: 57 of 60 assessments pass not_future; the product is below its target."""
    case = WORLD["quality_case"]
    rows = dplib.rows("global", case["product"], "assessments")
    future = sorted(row["assessment_id"] for row in rows if row["assessed_on"] > DEMO_DATE)
    assert future == case["assessments"]
    for row in rows:
        if row["assessment_id"] in case["assessments"]:
            assert row["assessed_on"] == case["assessed_on"]
            assert row["valid_from"] > DEMO_DATE, "no standing build holds the row, whatever day the stack runs"
            assert row["published_at"] <= f"{DEMO_DATE}T23:59:59Z", "the row can be loaded on the demo date"
        else:
            assert row["valid_from"] <= DEMO_DATE
    score = (D(len(rows) - len(future)) / D(len(rows))).quantize(D("0.001"))
    assert str(score) == case["score"]
    assert score < D(case["target"]) == D(dplib.products()[case["product"]]["product"]["quality_target"])


# --- 7.7 P5: the entities a test restricts later; DPR-10 ------------------------------------------------


def test_dpr10_p5_the_issuer_to_restrict_exists_once_and_is_held():
    case = WORLD["restricted_later"]
    one("global", "reference.issuers", "issuers", issuer_id=case["issuer"])
    assert one("global", "reference.security_master", "instruments", instrument_id=case["instrument"])["issuer_id"] == case["issuer"]
    for cell in CELLS:
        # "trading in eu-m001 asks for the position in Halcyon Robotics AG": there is one to hide.
        one(cell, "internal.holdings", "holdings", portfolio_id=f"PRT-{CELLS[cell]}-M001", instrument_id=case["instrument"])


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr10_the_word_halcyon_occurs_only_in_three_kinds_of_rows(cell):
    """The issuer ISS-GL-0042, the instrument INS-GL-0042 and the engagement ENG-<R>-0001, and nowhere else.

    A text that named the issuer without a link to it would stay readable
    after the issuer is restricted (docs/contracts/demo-world.md, 7.7).
    """
    case = WORLD["restricted_later"]
    engagement = dplib.region_text(case["engagement"], cell)
    found = [
        (scope, ident, name, line)
        for scope, ident, name, line in lines_with(case["word"])
        if scope in ("global", cell)
    ]
    places = sorted((scope, ident, name) for scope, ident, name, _ in found)
    assert places == sorted(
        [
            (cell, "internal.engagements", "engagements"),
            ("global", "reference.issuers", "issuers"),
            ("global", "reference.security_master", "instruments"),
        ]
    )
    by_place = {(ident, name): line for _, ident, name, line in found}
    assert f'"issuer_id":"{case["issuer"]}"' in by_place[("reference.issuers", "issuers")]
    assert f'"instrument_id":"{case["instrument"]}"' in by_place[("reference.security_master", "instruments")]
    assert f'"engagement_id":"{engagement}"' in by_place[("internal.engagements", "engagements")]
    assert f'"issuer_id":"{case["issuer"]}"' in by_place[("internal.engagements", "engagements")]
    # Small letters or capitals: no other spelling hides somewhere.
    lowered = [
        line
        for scope in ("global", cell)
        for line in dplib.all_text(scope).split("\n")
        if case["word"].lower() in line.lower()
    ]
    assert len(lowered) == 3


def test_dpr10_the_deal_event_behind_the_restricted_list_exists_once_per_cell():
    """DPR-10, "the restricted issuer and its note": the deal event DEAL-<R>-0001 with its marker headline."""
    for cell in sorted(CELLS):
        event = WORLD["deals"][cell]["events"][0]
        row = one(cell, "internal.deal_events", "deal_events", deal_id=event["id"])
        assert row["headline"] == event["headline"] and row["restricted_list_id"] == WORLD["deals"][cell]["wall"]
        assert [(scope, ident, name) for scope, ident, name, _ in lines_with(f'"{event["id"]}"')] == [
            (cell, "internal.deal_events", "deal_events")
        ]


def test_dpr10_no_row_behind_two_walls_is_planted():
    """A row derived from two mandates is not planted; the tests that need one bring a fixture (ING-07).

    So no landing file can hold a row behind two walls: every batch product
    has the rule none, or one wall read from a column.
    """
    for ident in dplib.batch_ids():
        assert dplib.products()[ident]["product"]["walls"]["kind"] in ("none", "column"), ident
    assert dplib.products()["derived.factor_exposures"]["product"]["walls"]["kind"] == "column"


# --- 7.8 Stewardship engagements and ESG topics ---------------------------------------------------------


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_the_esg_topics_are_the_planted_ones(cell):
    """12 topic rows and 9 hierarchy links, the same in both cells, valid from 2025-01-01."""
    case = WORLD["engagements"]
    topics = dplib.rows(cell, "internal.engagements", "esg_topics")
    links = dplib.rows(cell, "internal.engagements", "esg_topic_hierarchy")
    parents = {row["topic_id"]: row["parent_topic_id"] for row in links}
    assert len(parents) == len(links) == 9
    found = {
        row["code"]: [row["name"], row["hierarchy_level"], parents[row["topic_id"]][4:] if row["topic_id"] in parents else None]
        for row in topics
    }
    assert found == case["topics"]
    assert len(topics) == 12
    for row in topics:
        assert row["topic_id"] == f"EST-{row['code']}"
        assert re.fullmatch(case["topic_code_pattern"], row["code"]), row["code"]
        assert row["valid_from"] == case["topics_valid_from"]
    assert {row["valid_from"] for row in links} == {case["topics_valid_from"]}
    assert all(row["parent_topic_id"] == row["topic_id"][:-1] for row in links), "EST-XA1 is part of EST-XA"
    assert list(dplib.objects("internal.engagements")) == ["esg_topics", "esg_topic_hierarchy", "engagements"], (
        "the files are written and loaded in this order"
    )


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_every_engagement_has_one_issuer_and_the_topic_of_its_subject(cell):
    """Six engagements; the subject at the end of a summary decides the topic."""
    case = WORLD["engagements"]
    rows = dplib.rows(cell, "internal.engagements", "engagements")
    assert [row["engagement_id"] for row in rows] == [
        f"ENG-{CELLS[cell]}-{number:04d}" for number in range(1, case["per_cell"] + 1)
    ]
    names = {row["issuer_id"]: row["name"] for row in dplib.rows("global", "reference.issuers", "issuers")}
    levels = {row["topic_id"]: row["hierarchy_level"] for row in dplib.rows(cell, "internal.engagements", "esg_topics")}
    for row in rows:
        match = re.fullmatch(r"Dialogue with (.+) on (.+)\.", row["summary"])
        assert match, row["summary"]
        issuer_name, subject = match.groups()
        assert issuer_name == names[row["issuer_id"]], "a summary names the issuer of its own row"
        assert row["summary"] == case["summary_form"].format(issuer=issuer_name, subject=subject)
        assert row["topic_id"] == case["subjects"][subject], row["summary"]
        assert levels[row["topic_id"]] == 2, "an engagement concerns a topic of level 2"
        assert row["engagement_status"] in ("open", "closed")
        assert row["engagement_date"] == row["valid_from"] <= DEMO_DATE
    assert "EST-XA3" not in case["subjects"].values(), "no subject maps to XA3"
    assert len({row["issuer_id"] for row in rows}) == len(rows), "one engagement per issuer"


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_the_planted_engagement(cell):
    """client-q5: ENG-<R>-0001 with Halcyon Robotics AG, open, 2026-03-30, topic EST-XC2."""
    expected = WORLD["engagements"]["planted"]
    row = one(cell, "internal.engagements", "engagements", engagement_id=dplib.region_text(expected["id"], cell))
    found = (
        row["issuer_id"],
        row["engagement_status"],
        row["engagement_date"],
        row["valid_from"],
        row["summary"],
        row["topic_id"],
    )
    assert found == (
        expected["issuer"],
        expected["status"],
        expected["date"],
        expected["date"],
        expected["summary"],
        expected["topic"],
    )
    assert expected["issuer"] == WORLD["restricted_later"]["issuer"]
    topic = one(cell, "internal.engagements", "esg_topics", topic_id=expected["topic"])
    assert topic["name"] == WORLD["engagements"]["topics"][expected["topic"][4:]][0] == "Stand-in Topic XC2"
    # "The other five are generated: their issuers are not planted entities."
    named = set(ANCHORS["issuers"]) | set(ANCHORS["officers_of"])
    named |= {event["target"] for deals in WORLD["deals"].values() for event in deals["events"]}
    others = [item for item in dplib.rows(cell, "internal.engagements", "engagements") if item is not row]
    assert len(others) == 5 and not {item["issuer_id"] for item in others} & named


# --- Ticks: the private quote and the awkward tick (DPR-10) ------------------------------------------------


def tick_module():
    return dplib.generator_module("market.ticks")


def take(cell, count, start_ms=1_800_000_000_000):
    stream = tick_module().messages(cell, CELLS[cell], SEED, start_ms, clock=lambda: "2026-12-18T10:00:00Z")
    return list(itertools.islice(stream, count))


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_ticks_six_series_in_turn_five_public_and_one_walled(cell):
    """DPR-10, "the private quote": exactly one series sits behind a wall, the first mandate's."""
    rules = WORLD["ticks"]
    messages = take(cell, 600)
    order = rules["price_series"] + [dplib.region_text(rules["mark_series"], cell)]
    assert [message["series_id"] for message in messages] == order * 100
    names = dplib.columns("market.ticks", "ticks")
    for message in messages:
        assert list(message) == names
        assert message["schema_version"] == 1
        assert message["ts"] == "2026-12-18T10:00:00Z", "event time is the publishing time"
        assert isinstance(message["value"], str) and isinstance(message["seq"], int)
        if message["series_id"].startswith("MARK-"):
            assert (message["kind"], message["subject_class"], message["walls"]) == (
                "mandate_mark",
                "Portfolio",
                [dplib.region_text(rules["mark_wall"], cell)],
            )
            assert message["subject_id"] == message["series_id"][5:]
        else:
            assert (message["kind"], message["subject_class"], message["walls"]) == ("trade_price", "Instrument", [])
            assert message["subject_id"] == message["series_id"][5:]
        pattern = WORLD["series_patterns"][message["kind"]]
        assert re.fullmatch(pattern, message["series_id"])
    walled = {message["series_id"] for message in messages if message["walls"]}
    assert len(walled) == 1


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_ticks_stay_inside_their_bands(cell):
    """A price within 10 percent of the last close; the mark within 1 percent of the planted value."""
    rules = WORLD["ticks"]
    closes = {
        row["instrument_id"]: (D(row["close"]), row["currency"])
        for row in some("global", "market.eod_prices", "prices", price_date=DEMO_DATE)
    }
    nav = D(WORLD["mandates"][cell][0]["nav_amount"])
    messages = [message for number, message in enumerate(take(cell, 6000), start=1) if number != rules["bad_tick_number"]]
    seen = {}
    for message in messages:
        value = D(message["value"])
        assert re.fullmatch(r"\d+\.\d{2}", message["value"]), message["value"]
        if message["kind"] == "trade_price":
            middle, currency = closes[message["subject_id"]]
            assert abs(value - middle) <= middle * D(rules["price_band"]), message
            assert message["unit"] == currency
        else:
            assert abs(value - nav) <= nav * D(rules["mark_band"]), message
            assert message["unit"] == WORLD["mandates"][cell][0]["currency"]
        seen.setdefault(message["series_id"], set()).add(value)
    assert all(len(values) > 10 for values in seen.values()), "a series does not move"
    low, high = (D(text) for text in rules["northwind_range"])
    northwind = [D(message["value"]) for message in messages if message["series_id"] == "TICK-INS-GL-0001"]
    assert low <= min(northwind) and max(northwind) <= high, "trading-q3"


@pytest.mark.parametrize("cell", sorted(CELLS))
def test_dpr10_the_awkward_tick_is_the_50th_after_each_start(cell):
    rules = WORLD["ticks"]
    for start in (1_800_000_000_000, 1_800_000_700_000):
        messages = take(cell, 3000, start)
        bad = [number for number, message in enumerate(messages, start=1) if D(message["value"]) <= 0]
        assert bad == [rules["bad_tick_number"]]
        assert messages[rules["bad_tick_number"] - 1]["value"] == rules["bad_tick_value"]
        assert messages[rules["bad_tick_number"] - 1]["series_id"] == "TICK-INS-GL-0002", "the 50th message is of the second series"


def test_ticks_are_repeatable_and_the_sequence_never_goes_back():
    first = take("eu", 1200)
    assert first == take("eu", 1200)
    assert [message["value"] for message in first] != [message["value"] for message in take("us", 1200)]
    last = {}
    for message in first:
        assert message["seq"] > last.get(message["series_id"], 0)
        last[message["series_id"]] = message["seq"]
    assert last == {series: 1_800_000_000_000 + 200 for series in last}
    # 1200 messages at five per second take four minutes. A restart after that starts above every old number.
    restarted = take("eu", 6, 1_800_000_000_000 + 240_000)
    for message in restarted:
        assert message["seq"] > last[message["series_id"]]
    with pytest.raises(ValueError):
        next(tick_module().messages("eu", "US", SEED, 0))
