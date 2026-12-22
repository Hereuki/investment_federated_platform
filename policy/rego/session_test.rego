package ifp.session_test

# Unit tests of ifp/session/allow. Test ids: docs/test-plans/policy-bundle.md (POL-xx) and
# api/opa-policy.md, section 13 (C13-x). Fixtures: policy/tests/fixtures/session.json, loaded
# as data.fixtures.session. The clock is fixed at 2026-12-21T09:20:00Z.

now_ns := 1797844800000000000

fx := data.fixtures.session

decide(inp) := {"allow": a, "deny": d} if {
	a := data.ifp.session.allow with input as inp with time.now_ns as now_ns
	d := data.ifp.session.deny with input as inp with time.now_ns as now_ns
}

allowed(inp) if {
	r := decide(inp)
	r.allow == true
	r.deny == set()
}

denied_with(inp, codes) if {
	r := decide(inp)
	r.allow == false
	r.deny == codes
}

denied_including(inp, code) if {
	r := decide(inp)
	r.allow == false
	code in r.deny
}

patch(inp, path, value) := json.patch(inp, [{"op": "replace", "path": path, "value": value}])

within(inp) if data.ifp.session.scope_within_entitlements(inp)

# ---------------------------------------------------------------- POL-02 default deny

test_pol02_empty_input_denied if {
	r := decide({})
	r.allow == false
	"input_invalid" in r.deny
}

test_pol02_no_input_denied if {
	not data.ifp.session.allow
	data.ifp.session.deny == {"input_invalid"}
}

test_pol02_allow_is_false_not_undefined if {
	data.ifp.session.allow == false with input as {}
}

test_pol02_unknown_top_field_denied if {
	denied_with(object.union(fx.agent_risk_m001, {"extra": true}), {"input_invalid"})
}

test_pol02_unknown_nested_field_denied if {
	inp := json.patch(fx.agent_risk_m001, [{"op": "add", "path": "/requested/scope_override", "value": "eu-all"}])
	denied_with(inp, {"input_invalid"})
}

test_pol02_missing_purpose_denied if {
	inp := json.remove(fx.agent_risk_m001, ["requested/purpose"])
	denied_including(inp, "input_invalid")
	denied_including(inp, "purpose_mismatch")
}

test_pol02_wrong_type_denied if {
	denied_with(patch(fx.agent_risk_m001, "/entitlements/walls", "M-EU-001"), {"input_invalid", "wall_not_entitled"})
}

test_pol02_unknown_kind_denied if {
	denied_including(patch(fx.agent_risk_m001, "/kind", "admin"), "input_invalid")
}

# ---------------------------------------------------------------- POL-03, C13-1 happy paths

test_pol03_risk_analyst_risk_agent_eu_allowed if {
	allowed(fx.agent_risk_m001)
}

test_research_analyst_research_public_allowed if {
	allowed(fx.agent_research_public)
}

test_risk_analyst_research_agent_public_allowed if {
	inp := json.patch(fx.agent_research_public, [
		{"op": "replace", "path": "/entitlements", "value": fx.agent_risk_m001.entitlements},
	])
	allowed(inp)
}

# ---------------------------------------------------------------- POL-04 role -> agent table

test_pol04_risk_analyst_trading_agent_denied if {
	inp := json.patch(fx.agent_risk_m001, [
		{"op": "replace", "path": "/requested/agent", "value": "trading"},
		{"op": "replace", "path": "/requested/contract", "value": "trading"},
		{"op": "replace", "path": "/requested/purpose", "value": "trading"},
	])
	denied_with(inp, {"role_agent_not_allowed"})
}

test_role_without_any_agent_denied if {
	denied_with(patch(fx.agent_risk_m001, "/entitlements/roles", []), {"role_agent_not_allowed"})
}

test_unknown_role_denied if {
	denied_with(patch(fx.agent_risk_m001, "/entitlements/roles", ["admin"]), {"role_agent_not_allowed"})
}

# ---------------------------------------------------------------- POL-05 purposes

test_pol05_purpose_not_in_list_denied if {
	denied_including(patch(fx.agent_risk_m001, "/requested/purpose", "curiosity"), "purpose_mismatch")
}

test_c13_2_purpose_of_another_agent_denied if {
	denied_including(patch(fx.agent_risk_m001, "/requested/purpose", "investment_research"), "purpose_mismatch")
}

test_steward_purpose_for_agent_session_denied if {
	denied_including(patch(fx.agent_risk_m001, "/requested/purpose", "stewardship"), "purpose_mismatch")
}

test_agent_purpose_for_system_session_denied if {
	denied_including(patch(fx.system_public, "/requested/purpose", "operations"), "purpose_mismatch")
}

# ---------------------------------------------------------------- POL-06, POL-07 scope within entitlements (fix D3)

test_pol06_claims_m001_scope_m001_within if {
	inp := patch(fx.agent_risk_m001, "/entitlements/walls", ["M-EU-001"])
	within(inp)
	allowed(inp)
}

test_pol07_scope_with_two_walls_not_within if {
	# No registered scope holds two walls; the rule itself is asked with a scope of two walls.
	scopes := object.union(data.ifp.wall_scopes, {"eu-m001m002": {
		"cell": "eu", "region": "EU", "slug": "m001m002", "label": "test",
		"walls": ["M-EU-001", "M-EU-002"], "all_walls": false,
	}})
	inp := json.patch(fx.agent_risk_m001, [
		{"op": "replace", "path": "/entitlements/walls", "value": ["M-EU-001"]},
		{"op": "replace", "path": "/requested/wall_scope", "value": "eu-m001m002"},
	])
	not within(inp) with data.ifp.wall_scopes as scopes
}

test_pol07_scope_rl01_not_within_m001_claims if {
	inp := json.patch(fx.agent_research_public, [
		{"op": "replace", "path": "/entitlements/walls", "value": ["M-EU-001"]},
		{"op": "replace", "path": "/requested/wall_scope", "value": "eu-rl01"},
	])
	not within(inp)
	denied_with(inp, {"wall_not_entitled"})
}

test_c13_2_one_wall_missing_denied if {
	inp := patch(fx.agent_risk_m001, "/requested/wall_scope", "eu-m002")
	denied_with(patch(inp, "/entitlements/walls", ["M-EU-001"]), {"wall_not_entitled"})
}

test_mandates_without_walls_claim_not_within if {
	# Entitlement is read from "walls" only; a mandate list alone grants nothing.
	inp := patch(fx.agent_risk_m001, "/entitlements/walls", [])
	not within(inp)
	denied_with(inp, {"wall_not_entitled"})
}

test_public_scope_within_any_claims if {
	inp := patch(fx.agent_research_public, "/entitlements/walls", [])
	within(inp)
}

test_unknown_scope_not_within if {
	not within(patch(fx.agent_risk_m001, "/requested/wall_scope", "eu-m009"))
}

# ---------------------------------------------------------------- POL-08 residency, C13-2 region and cell

test_pol08_eu_claims_request_in_us_denied if {
	inp := json.patch(fx.agent_risk_m001, [
		{"op": "replace", "path": "/cell", "value": "us"},
		{"op": "replace", "path": "/region", "value": "US"},
		{"op": "replace", "path": "/requested/wall_scope", "value": "us-m001"},
	])
	denied_including(inp, "region_not_entitled")
	denied_including(inp, "wall_not_entitled")
}

test_pol08_cell_and_region_disagree_denied if {
	denied_including(patch(fx.agent_risk_m001, "/region", "US"), "input_invalid")
}

test_c13_2_scope_of_other_cell_denied if {
	# An EU cell asked for a US scope.
	inp := patch(fx.agent_risk_m001, "/requested/wall_scope", "us-m001")
	denied_including(inp, "scope_other_cell")
}

test_c13_2_region_not_held_denied if {
	denied_with(patch(fx.agent_risk_m001, "/entitlements/regions", []), {"region_not_entitled"})
}

test_c13_2_unknown_scope_denied if {
	denied_including(patch(fx.agent_risk_m001, "/requested/wall_scope", "eu-m009"), "unknown_scope")
}

# ---------------------------------------------------------------- C13-2 other lines of 5.3, kind agent

test_c13_2_caller_not_ask_service_denied if {
	denied_with(patch(fx.agent_risk_m001, "/caller", "portal-backend"), {"caller_not_allowed"})
}

test_c13_2_contract_of_another_agent_denied if {
	denied_with(patch(fx.agent_risk_m001, "/requested/contract", "client"), {"contract_mismatch"})
}

test_c13_2_unknown_contract_denied if {
	denied_with(patch(fx.agent_risk_m001, "/requested/contract", "nope"), {"contract_mismatch"})
}

test_c13_2_pair_without_standing_build_denied if {
	# Risk has no standing build on eu-rl01, even for a person who holds that wall.
	inp := json.patch(fx.agent_risk_m001, [
		{"op": "replace", "path": "/requested/wall_scope", "value": "eu-rl01"},
		{"op": "replace", "path": "/entitlements/walls", "value": ["RL-EU-01"]},
	])
	denied_with(inp, {"no_agent_for_scope"})
}

test_agent_on_all_walls_scope_denied if {
	inp := json.patch(fx.agent_risk_m001, [
		{"op": "replace", "path": "/requested/wall_scope", "value": "eu-all"},
		{"op": "replace", "path": "/entitlements/walls", "value": ["M-EU-001", "M-EU-002", "RL-EU-01"]},
	])
	denied_including(inp, "all_walls_not_permitted")
}

test_agent_asking_all_walls_flag_denied if {
	denied_with(patch(fx.agent_risk_m001, "/requested/all_walls", true), {"all_walls_not_permitted"})
}

test_agent_session_for_a_system_subject_denied if {
	denied_including(patch(fx.agent_risk_m001, "/subject/type", "system"), "region_not_entitled")
}

# ---------------------------------------------------------------- C13-3 steward

test_c13_3_steward_public_allowed if {
	allowed(fx.steward_public)
}

test_c13_3_steward_without_role_denied if {
	denied_with(patch(fx.steward_public, "/entitlements/roles", ["ops-analyst"]), {"steward_role_required"})
}

test_steward_purpose_of_another_role_denied if {
	# A data steward cannot take the compliance officer's purpose.
	denied_with(patch(fx.steward_public, "/requested/purpose", "compliance_oversight"), {"steward_role_required"})
}

test_compliance_officer_steward_public_allowed if {
	inp := json.patch(fx.steward_public, [
		{"op": "replace", "path": "/entitlements/roles", "value": ["compliance-officer"]},
		{"op": "replace", "path": "/requested/purpose", "value": "compliance_oversight"},
	])
	allowed(inp)
}

test_steward_walled_scope_denied if {
	denied_with(patch(fx.steward_public, "/requested/wall_scope", "eu-m001"), {"all_walls_not_permitted"})
}

test_steward_caller_not_oversight_denied if {
	denied_with(patch(fx.steward_public, "/caller", "ask-service"), {"caller_not_allowed"})
}

test_steward_region_not_held_denied if {
	denied_with(patch(fx.steward_public, "/entitlements/regions", ["US"]), {"region_not_entitled"})
}

# ---------------------------------------------------------------- POL-09, C13-4 all walls (decision Q3)

test_pol09_all_walls_no_approval_denied if {
	inp := json.patch(fx.steward_all_approval, [{"op": "replace", "path": "/approval", "value": null}])
	denied_with(inp, {"all_walls_not_permitted"})
}

test_pol09_all_walls_no_basis_denied if {
	inp := json.patch(fx.steward_all_approval, [
		{"op": "replace", "path": "/approval", "value": null},
		{"op": "replace", "path": "/requested/all_walls_basis", "value": null},
	])
	denied_with(inp, {"all_walls_not_permitted"})
}

test_pol09_all_walls_expired_approval_denied if {
	denied_with(patch(fx.steward_all_approval, "/approval/valid_until", "2026-12-21T09:19:59Z"), {"all_walls_not_permitted"})
}

test_pol09_all_walls_valid_approval_allowed if {
	allowed(fx.steward_all_approval)
}

test_c13_4_self_approved_denied if {
	denied_with(patch(fx.steward_all_approval, "/approval/decided_by", fx.steward_all_approval.subject.id), {"all_walls_not_permitted"})
}

test_c13_4_approval_of_another_person_denied if {
	denied_with(patch(fx.steward_all_approval, "/approval/requested_by", "someone-else"), {"all_walls_not_permitted"})
}

test_approval_not_approved_denied if {
	denied_with(patch(fx.steward_all_approval, "/approval/status", "pending"), {"all_walls_not_permitted"})
}

test_approval_of_another_kind_denied if {
	denied_with(patch(fx.steward_all_approval, "/approval/kind", "restriction_add"), {"all_walls_not_permitted"})
}

test_c13_4_compliance_officer_inside_window_allowed if {
	allowed(fx.steward_all_compliance)
}

test_compliance_officer_at_window_end_allowed if {
	allowed(patch(fx.steward_all_compliance, "/subject/auth_time", 1797843000))
}

test_compliance_officer_after_window_denied if {
	denied_with(patch(fx.steward_all_compliance, "/subject/auth_time", 1797842999), {"all_walls_not_permitted"})
}

test_compliance_officer_without_auth_time_denied if {
	denied_including(patch(fx.steward_all_compliance, "/subject/auth_time", null), "all_walls_not_permitted")
}

test_data_steward_compliance_basis_denied if {
	# The all-walls role is the compliance officer's; a data steward needs an approval.
	inp := json.patch(fx.steward_all_approval, [
		{"op": "replace", "path": "/requested/all_walls_basis", "value": "compliance_role"},
		{"op": "replace", "path": "/approval", "value": null},
	])
	denied_with(inp, {"all_walls_not_permitted"})
}

test_all_walls_flag_on_public_scope_denied if {
	denied_with(patch(fx.steward_all_compliance, "/requested/wall_scope", "eu-public"), {"all_walls_not_permitted"})
}

# ---------------------------------------------------------------- POL-16, C13-5 registered systems (fix G1)

test_pol16_system_public_allowed if {
	allowed(fx.system_public)
}

test_pol16_system_walled_scope_denied if {
	denied_with(patch(fx.system_public, "/requested/wall_scope", "eu-m001"), {"system_scope_not_public"})
}

test_system_all_walls_scope_denied if {
	denied_including(patch(fx.system_public, "/requested/wall_scope", "eu-all"), "system_scope_not_public")
}

test_c13_5_system_caller_not_its_own_denied if {
	denied_with(patch(fx.system_public, "/caller", "sys-other"), {"caller_not_allowed"})
}

test_system_contract_of_another_system_denied if {
	denied_with(patch(fx.system_public, "/requested/contract", "ops"), {"contract_mismatch"})
}

# ---------------------------------------------------------------- build_test

test_build_test_allowed if {
	allowed(fx.build_test_m001)
}

test_build_test_other_caller_denied if {
	denied_with(patch(fx.build_test_m001, "/caller", "first-builds"), {"caller_not_allowed"})
}

test_build_test_all_walls_scope_denied if {
	denied_with(patch(fx.build_test_m001, "/requested/wall_scope", "eu-all"), {"caller_not_allowed"})
}

test_build_test_person_subject_denied if {
	denied_with(patch(fx.build_test_m001, "/subject/type", "person"), {"caller_not_allowed"})
}

# ---------------------------------------------------------------- xregion (EU cell side)

test_xregion_allowed if {
	allowed(fx.xregion_risk_m001)
}

test_xregion_not_aggregate_only_denied if {
	denied_with(patch(fx.xregion_risk_m001, "/requested/aggregate_only", false), {"caller_not_allowed"})
}

test_xregion_other_caller_denied if {
	denied_with(patch(fx.xregion_risk_m001, "/caller", "ask-service"), {"caller_not_allowed"})
}

test_xregion_wall_not_held_denied if {
	denied_with(patch(fx.xregion_risk_m001, "/entitlements/walls", ["M-US-001"]), {"wall_not_entitled"})
}

test_xregion_role_without_agent_denied if {
	denied_with(patch(fx.xregion_risk_m001, "/entitlements/roles", ["client-manager"]), {"role_agent_not_allowed"})
}
