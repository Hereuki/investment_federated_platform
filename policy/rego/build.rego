package ifp.build

# Decision point ifp/build/allow (api/opa-policy.md, section 8).

default allow := false

allow if count(deny) == 0

req := object.get(input, "request", {})

scope := data.ifp.wall_scopes[req.wall_scope]

caps := data.ifp.caps

deny contains "unknown_scope" if not scope_ok

scope_ok if {
	scope.cell == input.cell
	scope.region == input.region
	object.get(scope, "all_walls", false) != true
}

deny contains "unknown_projection" if not projection_ok

projection_ok if {
	some contract in data.ifp.contracts
	contract.caller.kind == "agent"
	contract.projection == req.projection
}

deny contains "not_a_standing_build" if {
	req.kind == "standing"
	not standing_ok
}

standing_ok if {
	req.time_mode == "latest"
	some pair in data.ifp.standing_builds
	pair.agent == req.projection
	pair.scope == scope.slug
	startswith(req.requested_by, "service:")
}

deny contains "time_pair_not_allowed" if {
	req.kind == "requested"
	not requested_ok
}

requested_ok if {
	req.time_mode == "fixed"
	known := time.parse_rfc3339_ns(req.known_at)
	known <= time.now_ns()
	as_of := time.parse_ns("2006-01-02", req.as_of)
	as_of <= known
	startswith(req.requested_by, "person:")
}

deny contains "queue_cap_reached" if {
	req.kind == "requested"
	not input.state.requested_today < caps.requested_builds_per_person_per_day
}

deny contains "no_free_slot" if {
	req.kind == "standing"
	not input.state.free_slots >= 1
}

deny contains "no_free_slot" if {
	req.kind == "requested"
	not input.state.free_slots >= 2
}

deny contains "row_cap_exceeded" if not input.spec.row_cap <= caps.build_row_cap

deny contains "unknown_kind" if not req.kind in {"standing", "requested"}
