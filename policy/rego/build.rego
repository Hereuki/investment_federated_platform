package ifp.build

# Decision point ifp/build/allow (api/opa-policy.md, section 8).
#
# Asked by projection-builder before it starts a build: may this build be made (scope,
# region, time pair, caps)?
#
# allow is true only when deny is empty. deny is a set of reason codes; queue_cap_reached,
# no_free_slot and row_cap_exceeded are the words the registry stores (data-model.md, 5.1).
# Reads input and data.ifp only (and the clock, for "known_at is not in the future").

default allow := false

allow if count(deny) == 0

# ---------------------------------------------------------------- the shape of the input

top_keys := {"cell", "region", "caller", "request", "spec", "state"}

request_keys := {"request_id", "kind", "projection", "wall_scope", "time_mode", "as_of", "known_at", "requested_by"}

region_of_cell := {"eu": "EU", "us": "US"}

deny contains "input_invalid" if not input_valid

input_valid if {
	is_object(input)
	object_with_keys(input, top_keys)
	object_with_keys(input.request, request_keys)
	object_with_keys(input.spec, {"row_cap"})
	object_with_keys(input.state, {"free_slots", "requested_today"})
	region_of_cell[input.cell] == input.region
	regex.match(`^req_[0-9a-f]{32}$`, input.request.request_id)
	input.request.kind in {"standing", "requested"}
	is_string(input.request.projection)
	is_string(input.request.wall_scope)
	input.request.time_mode in {"latest", "fixed"}
	is_string(input.request.requested_by)
	whole_number(input.spec.row_cap)
	whole_number(input.state.free_slots)
	whole_number(input.state.requested_today)
}

object_with_keys(obj, keys) if {
	is_object(obj)
	{k | some k, _ in obj} == keys
}

whole_number(x) if {
	is_number(x)
	x == round(x)
	x >= 0
}

# ---------------------------------------------------------------- facts used below

req := object.get(input, "request", {})

caps := data.ifp.caps

scope := data.ifp.wall_scopes[req.wall_scope]

# The agent whose contract has this projection (the standing-build list names agents).
agent_of_projection contains contract.caller.agent if {
	some contract in data.ifp.contracts
	contract.caller.kind == "agent"
	contract.projection == req.projection
}

# ---------------------------------------------------------------- the checks of 8.3

deny contains "caller_not_allowed" if input.caller != "projection-builder"

deny contains "unknown_scope" if not scope_holds

scope_holds if {
	scope.cell == input.cell
	scope.region == input.region
	scope.all_walls == false
}

deny contains "unknown_projection" if count(agent_of_projection) == 0

deny contains "not_a_standing_build" if {
	req.kind == "standing"
	not standing_holds
}

standing_holds if {
	req.time_mode == "latest"
	is_null(req.as_of)
	is_null(req.known_at)
	some pair in data.ifp.standing_builds
	pair.agent in agent_of_projection
	pair.scope == scope.slug
	startswith(req.requested_by, "service:")
}

deny contains "time_pair_not_allowed" if {
	req.kind == "requested"
	not requested_time_pair_holds
}

requested_time_pair_holds if {
	req.time_mode == "fixed"
	is_string(req.as_of)
	is_string(req.known_at)
	known_at_ns := time.parse_rfc3339_ns(req.known_at)
	as_of_ns := time.parse_ns("2006-01-02", req.as_of)
	known_at_ns <= time.now_ns()
	as_of_ns <= known_at_ns
	startswith(req.requested_by, "person:")
}

deny contains "queue_cap_reached" if {
	req.kind == "requested"
	not input.state.requested_today < caps.requested_builds_per_person_per_day
}

deny contains "no_free_slot" if not free_slot_holds

# One idle slot is always left for a standing rebuild or a rollback.
free_slot_holds if {
	req.kind == "standing"
	input.state.free_slots >= 1
}

free_slot_holds if {
	req.kind == "requested"
	input.state.free_slots >= 2
}

deny contains "row_cap_exceeded" if not input.spec.row_cap <= caps.build_row_cap
