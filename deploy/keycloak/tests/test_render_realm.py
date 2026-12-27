"""Unit tests of tools/render_realm.py and of the realm file it gives.

The case numbers are those of deploy/images/keycloak/TESTPLAN.md. R1 to R5 of
docs/contracts/api/keycloak-realm.md, section 12, are cases 18, 08, 16, 10 and 09 here.
"""

import copy
import json
import pathlib
import re
import sys
import uuid

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent.parent / "tools"))

import render_realm  # noqa: E402

SOURCE = HERE.parent / "demo-users.yaml"
REALM_FILE = HERE.parent / "realm-ifp.json"

# demo-world.md, section 4 - written out again here on purpose, so that a slip in
# demo-users.yaml is caught by a second, independent copy.
EXPECTED = {
    "rita.research": ("Rita Research", "research-analyst", ["EU"], ["RL-EU-01"], ["eu-public", "eu-rl01"]),
    "ravi.research": ("Ravi Research", "research-analyst", ["EU"], [], ["eu-public"]),
    "rob.risk": ("Rob Risk", "risk-analyst", ["EU"], ["M-EU-001", "M-EU-002"], ["eu-m001", "eu-m002", "eu-public"]),
    "clara.client": ("Clara Client", "client-manager", ["EU"], ["M-EU-001"], ["eu-m001"]),
    "chen.client": ("Chen Client", "client-manager", ["EU"], ["M-EU-002"], ["eu-m002"]),
    "tom.trader": ("Tom Trader", "trader", ["EU"], ["M-EU-001"], ["eu-m001", "eu-public"]),
    "olga.ops": ("Olga Ops", "ops-analyst", ["EU", "US"], [], ["eu-public", "us-public"]),
    "stella.steward": ("Stella Steward", "data-steward", ["EU", "US"], [], ["eu-public", "us-public"]),
    "carl.compliance": ("Carl Compliance", "compliance-officer", ["EU", "US"], [], ["eu-public", "us-public"]),
    "cora.compliance": ("Cora Compliance", "compliance-officer", ["EU", "US"], [], ["eu-public", "us-public"]),
    "nina.none": ("Nina None", None, [], [], []),
    "uma.research": ("Uma Research", "research-analyst", ["US"], ["RL-US-01"], ["us-public", "us-rl01"]),
    "ulf.risk": ("Ulf Risk", "risk-analyst", ["US"], ["M-US-001", "M-US-002"], ["us-m001", "us-m002", "us-public"]),
    "una.client": ("Una Client", "client-manager", ["US"], ["M-US-001"], ["us-m001"]),
    "tess.trader": ("Tess Trader", "trader", ["US"], ["M-US-001"], ["us-m001", "us-public"]),
    "gina.global": (
        "Gina Global",
        "risk-analyst",
        ["EU", "US"],
        ["M-EU-001", "M-US-001"],
        ["eu-m001", "eu-public", "us-m001", "us-public"],
    ),
}


@pytest.fixture(scope="module")
def data():
    return render_realm.load_demo_users(SOURCE)


@pytest.fixture(scope="module")
def realm(data):
    return render_realm.build_realm(data)


def by_client(realm, client_id):
    return next(client for client in realm["clients"] if client["clientId"] == client_id)


# ---------------------------------------------------------------- the source file


def test_01_sixteen_users_in_the_contract_order(data):
    assert [user["username"] for user in data["users"]] == list(EXPECTED)


def test_02_every_user_matches_the_contract_table(data):
    for user in data["users"]:
        name, role, regions, walls, contexts = EXPECTED[user["username"]]
        assert user["first_name"] + " " + user["last_name"] == name
        assert user["role"] == role
        assert user["regions"] == regions
        assert render_realm.user_walls(user) == walls
        assert all(wall.startswith("M-") for wall in user["mandates"])
        assert all(wall.startswith("RL-") for wall in user["restricted_lists"])
        assert user["working_contexts"] == contexts


def test_03_password_is_demo_plus_user_name(data):
    for user in data["users"]:
        assert "password" not in user  # never written; always derived
        assert render_realm.password_of(user) == "demo-" + user["username"]


def test_04_working_contexts_follow_the_rule(data):
    for user in data["users"]:
        assert set(render_realm.working_contexts(data, user)) == set(user["working_contexts"])


def test_05_nobody_gets_the_all_walls_scope(data):
    for user in data["users"]:
        assert "eu-all" not in user["working_contexts"]
        assert "us-all" not in user["working_contexts"]


# ---------------------------------------------------------------- the realm


def test_06_realm_basics(realm):
    assert realm["realm"] == "ifp"
    assert realm["enabled"] is True
    assert realm["accessTokenLifespan"] == 300
    assert realm["ssoSessionIdleTimeout"] == 1800
    assert realm["ssoSessionMaxLifespan"] == 28800
    assert realm["registrationAllowed"] is False
    # docs/contracts/api/keycloak-realm.md, section 5
    assert realm["displayName"] == "Investment federated platform (DEMO)"
    # branch 38: the sign-in pages in the portal's look (deploy/images/keycloak/theme/ifp)
    assert realm["loginTheme"] == "ifp"
    # branch 56a: the sign-in pages in English or French; the portal sends ui_locales (web.md 4.4)
    assert realm["internationalizationEnabled"] is True
    assert realm["supportedLocales"] == ["en", "fr"] and realm["defaultLocale"] == "en"
    assert realm["sslRequired"] == "none" and realm["defaultSignatureAlgorithm"] == "RS256"
    for name in ("resetPasswordAllowed", "rememberMe", "verifyEmail", "loginWithEmailAllowed",
                 "editUsernameAllowed", "bruteForceProtected", "revokeRefreshToken"):
        assert realm[name] is False, name
    assert (realm["accessCodeLifespan"], realm["accessCodeLifespanLogin"], realm["accessCodeLifespanUserAction"]) == (
        60, 1800, 300)
    assert realm["eventsEnabled"] is True and realm["eventsExpiration"] == 604800
    assert realm["adminEventsEnabled"] is True
    (verify_profile,) = [action for action in realm["requiredActions"] if action["alias"] == "VERIFY_PROFILE"]
    assert verify_profile["enabled"] is False and verify_profile["defaultAction"] is False
    profile = json.loads(
        realm["components"]["org.keycloak.userprofile.UserProfileProvider"][0]["config"]["kc.user.profile.config"][0]
    )
    (email,) = [attribute for attribute in profile["attributes"] if attribute["name"] == "email"]
    assert "required" not in email


def test_07_groups(realm):
    paths = {sub["path"] for group in realm["groups"] for sub in group["subGroups"]}
    assert paths == {
        "/roles/research-analyst",
        "/roles/risk-analyst",
        "/roles/client-manager",
        "/roles/trader",
        "/roles/ops-analyst",
        "/roles/data-steward",
        "/roles/compliance-officer",
        "/regions/EU",
        "/regions/US",
        "/mandates/M-EU-001",
        "/mandates/M-EU-002",
        "/mandates/M-US-001",
        "/mandates/M-US-002",
        "/restricted-lists/RL-EU-01",
        "/restricted-lists/RL-US-01",
    }


def test_08_users_and_their_groups(realm):
    users = {user["username"]: user for user in realm["users"]}
    assert set(users) == set(EXPECTED)
    assert users["rob.risk"]["groups"] == [
        "/roles/risk-analyst",
        "/regions/EU",
        "/mandates/M-EU-001",
        "/mandates/M-EU-002",
    ]
    assert users["rita.research"]["groups"] == ["/roles/research-analyst", "/regions/EU", "/restricted-lists/RL-EU-01"]
    assert users["gina.global"]["groups"] == [
        "/roles/risk-analyst",
        "/regions/EU",
        "/regions/US",
        "/mandates/M-EU-001",
        "/mandates/M-US-001",
    ]
    assert users["nina.none"]["groups"] == []
    assert users["rob.risk"]["firstName"] == "Rob" and users["rob.risk"]["lastName"] == "Risk"
    for name, user in users.items():
        assert user["enabled"] is True and user["emailVerified"] is True
        assert user["credentials"] == [{"type": "password", "value": "demo-" + name, "temporary": False}]
        assert user["requiredActions"] == []
        assert "email" not in user
        assert all(path in _all_group_paths(realm) for path in user["groups"])


def _all_group_paths(realm):
    return {sub["path"] for group in realm["groups"] for sub in group["subGroups"]}


def test_09_user_ids_are_stable_and_distinct(realm, data):
    ids = [user["id"] for user in realm["users"]]
    assert len(set(ids)) == len(ids)
    assert ids == [user["id"] for user in render_realm.build_realm(data)["users"]]
    assert all(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", i) for i in ids)
    for user in realm["users"]:
        assert user["id"] == str(uuid.uuid5(uuid.NAMESPACE_URL, "https://ifp.example/users/" + user["username"]))


def test_10_the_five_clients_of_the_contract(realm):
    enabled = [client["clientId"] for client in realm["clients"] if client["enabled"]]
    assert enabled == [
        "ifp-portal-eu",
        "ifp-portal-us",
        "ifp-platform-eu",
        "ifp-platform-us",
        "sys-sample-dashboard",
    ]
    switched_off = {client["clientId"]: client for client in realm["clients"] if not client["enabled"]}
    assert set(switched_off) == {"account", "account-console", "admin-cli", "security-admin-console"}
    for client in switched_off.values():
        assert client["directAccessGrantsEnabled"] is False and client["standardFlowEnabled"] is False
        assert client["serviceAccountsEnabled"] is False and "secret" not in client


@pytest.mark.parametrize("cell,port", [("eu", 8080), ("us", 8081)])
def test_11_portal_client(realm, cell, port):
    client = by_client(realm, f"ifp-portal-{cell}")
    assert client["publicClient"] is False
    assert client["standardFlowEnabled"] is True
    assert client["directAccessGrantsEnabled"] is False
    assert client["implicitFlowEnabled"] is False
    assert client["serviceAccountsEnabled"] is False
    assert client["redirectUris"] == [f"http://localhost:{port}/api/v1/auth/callback"]
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"
    assert client["attributes"]["post.logout.redirect.uris"] == f"http://localhost:{port}/"
    assert client["attributes"]["standard.token.exchange.enabled"] == "true"
    assert client["defaultClientScopes"] == ["basic", "profile", "ifp-entitlements"]
    other = "us" if cell == "eu" else "eu"
    assert client["optionalClientScopes"] == [f"ifp-aud-platform-{cell}", f"ifp-aud-platform-{other}"]
    assert client["rootUrl"] == client["baseUrl"] == f"http://localhost:{port}/"
    assert client["webOrigins"] == [] and client["fullScopeAllowed"] is False
    assert client["consentRequired"] is False and client["frontchannelLogout"] is False
    assert client["clientAuthenticatorType"] == "client-secret"
    (mapper,) = client["protocolMappers"]
    assert (mapper["name"], mapper["protocolMapper"]) == ("aud-self", "oidc-audience-mapper")
    assert mapper["config"]["included.client.audience"] == f"ifp-portal-{cell}"
    assert mapper["config"]["access.token.claim"] == "true" and mapper["config"]["id.token.claim"] == "false"
    assert client["secret"] == "${IFP_KC_SECRET_PORTAL_" + cell.upper() + "}"


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_12_platform_client_is_bearer_only(realm, cell):
    client = by_client(realm, f"ifp-platform-{cell}")
    assert client["bearerOnly"] is True
    assert client["standardFlowEnabled"] is False
    assert client["directAccessGrantsEnabled"] is False
    assert client["serviceAccountsEnabled"] is False
    assert client["redirectUris"] == [] and client["webOrigins"] == [] and client["publicClient"] is False
    assert "secret" not in client


def test_13_system_client(realm):
    client = by_client(realm, "sys-sample-dashboard")
    assert client["serviceAccountsEnabled"] is True
    assert client["standardFlowEnabled"] is False
    assert client["directAccessGrantsEnabled"] is False
    assert client["secret"] == "${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}"
    assert client["defaultClientScopes"] == ["basic"] and client["optionalClientScopes"] == []
    assert client["fullScopeAllowed"] is False and client["publicClient"] is False
    mappers = {mapper["name"]: mapper for mapper in client["protocolMappers"]}
    assert set(mappers) == {"aud-platform-eu", "aud-platform-us", "ifp-system"}
    assert mappers["ifp-system"]["protocolMapper"] == "oidc-hardcoded-claim-mapper"
    assert mappers["ifp-system"]["config"]["claim.name"] == "ifp_system"
    assert mappers["ifp-system"]["config"]["claim.value"] == "sample-dashboard"
    assert mappers["ifp-system"]["config"]["jsonType.label"] == "String"
    audiences = {
        mapper["config"]["included.client.audience"]
        for mapper in client["protocolMappers"]
        if mapper["protocolMapper"] == "oidc-audience-mapper"
    }
    assert audiences == {"ifp-platform-eu", "ifp-platform-us"}


def test_14_entitlements_scope_has_the_group_mapper(realm):
    scope = next(scope for scope in realm["clientScopes"] if scope["name"] == "ifp-entitlements")
    (mapper,) = scope["protocolMappers"]
    assert mapper["name"] == "ifp-groups"
    assert mapper["protocolMapper"] == "oidc-group-membership-mapper"
    assert mapper["config"]["claim.name"] == "ifp_groups"
    assert mapper["config"]["full.path"] == "true"
    assert mapper["config"]["access.token.claim"] == "true"
    assert mapper["config"]["id.token.claim"] == "false"
    assert mapper["config"]["userinfo.token.claim"] == "false"


@pytest.mark.parametrize("cell", ["eu", "us"])
def test_14b_the_audience_scopes(realm, cell):
    scope = next(scope for scope in realm["clientScopes"] if scope["name"] == f"ifp-aud-platform-{cell}")
    (mapper,) = scope["protocolMappers"]
    assert (mapper["name"], mapper["protocolMapper"]) == (f"aud-platform-{cell}", "oidc-audience-mapper")
    assert mapper["config"]["included.client.audience"] == f"ifp-platform-{cell}"
    assert mapper["config"]["access.token.claim"] == "true" and mapper["config"]["id.token.claim"] == "false"
    assert {scope["name"] for scope in realm["clientScopes"]} == {
        "basic", "profile", "ifp-entitlements", "ifp-aud-platform-eu", "ifp-aud-platform-us"}


def test_15_only_the_three_client_secrets_come_from_the_environment(data):
    text = render_realm.render(data)
    assert sorted(set(re.findall(r"\$\{[^}]*\}", text))) == [
        "${IFP_KC_SECRET_PORTAL_EU}",
        "${IFP_KC_SECRET_PORTAL_US}",
        "${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}",
    ]


def test_16_no_secret_value_and_no_mail_address_in_the_realm_file(data):
    text = render_realm.render(data)
    assert "demo-portal-eu-secret" not in text
    assert "demo-sample-dashboard-secret" not in text
    assert "@" not in text


def test_17_rendering_is_stable(data):
    first = render_realm.render(data)
    assert first == render_realm.render(copy.deepcopy(data))
    assert first.endswith("\n") and "\r" not in first
    assert json.loads(first)["realm"] == "ifp"


def test_18_the_committed_realm_file_is_up_to_date(data):
    assert REALM_FILE.exists(), "realm-ifp.json is missing: render it and commit it"
    assert REALM_FILE.read_bytes().decode("utf-8") == render_realm.render(data)


# ---------------------------------------------------------------- what it must refuse


def broken(data, change):
    bad = copy.deepcopy(data)
    change(bad)
    return bad


def test_20_refuses_a_password_written_in_the_file(data):
    bad = broken(data, lambda d: d["users"][0].__setitem__("password", "something-else"))
    with pytest.raises(render_realm.DemoUsersError, match="password"):
        render_realm.validate(bad)


def test_21_refuses_an_unknown_job_role(data):
    bad = broken(data, lambda d: d["users"][0].__setitem__("role", "superuser"))
    with pytest.raises(render_realm.DemoUsersError, match="job role"):
        render_realm.validate(bad)


def test_22_refuses_an_unknown_wall(data):
    bad = broken(data, lambda d: d["users"][0].__setitem__("mandates", ["M-XX-999"]))
    with pytest.raises(render_realm.DemoUsersError, match="unknown wall"):
        render_realm.validate(bad)
    bad = broken(data, lambda d: d["users"][0].__setitem__("mandates", ["RL-EU-01"]))
    with pytest.raises(render_realm.DemoUsersError, match="does not belong under mandates"):
        render_realm.validate(bad)


def test_23_refuses_an_unknown_region(data):
    bad = broken(data, lambda d: d["users"][0].__setitem__("regions", ["MARS"]))
    with pytest.raises(render_realm.DemoUsersError, match="region"):
        render_realm.validate(bad)


def test_24_refuses_a_working_context_the_rule_does_not_give(data):
    bad = broken(data, lambda d: d["users"][1]["working_contexts"].append("eu-m001"))
    with pytest.raises(render_realm.DemoUsersError, match="rule"):
        render_realm.validate(bad)


def test_25_refuses_a_user_listed_twice(data):
    bad = broken(data, lambda d: d["users"].append(copy.deepcopy(d["users"][0])))
    with pytest.raises(render_realm.DemoUsersError, match="twice"):
        render_realm.validate(bad)


def test_26_refuses_another_realm_name(data):
    bad = broken(data, lambda d: d.__setitem__("realm", "master"))
    with pytest.raises(render_realm.DemoUsersError, match="realm"):
        render_realm.validate(bad)


def test_27_check_mode_fails_on_a_stale_file(tmp_path, capsys):
    stale = tmp_path / "realm-ifp.json"
    stale.write_text("{}\n", encoding="utf-8")
    assert render_realm.main(["--check", "--out", str(stale)]) == 1
    assert "not what the template and demo-users.yaml give" in capsys.readouterr().err


def test_29_refuses_a_template_with_users_or_without_a_group(data, tmp_path):
    template = render_realm.load_template()
    with_users = tmp_path / "with-users.json"
    with_users.write_text(json.dumps({**template, "users": []}), encoding="utf-8")
    with pytest.raises(render_realm.DemoUsersError, match="holds no users"):
        render_realm.load_template(with_users)
    fewer = copy.deepcopy(template)
    fewer["groups"] = [group for group in fewer["groups"] if group["name"] != "regions"]
    with pytest.raises(render_realm.DemoUsersError, match="no group '/regions/EU'"):
        render_realm.build_realm(data, fewer)


def test_30_the_template_is_sorted_json_with_lf(data):
    path = render_realm.DEFAULT_TEMPLATE
    text = path.read_bytes().decode("utf-8")
    assert text == json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    assert "\r" not in text


def test_28_check_mode_passes_on_a_fresh_file(tmp_path):
    fresh = tmp_path / "realm-ifp.json"
    assert render_realm.main(["--out", str(fresh)]) == 0
    assert render_realm.main(["--check", "--out", str(fresh)]) == 0
