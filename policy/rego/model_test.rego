package ifp.model_test

inp(walls, resident, synthetic, demo, hosted) := {
	"cell": "eu", "region": "EU", "caller": "llm-gateway",
	"session": {"sid": null, "wall_scope": "eu-m001", "walls": walls, "all_walls": false},
	"data": {"resident": resident, "synthetic": synthetic},
	"cell_synthetic_demo": demo,
	"available": {"local": true, "hosted": hosted},
}

test_walled_eu_session_gets_local_only if {
	r := data.ifp.model.routes with input as inp(["M-EU-001"], true, true, false, true)
	r.rule == "walled-or-resident"
	r.permitted == ["local"]
	r.chosen == "local"
}

test_walled_synthetic_demo_may_use_hosted if {
	r := data.ifp.model.routes with input as inp(["M-US-001"], true, true, true, true)
	r.chosen == "hosted"
}

test_public_without_key_gets_local if {
	r := data.ifp.model.routes with input as inp([], false, true, false, false)
	r.rule == "public-global"
	r.chosen == "local"
}

test_empty_input_chooses_nothing if {
	r := data.ifp.model.routes with input as {}
	r.chosen == null
}
