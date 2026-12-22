package ifp.build_test

# Unit tests of ifp/build/allow. Test ids: docs/test-plans/policy-bundle.md (POL-xx) and
# api/opa-policy.md, section 13 (C13-x). Fixtures: policy/tests/fixtures/build.json, loaded as
# data.fixtures.build. The clock is fixed at 2026-12-21T09:20:00Z.

now_ns := 1797844800000000000

fx := data.fixtures.build

decide(inp) := {"allow": a, "deny": d} if {
	a := data.ifp.build.allow with input as inp with time.now_ns as now_ns
	d := data.ifp.build.deny with input as inp with time.now_ns as now_ns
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

# ---------------------------------------------------------------- default deny

test_c13_12_empty_input_denied if {
	r := decide({})
	r.allow == false
	"input_invalid" in r.deny
}

test_no_input_denied if {
	not data.ifp.build.allow
	data.ifp.build.deny == {"input_invalid"}
}

test_unknown_field_denied if {
	denied_with(object.union(fx.standing_risk_m001, {"priority": "high"}), {"input_invalid"})
}

test_bad_request_id_denied if {
	denied_with(patch(fx.standing_risk_m001, "/request/request_id", "req_1"), {"input_invalid"})
}

test_other_caller_denied if {
	denied_with(patch(fx.standing_risk_m001, "/caller", "first-builds"), {"caller_not_allowed"})
}

# ---------------------------------------------------------------- C13-11 happy paths

test_c13_11_standing_pair_allowed if {
	allowed(fx.standing_risk_m001)
}

test_every_eu_standing_build_allowed if {
	every pair in data.ifp.standing_builds {
		inp := json.patch(fx.standing_risk_m001, [
			{"op": "replace", "path": "/request/projection", "value": pair.agent},
			{"op": "replace", "path": "/request/wall_scope", "value": concat("-", ["eu", pair.scope])},
		])
		allowed(inp)
	}
}

test_requested_build_allowed if {
	allowed(fx.requested_risk_m001)
}

test_requested_build_for_scope_without_standing_build_allowed if {
	# A requested build is not limited to the standing pairs.
	inp := json.patch(fx.requested_risk_m001, [{"op": "replace", "path": "/request/wall_scope", "value": "eu-rl01"}])
	allowed(inp)
}

# ---------------------------------------------------------------- POL-17 scope and region (EP2)

test_pol17_scope_not_named_denied if {
	denied_including(patch(fx.standing_risk_m001, "/request/wall_scope", "eu-m009"), "unknown_scope")
}

test_pol17_region_other_than_the_cells_denied if {
	inp := json.patch(fx.standing_risk_m001, [
		{"op": "replace", "path": "/cell", "value": "eu"},
		{"op": "replace", "path": "/request/wall_scope", "value": "us-m001"},
	])
	denied_including(inp, "unknown_scope")
}

test_pol17_cell_and_region_disagree_denied if {
	denied_including(patch(fx.standing_risk_m001, "/region", "US"), "input_invalid")
}

test_all_walls_scope_denied if {
	denied_including(patch(fx.requested_risk_m001, "/request/wall_scope", "eu-all"), "unknown_scope")
}

test_unknown_projection_denied if {
	denied_including(patch(fx.requested_risk_m001, "/request/projection", "secrets"), "unknown_projection")
}

# ---------------------------------------------------------------- C13-11 one code each

test_c13_11_pair_not_in_list_denied if {
	# Risk has no standing build on m001's neighbour rl01.
	denied_with(patch(fx.standing_risk_m001, "/request/wall_scope", "eu-rl01"), {"not_a_standing_build"})
}

test_standing_with_fixed_time_pair_denied if {
	inp := json.patch(fx.standing_risk_m001, [
		{"op": "replace", "path": "/request/time_mode", "value": "fixed"},
		{"op": "replace", "path": "/request/as_of", "value": "2026-06-30"},
		{"op": "replace", "path": "/request/known_at", "value": "2026-07-15T23:59:59Z"},
	])
	denied_with(inp, {"not_a_standing_build"})
}

test_standing_asked_by_a_person_denied if {
	denied_with(patch(fx.standing_risk_m001, "/request/requested_by", "person:abc"), {"not_a_standing_build"})
}

test_c13_11_requested_with_latest_denied if {
	inp := json.patch(fx.requested_risk_m001, [
		{"op": "replace", "path": "/request/time_mode", "value": "latest"},
		{"op": "replace", "path": "/request/as_of", "value": null},
		{"op": "replace", "path": "/request/known_at", "value": null},
	])
	denied_with(inp, {"time_pair_not_allowed"})
}

test_c13_11_future_known_at_denied if {
	denied_with(patch(fx.requested_risk_m001, "/request/known_at", "2026-12-21T09:20:01Z"), {"time_pair_not_allowed"})
}

test_known_at_now_allowed if {
	inp := json.patch(fx.requested_risk_m001, [
		{"op": "replace", "path": "/request/known_at", "value": "2026-12-21T09:20:00Z"},
		{"op": "replace", "path": "/request/as_of", "value": "2026-12-21"},
	])
	allowed(inp)
}

test_as_of_after_known_at_date_denied if {
	denied_with(patch(fx.requested_risk_m001, "/request/as_of", "2026-07-16"), {"time_pair_not_allowed"})
}

test_as_of_on_known_at_date_allowed if {
	allowed(patch(fx.requested_risk_m001, "/request/as_of", "2026-07-15"))
}

test_requested_by_a_service_denied if {
	denied_with(patch(fx.requested_risk_m001, "/request/requested_by", "service:first-builds"), {"time_pair_not_allowed"})
}

test_malformed_date_denied if {
	denied_with(patch(fx.requested_risk_m001, "/request/as_of", "30/06/2026"), {"time_pair_not_allowed"})
}

test_c13_11_at_daily_cap_denied if {
	denied_with(patch(fx.requested_risk_m001, "/state/requested_today", 3), {"queue_cap_reached"})
}

test_below_daily_cap_allowed if {
	allowed(patch(fx.requested_risk_m001, "/state/requested_today", 2))
}

test_c13_11_row_cap_too_high_denied if {
	denied_with(patch(fx.standing_risk_m001, "/spec/row_cap", 50001), {"row_cap_exceeded"})
}

test_row_cap_at_cap_allowed if {
	allowed(patch(fx.standing_risk_m001, "/spec/row_cap", 50000))
}

# ---------------------------------------------------------------- C13-11a slots

test_c13_11a_requested_two_free_slots_allowed if {
	allowed(patch(fx.requested_risk_m001, "/state/free_slots", 2))
}

test_c13_11a_requested_one_free_slot_denied if {
	denied_with(patch(fx.requested_risk_m001, "/state/free_slots", 1), {"no_free_slot"})
}

test_c13_11a_standing_one_free_slot_allowed if {
	allowed(patch(fx.standing_risk_m001, "/state/free_slots", 1))
}

test_c13_11a_standing_no_free_slot_denied if {
	denied_with(patch(fx.standing_risk_m001, "/state/free_slots", 0), {"no_free_slot"})
}
