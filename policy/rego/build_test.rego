package ifp.build_test

standing := {
	"cell": "eu", "region": "EU", "caller": "projection-builder",
	"request": {"request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918", "kind": "standing",
	            "projection": "risk", "wall_scope": "eu-m001", "time_mode": "latest",
	            "as_of": null, "known_at": null, "requested_by": "service:first-builds"},
	"spec": {"row_cap": 20000},
	"state": {"free_slots": 10, "requested_today": 0},
}

test_standing_risk_m001_allowed if {
	data.ifp.build.allow with input as standing
}

test_pair_without_standing_build_refused if {
	i := object.union(standing, {"request": object.union(standing.request, {"wall_scope": "eu-public"})})
	data.ifp.build.deny == {"not_a_standing_build"} with input as i
}

test_no_free_slot if {
	i := object.union(standing, {"state": {"free_slots": 0, "requested_today": 0}})
	data.ifp.build.deny == {"no_free_slot"} with input as i
}

test_empty_input_is_refused if {
	not data.ifp.build.allow with input as {}
}
