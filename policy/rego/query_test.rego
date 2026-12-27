package ifp.query_test

# Unit tests of ifp/query/allow. Test ids: docs/test-plans/policy-bundle.md (POL-xx) and
# api/opa-policy.md, section 13 (C13-x). Fixtures: policy/tests/fixtures/query.json, loaded as
# data.fixtures.query.

fx := data.fixtures.query

decide(inp) := {"allow": a, "deny": d} if {
	a := data.ifp.query.allow with input as inp
	d := data.ifp.query.deny with input as inp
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

# ---------------------------------------------------------------- default deny (POL-02, C13-12)

test_c13_12_empty_input_denied if {
	r := decide({})
	r.allow == false
	"input_invalid" in r.deny
}

test_no_input_denied if {
	not data.ifp.query.allow
	data.ifp.query.deny == {"input_invalid"}
}

test_unknown_field_denied if {
	denied_with(object.union(fx.agent_template, {"extra": 1}), {"input_invalid"})
}

test_unknown_session_claim_denied if {
	inp := json.patch(fx.agent_template, [{"op": "add", "path": "/session/god_mode", "value": true}])
	denied_with(inp, {"input_invalid"})
}

test_missing_build_field_denied if {
	denied_including(json.remove(fx.agent_template, ["build"]), "input_invalid")
}

# ---------------------------------------------------------------- C13-6 happy paths

test_c13_6_agent_template_rest_allowed if {
	allowed(fx.agent_template)
}

test_c13_6_agent_template_mcp_allowed if {
	allowed(patch(fx.agent_template, "/request/surface", "mcp"))
}

test_agent_template_fixed_time_pair_allowed if {
	allowed(fx.agent_template_fixed)
}

test_agent_platform_operation_allowed if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "platform"},
		{"op": "replace", "path": "/request/operation", "value": "series_at"},
	])
	allowed(inp)
}

test_agent_catalog_lookup_without_build_allowed if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "platform"},
		{"op": "replace", "path": "/request/operation", "value": "catalog_lookup"},
		{"op": "replace", "path": "/build", "value": null},
	])
	allowed(inp)
}

test_trading_latest_value_allowed if {
	allowed(fx.trading_latest_value)
}

test_steward_cypher_allowed if {
	allowed(fx.steward_cypher)
}

test_steward_cypher_all_walls_allowed if {
	allowed(fx.steward_cypher_all_walls)
}

test_system_template_allowed if {
	allowed(fx.system_template)
}

test_xregion_aggregate_allowed if {
	allowed(fx.xregion_aggregate)
}

test_agent_other_region_allowed if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "other_region"},
		{"op": "replace", "path": "/request/operation", "value": "holding_totals"},
		{"op": "replace", "path": "/build", "value": null},
	])
	allowed(inp)
}

# ---------------------------------------------------------------- POL-15 query (EP3, fix E4)

test_pol15_template_of_another_contract_denied if {
	# The Risk agent's session asks for an operation of the Client contract.
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/contract", "value": "client"},
		{"op": "replace", "path": "/request/operation", "value": "mandate_portfolio"},
	])
	denied_with(inp, {"contract_mismatch", "operation_not_in_contract"})
}

test_pol15_latest_value_with_fixed_time_pair_denied if {
	inp := json.patch(fx.trading_latest_value, [
		{"op": "replace", "path": "/session/tp", "value": {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}},
		{"op": "replace", "path": "/build/time_mode", "value": "fixed"},
		{"op": "replace", "path": "/build/as_of", "value": "2026-06-30"},
		{"op": "replace", "path": "/build/known_at", "value": "2026-07-15T23:59:59Z"},
	])
	denied_with(inp, {"live_needs_latest"})
}

# ---------------------------------------------------------------- C13-7 each line of 6.3 broken in turn

test_c13_7_agent_session_on_steward_query_denied if {
	denied_with(patch(fx.agent_template, "/instance", "steward-query"), {"instance_kind_mismatch", "caller_not_holder"})
}

test_c13_7_agent_session_on_steward_query_from_oversight_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/instance", "value": "steward-query"},
		{"op": "replace", "path": "/caller", "value": "oversight-service"},
	])
	denied_with(inp, {"instance_kind_mismatch"})
}

test_c13_7_caller_other_than_holder_denied if {
	denied_with(patch(fx.agent_template, "/caller", "agent-risk-m002"), {"caller_not_holder"})
}

test_c13_7_walls_not_those_of_scope_denied if {
	denied_with(patch(fx.agent_template, "/session/walls", ["M-EU-001", "M-EU-002"]), {"scope_mismatch"})
}

test_c13_7_operation_missing_from_contract_denied if {
	denied_with(patch(fx.agent_template, "/request/operation", "drop_tables"), {"operation_not_in_contract"})
}

test_c13_7_platform_operation_not_listed_denied if {
	# The Risk contract does not list latest_value.
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "platform"},
		{"op": "replace", "path": "/request/operation", "value": "latest_value"},
	])
	denied_with(inp, {"operation_not_in_contract"})
}

test_c13_7_build_of_another_wall_scope_denied if {
	denied_with(patch(fx.agent_template, "/build/wall_scope", "eu-m002"), {"build_mismatch"})
}

test_c13_7_build_of_another_time_pair_denied if {
	denied_with(patch(fx.agent_template_fixed, "/build/known_at", "2026-07-16T00:00:00Z"), {"build_mismatch"})
}

test_build_with_latest_mode_for_fixed_session_denied if {
	denied_with(patch(fx.agent_template_fixed, "/build/time_mode", "latest"), {"build_mismatch"})
}

test_build_not_live_denied if {
	denied_with(patch(fx.agent_template, "/build/status", "retired"), {"build_mismatch"})
}

test_build_of_another_projection_denied if {
	denied_with(patch(fx.agent_template, "/build/projection", "client"), {"build_mismatch"})
}

test_template_without_build_denied if {
	denied_with(patch(fx.agent_template, "/build", null), {"build_required"})
}

test_other_region_with_a_build_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "other_region"},
		{"op": "replace", "path": "/request/operation", "value": "holding_totals"},
	])
	denied_with(inp, {"build_required"})
}

test_c13_7_latest_value_fixed_time_pair_denied if {
	inp := json.patch(fx.trading_latest_value, [
		{"op": "replace", "path": "/session/tp", "value": {"mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z"}},
	])
	denied_including(inp, "live_needs_latest")
}

test_c13_7_non_aggregate_on_xregion_denied if {
	inp := json.patch(fx.xregion_aggregate, [{"op": "replace", "path": "/request/kind", "value": "template"}])
	denied_with(inp, {"aggregate_only"})
}

test_xregion_session_without_aggregate_flag_denied if {
	denied_with(patch(fx.xregion_aggregate, "/session/flags/aggregate_only", false), {"aggregate_only"})
}

test_xregion_other_caller_denied if {
	denied_with(patch(fx.xregion_aggregate, "/caller", "ask-service"), {"caller_not_holder"})
}

test_c13_7_all_walls_request_without_claim_denied if {
	denied_with(patch(fx.steward_cypher, "/request/all_walls", true), {"all_walls_not_approved"})
}

test_all_walls_request_without_basis_denied if {
	denied_with(patch(fx.steward_cypher_all_walls, "/session/flags/all_walls_basis", null), {"all_walls_not_approved"})
}

test_all_walls_request_on_query_api_denied if {
	denied_with(patch(fx.agent_template, "/request/all_walls", true), {"all_walls_not_approved"})
}

test_all_walls_session_with_walls_listed_denied if {
	denied_with(patch(fx.steward_cypher_all_walls, "/session/walls", ["M-EU-001"]), {"scope_mismatch"})
}

test_all_walls_claim_on_agent_session_denied if {
	denied_with(patch(fx.agent_template, "/session/all_walls", true), {"scope_mismatch"})
}

test_steward_session_without_steward_flag_denied if {
	denied_with(patch(fx.steward_cypher, "/session/flags/steward", false), {"steward_session_required"})
}

test_steward_query_template_kind_denied if {
	denied_including(patch(fx.steward_cypher, "/request/kind", "template"), "steward_session_required")
}

test_steward_query_other_caller_denied if {
	denied_with(patch(fx.steward_cypher, "/caller", "ask-service"), {"caller_not_holder"})
}

test_session_of_other_region_denied if {
	denied_including(patch(fx.agent_template, "/session/region", "US"), "scope_mismatch")
}

test_session_scope_of_other_cell_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/session/wall_scope", "value": "us-m001"},
		{"op": "replace", "path": "/session/walls", "value": ["M-US-001"]},
	])
	denied_including(inp, "scope_mismatch")
}

test_session_purpose_not_the_contracts_denied if {
	denied_with(patch(fx.agent_template, "/session/purpose", "trading"), {"contract_mismatch"})
}

test_session_projection_not_the_contracts_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/session/projection", "value": "client"},
		{"op": "replace", "path": "/build/projection", "value": "client"},
	])
	denied_with(inp, {"contract_mismatch"})
}

test_unknown_instance_denied if {
	denied_including(patch(fx.agent_template, "/instance", "query-api-2"), "instance_kind_mismatch")
}

test_aggregate_kind_on_query_api_denied if {
	denied_with(patch(fx.agent_template, "/request/kind", "aggregate"), {"instance_kind_mismatch"})
}

test_system_session_on_query_api_denied if {
	denied_including(patch(fx.system_template, "/instance", "query-api"), "instance_kind_mismatch")
}

test_systems_query_other_region_denied if {
	inp := json.patch(fx.system_template, [
		{"op": "replace", "path": "/request/kind", "value": "other_region"},
		{"op": "replace", "path": "/build", "value": null},
	])
	denied_with(inp, {"instance_kind_mismatch"})
}

test_system_caller_not_holder_denied if {
	denied_with(patch(fx.system_template, "/caller", "sys-other"), {"caller_not_holder"})
}

test_system_operation_not_in_its_contract_denied if {
	# fund_holdings is an Ops operation the system contract does not list.
	denied_with(patch(fx.system_template, "/request/operation", "fund_holdings"), {"operation_not_in_contract"})
}

# ---------------------------------------------------------------- C13-8 the ask-service exception

test_c13_8_ask_service_request_build_allowed if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/caller", "value": "ask-service"},
		{"op": "replace", "path": "/request/kind", "value": "platform"},
		{"op": "replace", "path": "/request/operation", "value": "request_build"},
		{"op": "replace", "path": "/build", "value": null},
	])
	allowed(inp)
}

test_c13_8_ask_service_restriction_check_allowed if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/caller", "value": "ask-service"},
		{"op": "replace", "path": "/request/kind", "value": "restriction_check"},
		{"op": "replace", "path": "/request/operation", "value": "restriction_check"},
		{"op": "replace", "path": "/build", "value": null},
	])
	allowed(inp)
}

test_c13_8_ask_service_template_denied if {
	denied_with(patch(fx.agent_template, "/caller", "ask-service"), {"caller_not_holder"})
}

test_c13_8_agent_restriction_check_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "restriction_check"},
		{"op": "replace", "path": "/request/operation", "value": "restriction_check"},
		{"op": "replace", "path": "/build", "value": null},
	])
	denied_with(inp, {"instance_kind_mismatch"})
}

test_restriction_check_operation_name_must_match_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/caller", "value": "ask-service"},
		{"op": "replace", "path": "/request/kind", "value": "restriction_check"},
		{"op": "replace", "path": "/request/operation", "value": "restriction_list"},
		{"op": "replace", "path": "/build", "value": null},
	])
	denied_with(inp, {"operation_not_in_contract"})
}

# ---------------------------------------------------------------- C13-11b restriction list

test_c13_11b_restriction_list_with_oversight_allowed if {
	allowed(fx.restriction_list)
}

test_c13_11b_restriction_list_data_steward_denied if {
	inp := json.patch(fx.restriction_list, [
		{"op": "replace", "path": "/session/flags/oversight", "value": false},
		{"op": "replace", "path": "/session/roles", "value": ["data-steward"]},
		{"op": "replace", "path": "/session/purpose", "value": "stewardship"},
	])
	denied_with(inp, {"oversight_session_required"})
}

test_restriction_list_operation_name_must_match_denied if {
	denied_with(patch(fx.restriction_list, "/request/operation", "cypher"), {"operation_not_in_contract"})
}

test_restriction_list_on_query_api_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "restriction_list"},
		{"op": "replace", "path": "/request/operation", "value": "restriction_list"},
		{"op": "replace", "path": "/build", "value": null},
	])
	denied_including(inp, "instance_kind_mismatch")
}

# ---------------------------------------------------------------- the graph kinds (drawing 07, branch 45)
#
# api/opa-policy.md 13, cases 17 and 19: request.kind traversal and algorithm, with the counts
# graph_calls_in_session and algorithm_calls_by_person_last_hour. The fixture contract gets an
# operation of each kind in data.ifp.contracts[...].operation_kinds.

graph_request(kind, session_calls, person_calls) := json.patch(fx.agent_template, [
	{"op": "replace", "path": "/request/kind", "value": kind},
	{"op": "replace", "path": "/request/operation", "value": graph_operation[kind]},
	{"op": "add", "path": "/request/graph_calls_in_session", "value": session_calls},
	{"op": "add", "path": "/request/algorithm_calls_by_person_last_hour", "value": person_calls},
])

graph_operation := {"traversal": "exposure_reach", "algorithm": "issuer_communities"}

with_graph_operations(contracts) := json.patch(contracts, [
	{"op": "add", "path": "/risk/operations/-", "value": "exposure_reach"},
	{"op": "add", "path": "/risk/operations/-", "value": "issuer_communities"},
	{"op": "add", "path": "/risk/operation_kinds/exposure_reach", "value": "traversal"},
	{"op": "add", "path": "/risk/operation_kinds/issuer_communities", "value": "algorithm"},
])

graph_contracts := with_graph_operations(data.ifp.contracts)

g_allowed(inp) if {
	data.ifp.query.allow with input as inp with data.ifp.contracts as graph_contracts
}

g_deny(inp) := d if {
	d := data.ifp.query.deny with input as inp with data.ifp.contracts as graph_contracts
}

test_c13_17_traversal_and_algorithm_allowed if {
	g_allowed(graph_request("traversal", 0, 0))
	g_allowed(graph_request("algorithm", 0, 0))
}

test_c13_17_session_cap_minus_one_allowed_then_cap_refused if {
	cap := data.ifp.caps.graph_calls_per_session
	g_allowed(graph_request("traversal", cap - 1, 0))
	g_deny(graph_request("traversal", cap, 0)) == {"graph_call_cap_reached"}
	g_deny(graph_request("algorithm", cap, 0)) == {"graph_call_cap_reached"}
}

test_c13_17_person_cap_minus_one_allowed_then_cap_refused if {
	cap := data.ifp.caps.algorithm_calls_per_person_per_hour
	g_allowed(graph_request("algorithm", 0, cap - 1))
	g_deny(graph_request("algorithm", 0, cap)) == {"graph_call_cap_reached"}
	g_allowed(graph_request("traversal", 0, cap)) # the per-person cap counts algorithms only
}

test_c13_17_traversal_on_xregion_denied if {
	inp := json.patch(fx.xregion_aggregate, [
		{"op": "replace", "path": "/request/kind", "value": "traversal"},
		{"op": "add", "path": "/request/graph_calls_in_session", "value": 0},
		{"op": "add", "path": "/request/algorithm_calls_by_person_last_hour", "value": 0},
	])
	d := g_deny(inp)
	"instance_kind_mismatch" in d
	"aggregate_only" in d
}

test_c13_17_algorithm_without_a_build_denied if {
	"build_required" in g_deny(patch(graph_request("algorithm", 0, 0), "/build", null))
}

test_graph_kind_without_the_counts_denied if {
	"input_invalid" in g_deny(json.patch(fx.agent_template, [
		{"op": "replace", "path": "/request/kind", "value": "traversal"},
		{"op": "replace", "path": "/request/operation", "value": "exposure_reach"},
	]))
}

test_graph_counts_on_a_lookup_denied if {
	inp := json.patch(fx.agent_template, [
		{"op": "add", "path": "/request/graph_calls_in_session", "value": 0},
		{"op": "add", "path": "/request/algorithm_calls_by_person_last_hour", "value": 0},
	])
	"input_invalid" in g_deny(inp)
}

test_graph_kind_of_another_operation_kind_denied if {
	# a look-up template asked as an algorithm, an algorithm asked as a traversal
	inp := json.patch(graph_request("algorithm", 0, 0), [{"op": "replace", "path": "/request/operation", "value": "factor_exposure_changes"}])
	"operation_not_in_contract" in g_deny(inp)
	inp2 := json.patch(graph_request("traversal", 0, 0), [{"op": "replace", "path": "/request/operation", "value": "issuer_communities"}])
	"operation_not_in_contract" in g_deny(inp2)
}

test_graph_kind_on_the_systems_door_allowed if {
	contracts := json.patch(data.ifp.contracts, [
		{"op": "add", "path": "/sys-sample-dashboard/operations/-", "value": "fund_reach"},
		{"op": "add", "path": "/sys-sample-dashboard/operation_kinds/fund_reach", "value": "traversal"},
	])
	inp := json.patch(fx.system_template, [
		{"op": "replace", "path": "/request/kind", "value": "traversal"},
		{"op": "replace", "path": "/request/operation", "value": "fund_reach"},
		{"op": "add", "path": "/request/graph_calls_in_session", "value": 0},
		{"op": "add", "path": "/request/algorithm_calls_by_person_last_hour", "value": 0},
	])
	data.ifp.query.allow with input as inp with data.ifp.contracts as contracts
}

test_c13_19_the_caps_come_from_the_data if {
	inp := graph_request("traversal", 1, 0)
	d := data.ifp.query.deny with input as inp with data.ifp.contracts as graph_contracts
		with data.ifp.caps.graph_calls_per_session as 1
	d == {"graph_call_cap_reached"}
}

# ---------------------------------------------------------------- query plans (branch 56b, POL-26 to POL-29)

plan_input := json.patch(fx.agent_template, [
	{"op": "replace", "path": "/request/kind", "value": "plan"},
	{"op": "replace", "path": "/request/operation", "value": "query_plan"},
])

test_pol26_plan_of_a_contract_that_lists_it_allowed if {
	allowed(plan_input)
}

test_pol27_plan_needs_a_build if {
	denied_including(patch(plan_input, "/build", null), "build_required")
}

test_pol27_plan_kind_holds_only_query_plan if {
	denied_with(patch(plan_input, "/request/operation", "issuer_peers"), {"operation_not_in_contract"})
}

test_pol28_plan_of_a_contract_without_it_denied if {
	r := data.ifp.query.deny with input as plan_input
		with data.ifp.contracts.risk.platform_operations as ["semantic_search", "series_at"]
	"operation_not_in_contract" in r
}

test_pol29_plan_on_the_systems_instance_denied if {
	inp := json.patch(fx.system_template, [
		{"op": "replace", "path": "/request/kind", "value": "plan"},
		{"op": "replace", "path": "/request/operation", "value": "query_plan"},
	])
	denied_including(inp, "instance_kind_mismatch")
}
