package ifp.query

# Decision point ifp/query/allow (api/opa-policy.md, section 6).
#
# Asked by every query API instance (query-api, steward-query, systems-query, xregion-query)
# once per request, after the build is found and before any data is read.
#
# allow is true only when deny is empty. deny is a set of reason codes for the audit trail.
# Reads input and data.ifp only.

default allow := false

allow if count(deny) == 0

# ---------------------------------------------------------------- the shape of the input

top_keys := {"cell", "region", "instance", "caller", "session", "request", "build"}

session_keys := {
	"sid", "kind", "sub_type", "roles", "agent", "projection", "contract", "holder",
	"wall_scope", "walls", "all_walls", "region", "purpose", "tp", "flags",
}

request_keys := {"contract", "operation", "kind", "surface", "all_walls"}

build_keys := {"build_id", "projection", "wall_scope", "region", "status", "time_mode", "as_of", "known_at"}

request_kinds := {"template", "platform", "aggregate", "other_region", "steward_sparql", "restriction_list", "restriction_check"}

region_of_cell := {"eu": "EU", "us": "US"}

deny contains "input_invalid" if not input_valid

input_valid if {
	is_object(input)
	object_with_keys(input, top_keys)
	object_with_keys(input.session, session_keys)
	object_with_keys(input.request, request_keys)
	region_of_cell[input.cell] == input.region
	is_string(input.instance)
	is_string(input.caller)
	is_string(input.session.kind)
	is_array(input.session.walls)
	every w in input.session.walls {
		is_string(w)
	}
	is_boolean(input.session.all_walls)
	is_object(input.session.tp)
	is_object(input.session.flags)
	is_string(input.request.contract)
	is_string(input.request.operation)
	input.request.kind in request_kinds
	input.request.surface in {"rest", "mcp"}
	is_boolean(input.request.all_walls)
	build_valid
}

build_valid if is_null(input.build)

build_valid if object_with_keys(input.build, build_keys)

object_with_keys(obj, keys) if {
	is_object(obj)
	{k | some k, _ in obj} == keys
}

# ---------------------------------------------------------------- facts used below

session := object.get(input, "session", {})

req := object.get(input, "request", {})

flags := object.get(session, "flags", {})

tp := object.get(session, "tp", {})

kind_of_instance := {
	"query-api": "agent",
	"steward-query": "steward",
	"systems-query": "system",
	"xregion-query": "xregion",
}

steward_mode if input.instance == "steward-query"

scope := data.ifp.wall_scopes[session.wall_scope]

contract := data.ifp.contracts[session.contract]

# ---------------------------------------------------------------- instance and session kind

deny contains "instance_kind_mismatch" if not kind_of_instance[input.instance] == session.kind

# Which request kinds an instance serves. steward-query and xregion-query are held to their
# kinds by the checks steward_session_required and aggregate_only below.
kinds_of_instance := {
	"query-api": {"template", "platform", "other_region", "restriction_check"},
	"systems-query": {"template", "platform"},
}

deny contains "instance_kind_mismatch" if {
	kinds_of_instance[input.instance]
	not req.kind in kinds_of_instance[input.instance]
}

deny contains "instance_kind_mismatch" if {
	req.kind == "restriction_check"
	not restriction_check_caller
}

restriction_check_caller if {
	input.instance == "query-api"
	input.caller == "ask-service"
}

deny contains "instance_kind_mismatch" if {
	req.kind == "other_region"
	input.instance != "query-api"
}

deny contains "instance_kind_mismatch" if {
	req.kind == "restriction_list"
	input.instance != "steward-query"
}

# ---------------------------------------------------------------- who is calling

deny contains "caller_not_holder" if {
	input.instance in {"query-api", "systems-query"}
	not caller_is_holder
	not ask_service_exception
}

caller_is_holder if {
	is_string(session.holder)
	input.caller == session.holder
}

ask_service_exception if {
	input.instance == "query-api"
	input.caller == "ask-service"
	req.operation == "request_build"
	req.kind == "platform"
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

# ---------------------------------------------------------------- the session's scope

deny contains "scope_mismatch" if not scope_holds

scope_holds if {
	session.region == input.region
	scope.cell == input.cell
	scope.region == input.region
	session_walls_hold
}

# An ordinary scope: the token's walls are exactly the scope's walls.
session_walls_hold if {
	scope.all_walls == false
	session.all_walls == false
	{w | some w in session.walls} == {w | some w in scope.walls}
}

# The all-walls scope: walls [] and all_walls true (tokens.md, 3.2, rule 5), steward only.
session_walls_hold if {
	scope.all_walls == true
	session.all_walls == true
	session.kind == "steward"
	session.walls == []
}

# ---------------------------------------------------------------- contract and operation

deny contains "contract_mismatch" if {
	not steward_mode
	not contract_holds
}

contract_holds if {
	req.contract == session.contract
	contract.projection == session.projection
	purpose_holds
}

# The session's purpose is the contract's. A cross-region session carries the purpose of its
# kind (api/session-service.md, 5.7), not the contract's.
purpose_holds if {
	session.kind != "xregion"
	contract.purpose == session.purpose
}

purpose_holds if {
	session.kind == "xregion"
	data.ifp.purposes[session.purpose].session_kind == "xregion"
}

deny contains "operation_not_in_contract" if {
	not steward_mode
	not operation_holds
}

deny contains "operation_not_in_contract" if {
	steward_mode
	req.kind == "restriction_list"
	req.operation != "restriction_list"
}

operation_holds if {
	req.kind in {"template", "aggregate", "other_region"}
	req.operation in contract.operations
}

operation_holds if {
	req.kind == "platform"
	req.operation in contract.platform_operations
}

operation_holds if {
	req.kind in {"restriction_check", "restriction_list"}
	req.operation == req.kind
}

# ---------------------------------------------------------------- the build

build_reading_operations := {"semantic_search", "series_at", "latest_value"}

build_needed if req.kind in {"template", "aggregate"}

build_needed if {
	req.kind == "platform"
	req.operation in build_reading_operations
}

deny contains "build_required" if {
	build_needed
	not is_object(input.build)
}

deny contains "build_required" if {
	req.kind == "other_region"
	not is_null(input.build)
}

deny contains "build_mismatch" if {
	is_object(input.build)
	not build_holds
}

build_holds if {
	input.build.projection == session.projection
	input.build.wall_scope == session.wall_scope
	input.build.region == session.region
	input.build.status == "live"
	input.build.time_mode == tp.mode
	build_time_pair_holds
}

build_time_pair_holds if tp.mode == "latest"

build_time_pair_holds if {
	tp.mode == "fixed"
	input.build.as_of == tp.as_of
	input.build.known_at == tp.known_at
}

deny contains "live_needs_latest" if {
	req.operation == "latest_value"
	not tp.mode == "latest"
}

# ---------------------------------------------------------------- instance-specific rules

deny contains "aggregate_only" if {
	input.instance == "xregion-query"
	not aggregate_request
}

aggregate_request if {
	flags.aggregate_only == true
	req.kind == "aggregate"
}

deny contains "steward_session_required" if {
	steward_mode
	session.kind == "steward"
	not steward_request
}

steward_request if {
	flags.steward == true
	req.kind in {"steward_sparql", "restriction_list"}
}

# The all-walls endpoint: only steward-query, only for an approved all-walls session.
deny contains "all_walls_not_approved" if {
	req.all_walls != false
	not all_walls_request_holds
}

all_walls_request_holds if {
	req.all_walls == true
	steward_mode
	session.all_walls == true
	flags.all_walls_basis in {"approval", "compliance_role"}
}

# The restriction list names restricted entities: the compliance function only.
deny contains "oversight_session_required" if {
	req.kind == "restriction_list"
	not oversight_session
}

oversight_session if flags.oversight == true
