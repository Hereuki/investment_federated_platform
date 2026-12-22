"""Data products: every planted case is in the generated files, at its exact id and value.

docs/contracts/demo-world.md, sections 7 and 8, and test cases DPR-08,
DPR-09, DPR-10 and DPR-12 of docs/test-plans/data-products.md. The expected
values come from fixtures/data-products/demo_world.yaml, which is typed from
the contract and not from the generators.
"""

import decimal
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

NO_TWO_WALL_ROW = (
    "expected to fail until a contract change: docs/contracts/demo-world.md plants no row behind two walls "
    "(derived.factor_exposures has a one-wall rule there), so the two-mandate derived row of DPR-10 cannot exist"
)
NO_NOTE = (
    "expected to fail until a contract change: docs/contracts/demo-world.md has no research-note product, so the "
    "note of the restricted issuer in DPR-10 cannot exist; the issuer itself is checked"
)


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
    """research-q1: Northwind Energy SE has exactly two peers."""
    for issuer, peers in ANCHORS["peers_of"].items():
        rows = some("global", "alternative.supply_chain", "peer_links", issuer_id=issuer)
        assert sorted(row["peer_id"] for row in rows) == sorted(peers)
        back = some("global", "alternative.supply_chain", "peer_links", peer_id=issuer)
        assert {row["issuer_id"] for row in back} <= set(peers), "read the other way round, there is no third peer either"
        for peer in peers:
            others = {row["peer_id"] for row in some("global", "alternative.supply_chain", "peer_links", issuer_id=peer)}
            others |= {row["issuer_id"] for row in some("global", "alternative.supply_chain", "peer_links", peer_id=peer)}
            assert others <= {issuer}, f"{peer} is a planted entity and gets no other peer link"


def test_anchor_suppliers_are_exactly_the_planted_ones():
    """research-q2: Halcyon Robotics AG has exactly two suppliers, with these revenue shares."""
    for customer, suppliers in ANCHORS["suppliers_of"].items():
        rows = some("global", "alternative.supply_chain", "supplier_links", customer_id=customer)
        found = sorted((row["supplier_id"], row["revenue_share_pct"]) for row in rows)
        assert found == sorted((item["supplier"], item["revenue_share_pct"]) for item in suppliers)
        assert some("global", "alternative.supply_chain", "supplier_links", supplier_id=customer) == []
        for item in suppliers:
            assert len(some("global", "alternative.supply_chain", "supplier_links", supplier_id=item["supplier"])) == 1
            assert some("global", "alternative.supply_chain", "supplier_links", customer_id=item["supplier"]) == []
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
    """research-q3: the two officers of Northwind Energy SE, and nobody else."""
    for issuer, officers in ANCHORS["officers_of"].items():
        rows = some("global", "reference.officers", "roles", issuer_id=issuer)
        assert sorted((row["person_id"], row["role_title"]) for row in rows) == sorted(
            (item["person"], item["role"]) for item in officers
        )
        for item in officers:
            assert one("global", "reference.officers", "persons", person_id=item["person"])["name"] == item["name"]
            assert len(some("global", "reference.officers", "roles", person_id=item["person"])) == 1


def test_officers_every_issuer_but_one_has_one_chief_executive():
    """Not asked by the contract. 60 people, two of them at one issuer: 58 are left to lead 59 issuers."""
    roles = dplib.rows("global", "reference.officers", "roles")
    chiefs = {}
    for row in roles:
        if row["role_title"] == "Chief Executive Officer":
            chiefs.setdefault(row["issuer_id"], []).append(row["person_id"])
    issuers = [row["issuer_id"] for row in dplib.rows("global", "reference.issuers", "issuers")]
    assert all(len(people) == 1 for people in chiefs.values()), "no issuer has two chief executives"
    without = [issuer for issuer in issuers if issuer not in chiefs]
    assert len(without) == 1
    assert [row["role_title"] for row in roles if row["issuer_id"] == without[0]] == ["Chair of the Board"]
    assert {row["issuer_id"] for row in roles} == set(issuers), "every issuer has an officer"
    leaders = [people[0] for people in chiefs.values()]
    assert len(set(leaders)) == len(leaders), "nobody leads two issuers"
    for person in {row["person_id"] for row in roles}:
        held = [row for row in roles if row["person_id"] == person]
        assert len({row["issuer_id"] for row in held}) == len(held) <= 2
        assert len([row for row in held if row["governance_body"] == "executive"]) <= 1, "one executive post at most"
    assert {(row["role_title"], row["governance_body"]) for row in roles} == {
        ("Chief Executive Officer", "executive"),
        ("Chair of the Board", "board"),
        ("Non-Executive Director", "board"),
    }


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
    assert sorted(factors) == sorted(ANCHORS["risk_factors"])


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
            if "text" in item:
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
        if "status" in event:
            assert row["deal_status"] == event["status"]
        if "headline" in event:
            assert row["headline"] == event["headline"]
            assert row["indicative_value"] == event["indicative_value"]
        else:
            assert row["headline"] and "WALLMARK" not in row["headline"], "a made-up headline holds no marker"
            assert row["deal_status"], "every deal event has a status"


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
    # The contract plants 20 holdings, none above 5.0 and 14 or 17 of them below 3.0. So the
    # weights cannot reach 100: the listed holdings are a part of the portfolio, not all of it.
    assert D("30") <= sum(weights) <= D("65"), sum(weights)
    assert all(isinstance(row["quantity"], int) and row["quantity"] > 0 for row in rows)
    for row in rows:
        assert row["holding_id"] == f"HLD-{name}-{row['instrument_id']}"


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
    """risk-q1: eight exposures per mandate portfolio with the planted values."""
    rows = dplib.rows(cell, "derived.factor_exposures", "exposures")
    assert len(rows) == 16
    for portfolio, expected in WORLD["exposures"].items():
        name = dplib.region_text(portfolio, cell)
        found = {row["factor_id"]: row for row in some(cell, "derived.factor_exposures", "exposures", portfolio_id=name)}
        assert {factor: row["exposure_value"] for factor, row in found.items()} == {
            f"FAC-{factor}": value for factor, value in expected.items()
        }
        for factor, row in found.items():
            assert row["exposure_id"] == f"FEX-{name}-{factor}"
            assert row["mandate_id"] == name.replace("PRT-", "M-").replace("-M00", "-00")
    largest = sorted(WORLD["exposures"]["PRT-<R>-M001"].items(), key=lambda item: abs(D(item[1])), reverse=True)[:3]
    assert largest == [("VALUE", "0.42"), ("MOMENTUM", "-0.31"), ("SIZE", "0.18")]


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
    for ident in dplib.batch_ids():
        if dplib.scopes_of(ident) == ("global",):
            continue
        for name in dplib.objects(ident):
            eu = dplib.raw_lines("eu", ident, dplib.file_name(ident, name))
            us = dplib.raw_lines("us", ident, dplib.file_name(ident, name))
            assert len(eu) == len(us), f"{ident}/{name}"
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


@pytest.mark.skip(reason=NO_TWO_WALL_ROW)
def test_dpr10_the_two_mandate_derived_row_exists_once():
    """DPR-10, first item: a derived row behind the walls of two mandates."""


@pytest.mark.skip(reason=NO_NOTE)
def test_dpr10_the_restricted_issuer_has_a_note():
    """DPR-10, third item: the note of the issuer on the restricted list."""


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
