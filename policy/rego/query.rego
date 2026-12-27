package ifp.query

# Decision point ifp/query/allow (api/opa-policy.md, section 6).
#
# Asked by every query API instance (query-api, steward-query, systems-query, xregion-query)
# once per request, after the build is found and before any data is read.
#
# The package document holds exactly two rules, allow and deny; everything else is a function
# of the input, so that it never shows in the answer. deny is a set of reason codes for the
# audit trail. Reads input and data.ifp only.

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
	keys_are(inp, {"cell", "region", "instance", "caller", "session", "request", "build"})
	keys_are(inp.session, {
		"sid", "kind", "sub_type", "roles", "agent", "projection", "contract", "holder",
		"wall_scope", "walls", "all_walls", "region", "purpose", "tp", "flags",
	})
	request_keys_valid(inp.request)
	{"eu": "EU", "us": "US"}[inp.cell] == inp.region
	is_string(inp.instance)
	is_string(inp.caller)
	is_string(inp.session.kind)
	is_array(inp.session.walls)
	every w in inp.session.walls {
		is_string(w)
	}
	is_boolean(inp.session.all_walls)
	is_object(inp.session.tp)
	is_object(inp.session.flags)
	is_string(inp.request.contract)
	is_string(inp.request.operation)
	inp.request.kind in {"template", "platform", "aggregate", "other_region", "steward_cypher", "restriction_list", "restriction_check", "traversal", "algorithm", "plan"}
	inp.request.surface in {"rest", "mcp"}
	is_boolean(inp.request.all_walls)
	build_valid(inp.build)
}

# The request: its five fields; a traversal or algorithm also carries the two counts of
# api/opa-policy.md 6.1 (counted by the asking instance, this call not counted).
request_keys_valid(r) if keys_are(r, {"contract", "operation", "kind", "surface", "all_walls"})

request_keys_valid(r) if {
	keys_are(r, {"contract", "operation", "kind", "surface", "all_walls", "graph_calls_in_session", "algorithm_calls_by_person_last_hour"})
	r.kind in graph_kinds
	is_number(r.graph_calls_in_session)
	is_number(r.algorithm_calls_by_person_last_hour)
}

# The kinds of drawing 07 that run on a Neo4j slot only, with their own budget and limits.
graph_kinds := {"traversal", "algorithm"}

build_valid(b) if is_null(b)

build_valid(b) if keys_are(b, {"build_id", "projection", "wall_scope", "region", "status", "time_mode", "as_of", "known_at"})

keys_are(obj, keys) if {
	is_object(obj)
	{k | some k, _ in obj} == keys
}

# ---------------------------------------------------------------- facts, as functions of the input

kind_of_instance(instance) := {
	"query-api": "agent",
	"steward-query": "steward",
	"systems-query": "system",
	"xregion-query": "xregion",
}[instance]

# Which request kinds an instance serves. steward-query and xregion-query are held to their
# kinds by the checks steward_session_required and aggregate_only below.
kinds_of_instance(instance) := {
	"query-api": {"template", "platform", "other_region", "restriction_check", "traversal", "algorithm", "plan"},
	"systems-query": {"template", "platform", "traversal", "algorithm"},
}[instance]

steward_mode(inp) if inp.instance == "steward-query"

scope(inp) := data.ifp.wall_scopes[inp.session.wall_scope]

contract(inp) := data.ifp.contracts[inp.session.contract]

# ---------------------------------------------------------------- instance and session kind

deny contains "instance_kind_mismatch" if not instance_fits_kind(input)

# (A function call inside a negated comparison is evaluated outside the negation, so the
# comparison is wrapped in a function of its own.)
instance_fits_kind(inp) if kind_of_instance(inp.instance) == inp.session.kind

deny contains "instance_kind_mismatch" if {
	kinds := kinds_of_instance(input.instance)
	not input.request.kind in kinds
}

deny contains "instance_kind_mismatch" if {
	input.request.kind == "restriction_check"
	not restriction_check_caller(input)
}

restriction_check_caller(inp) if {
	inp.instance == "query-api"
	inp.caller == "ask-service"
}

deny contains "instance_kind_mismatch" if {
	input.request.kind == "other_region"
	input.instance != "query-api"
}

deny contains "instance_kind_mismatch" if {
	input.request.kind == "restriction_list"
	input.instance != "steward-query"
}

# ---------------------------------------------------------------- who is calling

deny contains "caller_not_holder" if {
	input.instance in {"query-api", "systems-query"}
	not caller_is_holder(input)
	not ask_service_exception(input)
}

caller_is_holder(inp) if {
	is_string(inp.session.holder)
	inp.caller == inp.session.holder
}

ask_service_exception(inp) if {
	inp.instance == "query-api"
	inp.caller == "ask-service"
	inp.request.operation == "request_build"
	inp.request.kind == "platform"
}

ask_service_exception(inp) if {
	inp.instance == "query-api"
	inp.caller == "ask-service"
	inp.request.kind == "restriction_check"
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

deny contains "scope_mismatch" if not scope_holds(input)

scope_holds(inp) if {
	s := scope(inp)
	inp.session.region == inp.region
	s.cell == inp.cell
	s.region == inp.region
	session_walls_hold(inp, s)
}

# An ordinary scope: the token's walls are exactly the scope's walls.
session_walls_hold(inp, s) if {
	s.all_walls == false
	inp.session.all_walls == false
	{w | some w in inp.session.walls} == {w | some w in s.walls}
}

# The all-walls scope: walls [] and all_walls true (tokens.md, 3.2, rule 5), steward only.
session_walls_hold(inp, s) if {
	s.all_walls == true
	inp.session.all_walls == true
	inp.session.kind == "steward"
	inp.session.walls == []
}

# ---------------------------------------------------------------- contract and operation

deny contains "contract_mismatch" if {
	not steward_mode(input)
	not contract_holds(input)
}

contract_holds(inp) if {
	c := contract(inp)
	inp.request.contract == inp.session.contract
	c.projection == inp.session.projection
	purpose_holds(inp, c)
}

# The session's purpose is the contract's. A cross-region session carries the purpose of its
# kind (api/session-service.md, 5.7), not the contract's.
purpose_holds(inp, c) if {
	inp.session.kind != "xregion"
	c.purpose == inp.session.purpose
}

purpose_holds(inp, _) if {
	inp.session.kind == "xregion"
	data.ifp.purposes[inp.session.purpose].session_kind == "xregion"
}

deny contains "operation_not_in_contract" if {
	not steward_mode(input)
	not operation_holds(input)
}

deny contains "operation_not_in_contract" if {
	steward_mode(input)
	input.request.kind == "restriction_list"
	input.request.operation != "restriction_list"
}

operation_holds(inp) if {
	inp.request.kind in {"template", "aggregate", "other_region", "traversal", "algorithm"}
	inp.request.operation in contract(inp).operations
}

operation_holds(inp) if {
	inp.request.kind == "platform"
	inp.request.operation in contract(inp).platform_operations
}

# A query plan (docs/contracts/query-plans.md, branch 56b): only the operation query_plan, only
# for a contract that lists it; never on the systems, steward or cross-region instances (the
# kinds of those instances leave "plan" out).
operation_holds(inp) if {
	inp.request.kind == "plan"
	inp.request.operation == "query_plan"
	"query_plan" in contract(inp).platform_operations
}

operation_holds(inp) if {
	inp.request.kind in {"restriction_check", "restriction_list"}
	inp.request.operation == inp.request.kind
}

# ---------------------------------------------------------------- the build

build_needed(inp) if inp.request.kind in {"template", "aggregate", "traversal", "algorithm", "plan"}

build_needed(inp) if {
	inp.request.kind == "platform"
	inp.request.operation in {"semantic_search", "series_at", "latest_value"}
}

deny contains "build_required" if {
	build_needed(input)
	not is_object(input.build)
}

deny contains "build_required" if {
	input.request.kind == "other_region"
	not is_null(input.build)
}

deny contains "build_mismatch" if {
	is_object(input.build)
	not build_holds(input)
}

build_holds(inp) if {
	inp.build.projection == inp.session.projection
	inp.build.wall_scope == inp.session.wall_scope
	inp.build.region == inp.session.region
	inp.build.status == "live"
	inp.build.time_mode == inp.session.tp.mode
	build_time_pair_holds(inp)
}

build_time_pair_holds(inp) if inp.session.tp.mode == "latest"

build_time_pair_holds(inp) if {
	inp.session.tp.mode == "fixed"
	inp.build.as_of == inp.session.tp.as_of
	inp.build.known_at == inp.session.tp.known_at
}

deny contains "live_needs_latest" if {
	input.request.operation == "latest_value"
	not input.session.tp.mode == "latest"
}

# ---------------------------------------------------------------- calls of the graph kinds (drawing 07)

# A traversal or algorithm names the calls made before it; without them it is refused.
deny contains "input_invalid" if {
	input.request.kind in graph_kinds
	not is_number(object.get(input.request, "graph_calls_in_session", null))
}

deny contains "graph_call_cap_reached" if {
	input.request.kind in graph_kinds
	input.request.graph_calls_in_session >= data.ifp.caps.graph_calls_per_session
}

deny contains "graph_call_cap_reached" if {
	input.request.kind == "algorithm"
	input.request.algorithm_calls_by_person_last_hour >= data.ifp.caps.algorithm_calls_per_person_per_hour
}

# Only query-api and systems-query send these kinds (an aggregate template is a look-up).
deny contains "instance_kind_mismatch" if {
	input.request.kind in graph_kinds
	not input.instance in {"query-api", "systems-query"}
}

# The operation's template is of the kind asked for (data.ifp.contracts[c].operation_kinds).
deny contains "operation_not_in_contract" if {
	input.request.kind in graph_kinds
	not steward_mode(input)
	not operation_kind_holds(input)
}

operation_kind_holds(inp) if contract(inp).operation_kinds[inp.request.operation] == inp.request.kind

# ---------------------------------------------------------------- instance-specific rules

deny contains "aggregate_only" if {
	input.instance == "xregion-query"
	not aggregate_request(input)
}

aggregate_request(inp) if {
	inp.session.flags.aggregate_only == true
	inp.request.kind == "aggregate"
}

deny contains "steward_session_required" if {
	steward_mode(input)
	input.session.kind == "steward"
	not steward_request(input)
}

steward_request(inp) if {
	inp.session.flags.steward == true
	inp.request.kind in {"steward_cypher", "restriction_list"}
}

# The all-walls endpoint: only steward-query, only for an approved all-walls session.
deny contains "all_walls_not_approved" if {
	input.request.all_walls != false
	not all_walls_request_holds(input)
}

all_walls_request_holds(inp) if {
	inp.request.all_walls == true
	steward_mode(inp)
	inp.session.all_walls == true
	inp.session.flags.all_walls_basis in {"approval", "compliance_role"}
}

# The restriction list names restricted entities: the compliance function only.
deny contains "oversight_session_required" if {
	input.request.kind == "restriction_list"
	not input.session.flags.oversight == true
}
