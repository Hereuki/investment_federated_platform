package ifp.session

# Decision point ifp/session/allow (api/opa-policy.md, section 5).
#
# Asked by session-service before it signs any session token. The second, separately written
# check behind the session service's own code (fix D3): "scope within entitlements" and "this
# role may use this agent for this purpose in this region".
#
# allow is true only when deny is empty. deny is a set of reason codes for the audit trail;
# no program decides on it. Reads input and data.ifp only (and the clock, for the two time
# checks of the all-walls steward session).

default allow := false

allow if count(deny) == 0

# ---------------------------------------------------------------- the shape of the input
#
# Every field of 5.1 must be there, with its type; a field that 5.1 does not name is refused
# (POL-02). A refusal of the shape is "input_invalid"; the checks below that need a missing
# field fail as well, so a bad input is never allowed.

top_keys := {"cell", "region", "caller", "kind", "subject", "entitlements", "requested", "approval"}

subject_keys := {"type", "id", "auth_time"}

entitlement_keys := {"roles", "regions", "mandates", "restricted_lists", "walls"}

requested_keys := {"wall_scope", "agent", "contract", "purpose", "all_walls", "all_walls_basis", "aggregate_only"}

approval_keys := {"approval_id", "kind", "status", "requested_by", "decided_by", "valid_until"}

region_of_cell := {"eu": "EU", "us": "US"}

kinds := {"agent", "steward", "system", "build_test", "xregion"}

subject_types := {"person", "system", "service"}

deny contains "input_invalid" if not input_valid

input_valid if {
	is_object(input)
	object_with_keys(input, top_keys)
	object_with_keys(input.subject, subject_keys)
	object_with_keys(input.entitlements, entitlement_keys)
	object_with_keys(input.requested, requested_keys)
	region_of_cell[input.cell] == input.region
	is_string(input.caller)
	input.kind in kinds
	input.subject.type in subject_types
	is_string(input.subject.id)
	auth_time_valid
	every key in entitlement_keys {
		string_list(input.entitlements[key])
	}
	is_string(input.requested.wall_scope)
	string_or_null(input.requested.agent)
	is_string(input.requested.contract)
	is_string(input.requested.purpose)
	is_boolean(input.requested.all_walls)
	input.requested.all_walls_basis in {null, "approval", "compliance_role"}
	is_boolean(input.requested.aggregate_only)
	approval_valid
}

object_with_keys(obj, keys) if {
	is_object(obj)
	{k | some k, _ in obj} == keys
}

string_list(xs) if {
	is_array(xs)
	every x in xs {
		is_string(x)
	}
}

string_or_null(x) if is_string(x)

string_or_null(x) if is_null(x)

auth_time_valid if is_null(input.subject.auth_time)

auth_time_valid if is_number(input.subject.auth_time)

approval_valid if is_null(input.approval)

approval_valid if object_with_keys(input.approval, approval_keys)

# ---------------------------------------------------------------- facts used below

kind := input.kind

requested := object.get(input, "requested", {})

ents := object.get(input, "entitlements", {})

person_roles := {r | some r in object.get(ents, "roles", [])}

person_regions := {r | some r in object.get(ents, "regions", [])}

person_walls := {w | some w in object.get(ents, "walls", [])}

scope := data.ifp.wall_scopes[requested.wall_scope]

scope_walls := {w | some w in scope.walls}

scope_is_all_walls if scope.all_walls == true

purpose := data.ifp.purposes[requested.purpose]

now_seconds := time.now_ns() / 1000000000

# "Scope within entitlements" (fix D3): the scope is registered and every wall of it is among
# the person's walls. Written on its own so that a test can compare it with an independent
# set-inclusion check (POL-06, POL-07, POL-18).
scope_within_entitlements if {
	is_string(requested.wall_scope)
	data.ifp.wall_scopes[requested.wall_scope]
	every wall in scope_walls {
		wall in person_walls
	}
}

# ---------------------------------------------------------------- every kind

deny contains "unknown_scope" if not data.ifp.wall_scopes[requested.wall_scope]

deny contains "scope_other_cell" if {
	scope
	not scope_in_this_cell
}

scope_in_this_cell if {
	scope.cell == input.cell
	scope.region == input.region
}

deny contains "purpose_mismatch" if not purpose_fits

purpose_fits if {
	kind == "agent"
	purpose.agent == requested.agent
}

purpose_fits if {
	kind != "agent"
	kind in kinds
	purpose.session_kind == kind
}

# ---------------------------------------------------------------- person sessions

deny contains "region_not_entitled" if {
	kind in {"agent", "steward", "xregion"}
	not person_in_scope_region
}

person_in_scope_region if {
	input.subject.type == "person"
	scope.region in person_regions
}

deny contains "wall_not_entitled" if {
	kind in {"agent", "xregion"}
	not scope_within_entitlements
}

deny contains "all_walls_not_permitted" if {
	kind in {"agent", "xregion"}
	all_walls_asked
}

all_walls_asked if scope_is_all_walls

all_walls_asked if requested.all_walls != false

# ---------------------------------------------------------------- kind agent

deny contains "caller_not_allowed" if {
	kind == "agent"
	input.caller != "ask-service"
}

# The agent must be one of the person's roles' agents and have a standing build for the scope.
# For kind xregion as well: session-service applies the same entitlement rules there
# (api/session-service.md, 5.7).
deny contains "role_agent_not_allowed" if {
	kind in {"agent", "xregion"}
	not role_allows_agent
}

role_allows_agent if {
	some role in person_roles
	requested.agent in data.ifp.role_agents[role].agents
}

deny contains "contract_mismatch" if {
	kind == "agent"
	not agent_contract_fits
}

agent_contract_fits if {
	contract := data.ifp.contracts[requested.contract]
	contract.caller.kind == "agent"
	contract.caller.agent == requested.agent
	contract.purpose == requested.purpose
}

deny contains "no_agent_for_scope" if {
	kind in {"agent", "xregion"}
	not standing_pair
}

standing_pair if {
	some pair in data.ifp.standing_builds
	pair.agent == requested.agent
	pair.scope == scope.slug
}

# ---------------------------------------------------------------- kind steward

deny contains "caller_not_allowed" if {
	kind == "steward"
	input.caller != "oversight-service"
}

deny contains "steward_role_required" if {
	kind == "steward"
	not steward_role_held
}

steward_role_held if {
	some role in person_roles
	data.ifp.role_agents[role].steward == true
	purpose.role in person_roles
}

# Not all walls: the cell's public scope only.
deny contains "all_walls_not_permitted" if {
	kind == "steward"
	requested.all_walls == false
	scope.slug != "public"
}

# All walls: the cell's all-walls scope, on one of the two bases.
deny contains "all_walls_not_permitted" if {
	kind == "steward"
	requested.all_walls != false
	not all_walls_basis_holds
}

all_walls_basis_holds if {
	requested.all_walls == true
	scope_is_all_walls
	requested.all_walls_basis == "compliance_role"
	some role in person_roles
	data.ifp.role_agents[role].all_walls == true
	is_number(input.subject.auth_time)
	now_seconds - input.subject.auth_time <= 1800
	input.subject.auth_time <= now_seconds + 5
}

all_walls_basis_holds if {
	requested.all_walls == true
	scope_is_all_walls
	requested.all_walls_basis == "approval"
	input.approval.kind == "all_walls_session"
	input.approval.status == "approved"
	is_string(input.subject.id)
	input.approval.requested_by == input.subject.id
	input.approval.decided_by != input.subject.id
	is_string(input.approval.decided_by)
	time.parse_rfc3339_ns(input.approval.valid_until) > time.now_ns()
}

# ---------------------------------------------------------------- kind system

deny contains "caller_not_allowed" if {
	kind == "system"
	not system_caller_holds
}

system_caller_holds if {
	input.subject.type == "system"
	is_string(input.subject.id)
	input.caller == concat("", ["sys-", input.subject.id])
}

# A registered system never gets a walled scope (fix G1).
deny contains "system_scope_not_public" if {
	kind == "system"
	scope.slug != "public"
}

deny contains "contract_mismatch" if {
	kind == "system"
	not system_contract_fits
}

system_contract_fits if {
	contract := data.ifp.contracts[requested.contract]
	contract.caller.kind == "system"
	contract.caller.system == input.subject.id
	contract.purpose == requested.purpose
}

# ---------------------------------------------------------------- kind build_test

deny contains "caller_not_allowed" if {
	kind == "build_test"
	not build_test_caller_holds
}

build_test_caller_holds if {
	input.caller == "projection-builder"
	input.subject.type == "service"
	not all_walls_asked
}

# ---------------------------------------------------------------- kind xregion

deny contains "caller_not_allowed" if {
	kind == "xregion"
	not xregion_caller_holds
}

xregion_caller_holds if {
	input.caller == "xregion-broker"
	requested.aggregate_only == true
}
