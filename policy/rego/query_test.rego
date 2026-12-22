package ifp.query_test

session := {
	"sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b", "kind": "agent", "sub_type": "person",
	"roles": ["risk-analyst"], "agent": "risk", "projection": "risk", "contract": "risk",
	"holder": "agent-risk-m001", "wall_scope": "eu-m001", "walls": ["M-EU-001"],
	"all_walls": false, "region": "EU", "purpose": "risk_oversight", "tp": {"mode": "latest"},
	"flags": {"steward": false, "oversight": false, "aggregate_only": false,
	          "all_walls_basis": null, "approval_id": null, "all_walls_exp": null},
}

build := {"build_id": "b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e", "projection": "risk",
          "wall_scope": "eu-m001", "region": "EU", "status": "live", "time_mode": "latest",
          "as_of": "2026-12-18", "known_at": "2026-12-21T08:40:11Z"}

q(caller, op, kind, b) := {
	"cell": "eu", "region": "EU", "instance": "query-api", "caller": caller, "session": session,
	"request": {"contract": "risk", "operation": op, "kind": kind, "surface": "rest", "all_walls": false},
	"build": b,
}

test_risk_agent_template_allowed if {
	data.ifp.query.allow with input as q("agent-risk-m001", "portfolio_factor_exposures", "template", build)
}

test_other_caller_refused if {
	data.ifp.query.deny == {"caller_not_holder"} with input as q("agent-risk-m002", "portfolio_factor_exposures", "template", build)
}

test_operation_outside_contract_refused if {
	data.ifp.query.deny == {"operation_not_in_contract"} with input as q("agent-risk-m001", "client_overview", "template", build)
}

test_build_of_another_scope_refused if {
	other := object.union(build, {"wall_scope": "eu-m002"})
	data.ifp.query.deny == {"build_mismatch"} with input as q("agent-risk-m001", "portfolio_factor_exposures", "template", other)
}

test_ask_service_may_request_a_build if {
	data.ifp.query.allow with input as q("ask-service", "request_build", "platform", null)
}

test_empty_input_is_refused if {
	not data.ifp.query.allow with input as {}
}
