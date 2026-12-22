package ifp.build

# Decision point ifp/build/allow (api/opa-policy.md, section 8).
#
# Asked by projection-builder before it starts a build: may this build be made (scope,
# region, time pair, caps)?
#
# The package document holds exactly two rules, allow and deny; everything else is a function
# of the input. queue_cap_reached, no_free_slot and row_cap_exceeded are the words the registry
# stores (data-model.md, 5.1). Reads input and data.ifp only (and the clock, for "known_at is
# not in the future").

default allow := false

allow if {
	input_valid(input)
	count(deny) == 0
}

# ---------------------------------------------------------------- the shape of the input

deny contains "input_invalid" if not input_valid(input)

# A request without any input. (A function called with an undefined argument is undefined,
# and so is its negation: the line above does not fire then.)
deny contains "input_invalid" if not input

input_valid(inp) if {
	keys_are(inp, {"cell", "region", "caller", "request", "spec", "state"})
	keys_are(inp.request, {"request_id", "kind", "projection", "wall_scope", "time_mode", "as_of", "known_at", "requested_by"})
	keys_are(inp.spec, {"row_cap"})
	keys_are(inp.state, {"free_slots", "requested_today"})
	{"eu": "EU", "us": "US"}[inp.cell] == inp.region
	regex.match(`^req_[0-9a-f]{32}$`, inp.request.request_id)
	inp.request.kind in {"standing", "requested"}
	is_string(inp.request.projection)
	is_string(inp.request.wall_scope)
	inp.request.time_mode in {"latest", "fixed"}
	is_string(inp.request.requested_by)
	whole_number(inp.spec.row_cap)
	whole_number(inp.state.free_slots)
	whole_number(inp.state.requested_today)
}

keys_are(obj, keys) if {
	is_object(obj)
	{k | some k, _ in obj} == keys
}

whole_number(x) if {
	is_number(x)
	x == round(x)
	x >= 0
}

# ---------------------------------------------------------------- facts, as functions of the input

scope(inp) := data.ifp.wall_scopes[inp.request.wall_scope]

# The agents whose contract has this projection (the standing-build list names agents).
agents_of_projection(inp) := {c.caller.agent |
	some c in data.ifp.contracts
	c.caller.kind == "agent"
	c.projection == inp.request.projection
}

# ---------------------------------------------------------------- the checks of 8.3

deny contains "caller_not_allowed" if input.caller != "projection-builder"

deny contains "unknown_scope" if not scope_holds(input)

scope_holds(inp) if {
	s := scope(inp)
	s.cell == inp.cell
	s.region == inp.region
	s.all_walls == false
}

deny contains "unknown_projection" if count(agents_of_projection(input)) == 0

deny contains "not_a_standing_build" if {
	input.request.kind == "standing"
	not standing_holds(input)
}

standing_holds(inp) if {
	inp.request.time_mode == "latest"
	is_null(inp.request.as_of)
	is_null(inp.request.known_at)
	startswith(inp.request.requested_by, "service:")
	some pair in data.ifp.standing_builds
	pair.agent in agents_of_projection(inp)
	pair.scope == scope(inp).slug
}

deny contains "time_pair_not_allowed" if {
	input.request.kind == "requested"
	not requested_time_pair_holds(input)
}

requested_time_pair_holds(inp) if {
	inp.request.time_mode == "fixed"
	startswith(inp.request.requested_by, "person:")
	is_string(inp.request.as_of)
	is_string(inp.request.known_at)
	known_at_ns := time.parse_rfc3339_ns(inp.request.known_at)
	as_of_ns := time.parse_ns("2006-01-02", inp.request.as_of)
	known_at_ns <= time.now_ns()

	# The date of as_of is not after the (UTC) date of known_at.
	as_of_ns <= known_at_ns
}

deny contains "queue_cap_reached" if {
	input.request.kind == "requested"
	not input.state.requested_today < data.ifp.caps.requested_builds_per_person_per_day
}

# One idle slot is always left for a standing rebuild or a rollback.
deny contains "no_free_slot" if not free_slot_holds(input)

free_slot_holds(inp) if {
	inp.request.kind == "standing"
	inp.state.free_slots >= 1
}

free_slot_holds(inp) if {
	inp.request.kind == "requested"
	inp.state.free_slots >= 2
}

deny contains "row_cap_exceeded" if not input.spec.row_cap <= data.ifp.caps.build_row_cap
