package ifp.query

# Decision point ifp/query/allow (api/opa-policy.md, section 6).

default allow := false

allow if count(deny) == 0

s := object.get(input, "session", {})

req := object.get(input, "request", {})

kind_of_instance := {"query-api": "agent", "steward-query": "steward", "systems-query": "system", "xregion-query": "xregion"}

steward_mode if input.instance == "steward-query"

deny contains "instance_kind_mismatch" if kind_of_instance[input.instance] != s.kind

deny contains "instance_kind_mismatch" if not kind_of_instance[input.instance]

holder_instances := {"query-api", "systems-query"}

deny contains "caller_not_holder" if {
	input.instance in holder_instances
	input.caller != s.holder
	not ask_service_exception
}

ask_service_exception if {
	input.instance == "query-api"
	input.caller == "ask-service"
	req.operation == "request_build"
}

ask_service_exception if {
	input.instance == "query-api"
	input.caller == "ask-service"
	req.kind == "restriction_check"
}

deny contains "caller_not_holder" if {
	input.instance == "steward-query"
	input.caller != "oversight-service"
}

deny contains "caller_not_holder" if {
	input.instance == "xregion-query"
	input.caller != "xregion-broker"
}

scope := data.ifp.wall_scopes[s.wall_scope]

deny contains "scope_mismatch" if not scope_ok

scope_ok if {
	s.region == input.region
	scope.cell == input.cell
	{w | some w in s.walls} == {w | some w in object.get(scope, "walls", [])}
}

contract := data.ifp.contracts[s.contract]

deny contains "contract_mismatch" if {
	not steward_mode
	not contract_ok
}

contract_ok if {
	req.contract == s.contract
	contract.projection == s.projection
	contract.purpose == s.purpose
}

template_kinds := {"template", "aggregate", "other_region"}

deny contains "operation_not_in_contract" if not operation_ok

operation_ok if {
	req.kind in template_kinds
	req.operation in contract.operations
}

operation_ok if {
	req.kind == "platform"
	req.operation in contract.platform_operations
}

operation_ok if {
	req.kind in {"restriction_check", "restriction_list"}
	req.operation == req.kind
}

operation_ok if {
	steward_mode
	req.kind == "steward_sparql"
}

deny contains "instance_kind_mismatch" if {
	req.kind == "restriction_check"
	not ask_service_exception
}

deny contains "instance_kind_mismatch" if {
	req.kind == "other_region"
	input.instance != "query-api"
}

deny contains "instance_kind_mismatch" if {
	req.kind == "restriction_list"
	input.instance != "steward-query"
}

needs_build if req.kind in {"template", "aggregate"}

needs_build if {
	req.kind == "platform"
	req.operation in {"semantic_search", "series_at", "latest_value"}
}

deny contains "build_required" if {
	needs_build
	not is_object(input.build)
}

deny contains "build_required" if {
	req.kind == "other_region"
	input.build != null
}

deny contains "build_mismatch" if {
	is_object(input.build)
	not build_ok
}

build_ok if {
	b := input.build
	b.projection == s.projection
	b.wall_scope == s.wall_scope
	b.region == s.region
	b.status == "live"
	b.time_mode == s.tp.mode
	time_ok(b)
}

time_ok(_) if s.tp.mode == "latest"

time_ok(b) if {
	s.tp.mode == "fixed"
	b.as_of == s.tp.as_of
	b.known_at == s.tp.known_at
}

deny contains "live_needs_latest" if {
	req.operation == "latest_value"
	s.tp.mode != "latest"
}

deny contains "aggregate_only" if {
	input.instance == "xregion-query"
	not xregion_ok
}

xregion_ok if {
	s.flags.aggregate_only == true
	req.kind == "aggregate"
}

deny contains "steward_session_required" if {
	steward_mode
	not steward_ok
}

steward_ok if {
	s.flags.steward == true
	req.kind in {"steward_sparql", "restriction_list"}
}

deny contains "all_walls_not_approved" if {
	steward_mode
	req.all_walls == true
	not all_walls_ok
}

all_walls_ok if {
	s.all_walls == true
	s.flags.all_walls_basis != null
}

deny contains "oversight_session_required" if {
	req.kind == "restriction_list"
	s.flags.oversight != true
}
