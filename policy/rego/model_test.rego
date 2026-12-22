package ifp.model_test

# Unit tests of ifp/model/routes. Test ids: docs/test-plans/policy-bundle.md (POL-xx) and
# api/opa-policy.md, section 13 (C13-x). Fixtures: policy/tests/fixtures/model.json, loaded as
# data.fixtures.model.

fx := data.fixtures.model

routes(inp) := r if {
	r := data.ifp.model.routes with input as inp
}

patch(inp, path, value) := json.patch(inp, [{"op": "replace", "path": path, "value": value}])

with_stamp(inp, resident, synthetic, demo) := json.patch(inp, [
	{"op": "replace", "path": "/data", "value": {"resident": resident, "synthetic": synthetic}},
	{"op": "replace", "path": "/cell_synthetic_demo", "value": demo},
])

public_session := {"sid": null, "wall_scope": "eu-public", "walls": [], "all_walls": false}

# ---------------------------------------------------------------- POL-10 walled session, EU cell (allowance off)

test_pol10_walled_eu_any_stamp_local_only if {
	every resident in [true, false] {
		every synthetic in [true, false] {
			r := routes(with_stamp(fx.walled_resident, resident, synthetic, false))
			r.rule == "walled-or-resident"
			r.permitted == ["local"]
			r.chosen == "local"
			r.facts.session_walled == true
		}
	}
}

# ---------------------------------------------------------------- POL-11 no wall, GLOBAL data only

test_pol11_public_global_hosted_and_local if {
	r := routes(fx.public_global)
	r.rule == "public-global"
	r.permitted == ["local", "hosted"]
	r.chosen == "hosted"
	r.facts == {"session_walled": false, "data_resident": false, "data_synthetic": true, "cell_synthetic_demo": false}
	r.refusal == null
}

test_pol11_public_global_not_synthetic_hosted_allowed if {
	r := routes(with_stamp(fx.public_global, false, false, false))
	r.permitted == ["local", "hosted"]
}

# ---------------------------------------------------------------- POL-12 no wall, resident data

test_pol12_public_resident_local_only if {
	r := routes(with_stamp(fx.public_global, true, false, false))
	r.rule == "walled-or-resident"
	r.permitted == ["local"]
	r.chosen == "local"
}

test_pol12_public_resident_synthetic_eu_local_only if {
	r := routes(with_stamp(fx.public_global, true, true, false))
	r.permitted == ["local"]
}

# ---------------------------------------------------------------- POL-13 the synthetic-demo allowance (fix F1)
#
# The rule is shared by both cells; only the input cell_synthetic_demo differs (eu: false,
# us: true). The US cell's own setting is not tested here (EU-only scope).

test_pol13_walled_allowance_on_synthetic_hosted_allowed if {
	r := routes(with_stamp(fx.walled_resident, true, true, true))
	r.rule == "walled-or-resident-synthetic-demo"
	r.permitted == ["local", "hosted"]
	r.chosen == "hosted"
}

test_pol13_walled_allowance_on_stamp_missing_local_only if {
	inp := json.patch(fx.walled_resident, [
		{"op": "replace", "path": "/data", "value": {"resident": true}},
		{"op": "replace", "path": "/cell_synthetic_demo", "value": true},
	])
	r := routes(inp)
	r.rule == "walled-or-resident"
	r.permitted == ["local"]
	r.facts.data_synthetic == false
}

test_pol13_walled_allowance_on_not_synthetic_local_only if {
	r := routes(with_stamp(fx.walled_resident, true, false, true))
	r.permitted == ["local"]
}

# ---------------------------------------------------------------- POL-14 nothing allowed is available

test_pol14_walled_local_unavailable_refused if {
	r := routes(patch(fx.walled_resident, "/available", {"local": false, "hosted": true}))
	r.permitted == ["local"]
	r.chosen == null
	r.refusal == "no_model_permitted"
}

test_pol14_nothing_available_refused if {
	r := routes(patch(fx.public_global, "/available", {"local": false, "hosted": false}))
	r.chosen == null
	r.refusal == "no_model_permitted"
}

test_no_refusal_when_a_route_is_chosen if {
	routes(fx.walled_resident).refusal == null
}

# ---------------------------------------------------------------- C13-9 every row of the table, with and without hosted

test_c13_9_table_rows if {
	rows := [
		# walled, resident, synthetic, demo, hosted available -> permitted, chosen
		[false, false, false, false, true, ["local", "hosted"], "hosted"],
		[false, false, false, false, false, ["local", "hosted"], "local"],
		[true, false, false, false, true, ["local"], "local"],
		[true, false, false, false, false, ["local"], "local"],
		[false, true, false, false, true, ["local"], "local"],
		[true, true, true, false, true, ["local"], "local"],
		[true, true, true, true, true, ["local", "hosted"], "hosted"],
		[true, true, true, true, false, ["local", "hosted"], "local"],
		[false, true, true, true, true, ["local", "hosted"], "hosted"],
		[true, false, false, true, true, ["local"], "local"],
	]
	every row in rows {
		session := {true: fx.walled_resident.session, false: public_session}[row[0]]
		inp := json.patch(fx.walled_resident, [
			{"op": "replace", "path": "/session", "value": session},
			{"op": "replace", "path": "/data", "value": {"resident": row[1], "synthetic": row[2]}},
			{"op": "replace", "path": "/cell_synthetic_demo", "value": row[3]},
			{"op": "replace", "path": "/available", "value": {"local": true, "hosted": row[4]}},
		])
		r := routes(inp)
		r.permitted == row[5]
		r.chosen == row[6]
	}
}

# ---------------------------------------------------------------- C13-10 session_walled is derived

test_c13_10_extra_session_walled_field_changes_nothing if {
	inp := json.patch(fx.walled_resident, [
		{"op": "add", "path": "/session_walled", "value": false},
		{"op": "add", "path": "/session/session_walled", "value": false},
		{"op": "add", "path": "/facts", "value": {"session_walled": false}},
		{"op": "replace", "path": "/data", "value": {"resident": false, "synthetic": false}},
	])
	r := routes(inp)
	r.permitted == ["local"]
	r.facts.session_walled == true
}

test_all_walls_session_is_walled if {
	inp := patch(fx.public_global, "/session", {"sid": null, "wall_scope": "eu-all", "walls": [], "all_walls": true})
	r := routes(inp)
	r.facts.session_walled == true
	r.permitted == ["local"]
}

test_walled_scope_with_walls_left_out_is_walled if {
	# A session that names a walled scope but lists no walls is still walled.
	inp := patch(fx.public_global, "/session", {"sid": null, "wall_scope": "eu-m001", "walls": [], "all_walls": false})
	routes(inp).permitted == ["local"]
}

test_unknown_scope_is_walled if {
	inp := patch(fx.public_global, "/session/wall_scope", "eu-nowhere")
	routes(inp).permitted == ["local"]
}

test_scope_of_other_cell_is_walled if {
	inp := patch(fx.public_global, "/session/wall_scope", "us-public")
	routes(inp).permitted == ["local"]
}

test_resident_missing_is_resident if {
	inp := patch(fx.public_global, "/data", {"synthetic": true})
	r := routes(inp)
	r.facts.data_resident == true
	r.permitted == ["local"]
}

test_demo_flag_not_boolean_is_off if {
	inp := json.patch(fx.walled_resident, [{"op": "replace", "path": "/cell_synthetic_demo", "value": "true"}])
	routes(inp).permitted == ["local"]
}

# ---------------------------------------------------------------- C13-12 empty input; wrong caller

test_c13_12_empty_input_no_route if {
	r := routes({})
	r.rule == null
	r.permitted == []
	r.chosen == null
	r.refusal == "no_model_permitted"
}

test_no_input_no_route if {
	data.ifp.model.routes.chosen == null
}

test_other_caller_no_route if {
	r := routes(patch(fx.public_global, "/caller", "agent-risk-m001"))
	r.chosen == null
}

test_cell_region_mismatch_no_route if {
	r := routes(patch(fx.public_global, "/region", "US"))
	r.chosen == null
}
