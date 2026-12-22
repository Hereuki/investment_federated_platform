package ifp.session

# Decision point ifp/session/allow (api/opa-policy.md, section 5).
#
# Asked by session-service before it signs any session token. The second, separately written
# check behind the session service's own code (fix D3): "scope within entitlements" and "this
# role may use this agent for this purpose in this region".
#
# The package document holds exactly two rules, allow and deny: a caller asks for
# POST /v1/data/ifp/session and gets {"allow": ..., "deny": [...]}. Everything else is a
# function of the input, so that it never shows in the answer. deny is a set of reason codes for
# the audit trail; no program decides on it. Reads input and data.ifp only (and the clock, for
# the two time checks of the all-walls steward session).

default allow := false

allow if {
	input_valid(input)
	count(deny) == 0
}

# ---------------------------------------------------------------- the shape of the input
#
# Every field of 5.1 must be there, with its type; a field that 5.1 does not name is refused
# (POL-02). A refusal of the shape is "input_invalid"; the checks below that need a missing
# field fail as well, so a bad input is never allowed.

deny contains "input_invalid" if not input_valid(input)

# A request without any input. (A function called with an undefined argument is undefined,
# and so is its negation: the line above does not fire then.)
deny contains "input_invalid" if not input

input_valid(inp) if {
	keys_are(inp, {"cell", "region", "caller", "kind", "subject", "entitlements", "requested", "approval"})
	keys_are(inp.subject, {"type", "id", "auth_time"})
	keys_are(inp.entitlements, {"roles", "regions", "mandates", "restricted_lists", "walls"})
	keys_are(inp.requested, {"wall_scope", "agent", "contract", "purpose", "all_walls", "all_walls_basis", "aggregate_only"})
	{"eu": "EU", "us": "US"}[inp.cell] == inp.region
	is_string(inp.caller)
	inp.kind in {"agent", "steward", "system", "build_test", "xregion"}
	inp.subject.type in {"person", "system", "service"}
	is_string(inp.subject.id)
	null_or_number(inp.subject.auth_time)
	every _, list in inp.entitlements {
		string_list(list)
	}
	is_string(inp.requested.wall_scope)
	null_or_string(inp.requested.agent)
	is_string(inp.requested.contract)
	is_string(inp.requested.purpose)
	is_boolean(inp.requested.all_walls)
	inp.requested.all_walls_basis in {null, "approval", "compliance_role"}
	is_boolean(inp.requested.aggregate_only)
	approval_valid(inp.approval)
}

keys_are(obj, keys) if {
	is_object(obj)
	{k | some k, _ in obj} == keys
}

string_list(xs) if {
	is_array(xs)
	every x in xs {
		is_string(x)
	}
}

null_or_string(x) if is_null(x)

null_or_string(x) if is_string(x)

null_or_number(x) if is_null(x)

null_or_number(x) if is_number(x)

approval_valid(a) if is_null(a)

approval_valid(a) if keys_are(a, {"approval_id", "kind", "status", "requested_by", "decided_by", "valid_until"})

# ---------------------------------------------------------------- facts, as functions of the input

scope(inp) := data.ifp.wall_scopes[inp.requested.wall_scope]

purpose(inp) := data.ifp.purposes[inp.requested.purpose]

held(inp, key) := {x | some x in inp.entitlements[key]}

# "Scope within entitlements" (fix D3): the scope is registered and every wall of it is among
# the person's walls. Written on its own so that a test can compare it with an independent
# set-inclusion check (POL-06, POL-07, POL-18).
scope_within_entitlements(inp) if {
	is_string(inp.requested.wall_scope)
	s := scope(inp)
	person_walls := held(inp, "walls")
	every wall in s.walls {
		wall in person_walls
	}
}

all_walls_asked(inp) if scope(inp).all_walls == true

all_walls_asked(inp) if inp.requested.all_walls != false

# ---------------------------------------------------------------- every kind

deny contains "unknown_scope" if not scope(input)

deny contains "scope_other_cell" if {
	s := scope(input)
	not in_this_cell(input, s)
}

in_this_cell(inp, s) if {
	s.cell == inp.cell
	s.region == inp.region
}

deny contains "purpose_mismatch" if not purpose_fits(input)

purpose_fits(inp) if {
	inp.kind == "agent"
	purpose(inp).agent == inp.requested.agent
}

purpose_fits(inp) if {
	inp.kind in {"steward", "system", "build_test", "xregion"}
	purpose(inp).session_kind == inp.kind
}

# ---------------------------------------------------------------- person sessions

deny contains "region_not_entitled" if {
	input.kind in {"agent", "steward", "xregion"}
	not person_in_scope_region(input)
}

person_in_scope_region(inp) if {
	inp.subject.type == "person"
	scope(inp).region in held(inp, "regions")
}

deny contains "wall_not_entitled" if {
	input.kind in {"agent", "xregion"}
	not scope_within_entitlements(input)
}

deny contains "all_walls_not_permitted" if {
	input.kind in {"agent", "xregion"}
	all_walls_asked(input)
}

# ---------------------------------------------------------------- kind agent (and xregion)

deny contains "caller_not_allowed" if {
	input.kind == "agent"
	input.caller != "ask-service"
}

# The agent must be one of the person's roles' agents and have a standing build for the scope.
# For kind xregion as well: session-service applies the same entitlement rules there
# (api/session-service.md, 5.7).
deny contains "role_agent_not_allowed" if {
	input.kind in {"agent", "xregion"}
	not role_allows_agent(input)
}

role_allows_agent(inp) if {
	some role in held(inp, "roles")
	inp.requested.agent in data.ifp.role_agents[role].agents
}

deny contains "contract_mismatch" if {
	input.kind == "agent"
	not agent_contract_fits(input)
}

agent_contract_fits(inp) if {
	contract := data.ifp.contracts[inp.requested.contract]
	contract.caller.kind == "agent"
	contract.caller.agent == inp.requested.agent
	contract.purpose == inp.requested.purpose
}

deny contains "no_agent_for_scope" if {
	input.kind in {"agent", "xregion"}
	not standing_pair(input)
}

standing_pair(inp) if {
	some pair in data.ifp.standing_builds
	pair.agent == inp.requested.agent
	pair.scope == scope(inp).slug
}

# ---------------------------------------------------------------- kind steward

deny contains "caller_not_allowed" if {
	input.kind == "steward"
	input.caller != "oversight-service"
}

deny contains "steward_role_required" if {
	input.kind == "steward"
	not steward_role_held(input)
}

steward_role_held(inp) if {
	roles := held(inp, "roles")
	some role in roles
	data.ifp.role_agents[role].steward == true
	purpose(inp).role in roles
}

# Not all walls: the cell's public scope only.
deny contains "all_walls_not_permitted" if {
	input.kind == "steward"
	input.requested.all_walls == false
	scope(input).slug != "public"
}

# All walls: the cell's all-walls scope, on one of the two bases.
deny contains "all_walls_not_permitted" if {
	input.kind == "steward"
	input.requested.all_walls != false
	not all_walls_basis_holds(input)
}

all_walls_basis_holds(inp) if {
	inp.requested.all_walls == true
	scope(inp).all_walls == true
	inp.requested.all_walls_basis == "compliance_role"
	some role in held(inp, "roles")
	data.ifp.role_agents[role].all_walls == true
	is_number(inp.subject.auth_time)
	now := time.now_ns() / 1000000000
	now - inp.subject.auth_time <= 1800
	inp.subject.auth_time <= now + 5
}

all_walls_basis_holds(inp) if {
	inp.requested.all_walls == true
	scope(inp).all_walls == true
	inp.requested.all_walls_basis == "approval"
	inp.approval.kind == "all_walls_session"
	inp.approval.status == "approved"
	is_string(inp.subject.id)
	inp.approval.requested_by == inp.subject.id
	is_string(inp.approval.decided_by)
	inp.approval.decided_by != inp.subject.id
	time.parse_rfc3339_ns(inp.approval.valid_until) > time.now_ns()
}

# ---------------------------------------------------------------- kind system

deny contains "caller_not_allowed" if {
	input.kind == "system"
	not system_caller_holds(input)
}

system_caller_holds(inp) if {
	inp.subject.type == "system"
	is_string(inp.subject.id)
	inp.caller == concat("", ["sys-", inp.subject.id])
}

# A registered system never gets a walled scope (fix G1).
deny contains "system_scope_not_public" if {
	input.kind == "system"
	scope(input).slug != "public"
}

deny contains "contract_mismatch" if {
	input.kind == "system"
	not system_contract_fits(input)
}

system_contract_fits(inp) if {
	contract := data.ifp.contracts[inp.requested.contract]
	contract.caller.kind == "system"
	contract.caller.system == inp.subject.id
	contract.purpose == inp.requested.purpose
}

# ---------------------------------------------------------------- kind build_test

deny contains "caller_not_allowed" if {
	input.kind == "build_test"
	not build_test_caller_holds(input)
}

build_test_caller_holds(inp) if {
	inp.caller == "projection-builder"
	inp.subject.type == "service"
	not all_walls_asked(inp)
}

# ---------------------------------------------------------------- kind xregion

deny contains "caller_not_allowed" if {
	input.kind == "xregion"
	not xregion_caller_holds(input)
}

xregion_caller_holds(inp) if {
	inp.caller == "xregion-broker"
	inp.requested.aggregate_only == true
}
