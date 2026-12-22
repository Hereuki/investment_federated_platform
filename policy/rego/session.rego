package ifp.session

# Decision point ifp/session/allow (api/opa-policy.md, section 5).
# allow is true only when deny is empty. Reads input and data.ifp only.

default allow := false

allow if count(deny) == 0

scope := data.ifp.wall_scopes[input.requested.wall_scope]

kind := input.kind

ents := object.get(input, "entitlements", {})

person_roles := {r | some r in object.get(ents, "roles", [])}

person_regions := {r | some r in object.get(ents, "regions", [])}

person_walls := {w | some w in object.get(ents, "walls", [])}

scope_walls := {w | some w in object.get(scope, "walls", [])}

scope_all_walls if object.get(scope, "all_walls", false) == true

purpose := data.ifp.purposes[input.requested.purpose]

deny contains "unknown_scope" if not data.ifp.wall_scopes[input.requested.wall_scope]

deny contains "scope_other_cell" if {
	scope
	not scope_in_cell
}

scope_in_cell if {
	scope.cell == input.cell
	scope.region == input.region
}

deny contains "purpose_mismatch" if not purpose_fits

purpose_fits if {
	purpose.agent == input.requested.agent
	kind == "agent"
}

purpose_fits if {
	kind != "agent"
	purpose.session_kind == kind
}

person_kinds := {"agent", "steward", "xregion"}

deny contains "region_not_entitled" if {
	kind in person_kinds
	not person_region_ok
}

person_region_ok if {
	input.subject.type == "person"
	scope.region in person_regions
}

walled_kinds := {"agent", "xregion"}

deny contains "wall_not_entitled" if {
	kind in walled_kinds
	not walls_within
}

walls_within if {
	scope
	count(scope_walls - person_walls) == 0
}

deny contains "all_walls_not_permitted" if {
	kind in walled_kinds
	scope_all_walls
}

deny contains "caller_not_allowed" if {
	kind == "agent"
	input.caller != "ask-service"
}

deny contains "role_agent_not_allowed" if {
	kind == "agent"
	not role_allows_agent
}

role_allows_agent if {
	some role in person_roles
	input.requested.agent in data.ifp.role_agents[role].agents
}

deny contains "contract_mismatch" if {
	kind == "agent"
	not agent_contract_fits
}

agent_contract_fits if {
	contract := data.ifp.contracts[input.requested.contract]
	contract.caller.kind == "agent"
	contract.caller.agent == input.requested.agent
	contract.purpose == input.requested.purpose
}

deny contains "no_agent_for_scope" if {
	kind == "agent"
	not standing_pair
}

standing_pair if {
	some pair in data.ifp.standing_builds
	pair.agent == input.requested.agent
	pair.scope == scope.slug
}

# ---- steward

deny contains "caller_not_allowed" if {
	kind == "steward"
	input.caller != "oversight-service"
}

deny contains "steward_role_required" if {
	kind == "steward"
	not steward_role_ok
}

steward_role_ok if {
	some role in person_roles
	data.ifp.role_agents[role].steward == true
	purpose.role in person_roles
}

deny contains "all_walls_not_permitted" if {
	kind == "steward"
	input.requested.all_walls != true
	scope.slug != "public"
}

deny contains "all_walls_not_permitted" if {
	kind == "steward"
	input.requested.all_walls == true
	not all_walls_basis_ok
}

all_walls_basis_ok if {
	scope_all_walls
	input.requested.all_walls_basis == "compliance_role"
	some role in person_roles
	data.ifp.role_agents[role].all_walls == true
	(time.now_ns() / 1000000000) - input.subject.auth_time <= 1800
}

all_walls_basis_ok if {
	scope_all_walls
	input.requested.all_walls_basis == "approval"
	input.approval.kind == "all_walls_session"
	input.approval.status == "approved"
	input.approval.requested_by == input.subject.id
	input.approval.decided_by != input.subject.id
	time.parse_rfc3339_ns(input.approval.valid_until) > time.now_ns()
}

# ---- system

deny contains "caller_not_allowed" if {
	kind == "system"
	not system_caller_ok
}

system_caller_ok if {
	input.subject.type == "system"
	input.caller == concat("", ["sys-", input.subject.id])
}

deny contains "system_scope_not_public" if {
	kind == "system"
	scope.slug != "public"
}

deny contains "contract_mismatch" if {
	kind == "system"
	not system_contract_fits
}

system_contract_fits if {
	contract := data.ifp.contracts[input.requested.contract]
	contract.caller.kind == "system"
	contract.caller.system == input.subject.id
}

# ---- build_test

deny contains "caller_not_allowed" if {
	kind == "build_test"
	not build_test_ok
}

build_test_ok if {
	input.caller == "projection-builder"
	input.subject.type == "service"
	not scope_all_walls
}

# ---- xregion

deny contains "caller_not_allowed" if {
	kind == "xregion"
	not xregion_ok
}

xregion_ok if {
	input.caller == "xregion-broker"
	input.requested.aggregate_only == true
}

# An unknown kind is never allowed.
deny contains "unknown_kind" if not kind in {"agent", "steward", "system", "build_test", "xregion"}
