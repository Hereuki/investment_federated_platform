package ifp.session_test

# The slice cases of ifp/session/allow (api/opa-policy.md, 13, cases 1 and 2), with the
# entitlements of the demo users (demo-world.md, section 4). rob.risk holds M-EU-001 and
# M-EU-002; gina.global is the risk analyst who holds M-EU-001 only in the EU cell.

rob := {"roles": ["risk-analyst"], "regions": ["EU"], "mandates": ["M-EU-001", "M-EU-002"], "restricted_lists": [], "walls": ["M-EU-001", "M-EU-002"]}

clara := {"roles": ["client-manager"], "regions": ["EU"], "mandates": ["M-EU-001"], "restricted_lists": [], "walls": ["M-EU-001"]}

ask(ents, scope, agent, contract, purpose) := {
	"cell": "eu", "region": "EU", "caller": "ask-service", "kind": "agent",
	"subject": {"type": "person", "id": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "auth_time": 1797844200},
	"entitlements": ents,
	"requested": {"wall_scope": scope, "agent": agent, "contract": contract, "purpose": purpose,
	              "all_walls": false, "all_walls_basis": null, "aggregate_only": false},
	"approval": null,
}

risk_m001 := ask(rob, "eu-m001", "risk", "risk", "risk_oversight")

test_rob_may_open_risk_in_eu_m001 if {
	data.ifp.session.allow with input as risk_m001
	count(data.ifp.session.deny) == 0 with input as risk_m001
}

test_gina_risk_analyst_with_m001_only_may_not_open_m002 if {
	gina := {"roles": ["risk-analyst"], "regions": ["EU", "US"], "mandates": ["M-EU-001", "M-US-001"], "restricted_lists": [], "walls": ["M-EU-001", "M-US-001"]}
	i := ask(gina, "eu-m002", "risk", "risk", "risk_oversight")
	not data.ifp.session.allow with input as i
	data.ifp.session.deny == {"wall_not_entitled"} with input as i
}

test_rob_may_not_open_a_us_scope_in_the_eu_cell if {
	i := ask(rob, "us-m001", "risk", "risk", "risk_oversight")
	not data.ifp.session.allow with input as i
	"scope_other_cell" in data.ifp.session.deny with input as i
}

test_client_role_may_not_open_risk if {
	i := ask(clara, "eu-m001", "risk", "risk", "risk_oversight")
	data.ifp.session.deny == {"role_agent_not_allowed"} with input as i
}

test_clara_may_not_open_m002 if {
	i := ask(clara, "eu-m002", "client", "client", "client_service")
	data.ifp.session.deny == {"wall_not_entitled"} with input as i
}

test_unknown_scope if {
	i := ask(rob, "eu-m999", "risk", "risk", "risk_oversight")
	"unknown_scope" in data.ifp.session.deny with input as i
}

test_region_not_held if {
	i := ask(object.union(rob, {"regions": ["US"]}), "eu-m001", "risk", "risk", "risk_oversight")
	data.ifp.session.deny == {"region_not_entitled"} with input as i
}

test_purpose_of_another_agent if {
	i := ask(rob, "eu-m001", "risk", "risk", "client_service")
	"purpose_mismatch" in data.ifp.session.deny with input as i
}

test_contract_of_another_agent if {
	i := ask(rob, "eu-m001", "risk", "client", "risk_oversight")
	data.ifp.session.deny == {"contract_mismatch"} with input as i
}

test_no_standing_build_for_risk_in_public if {
	i := ask(rob, "eu-public", "risk", "risk", "risk_oversight")
	data.ifp.session.deny == {"no_agent_for_scope"} with input as i
}

test_caller_other_than_ask_service if {
	i := object.union(risk_m001, {"caller": "agent-risk-m001"})
	data.ifp.session.deny == {"caller_not_allowed"} with input as i
}

test_all_walls_scope_through_agent_path if {
	i := ask(rob, "eu-all", "risk", "risk", "risk_oversight")
	"all_walls_not_permitted" in data.ifp.session.deny with input as i
}

test_empty_input_is_refused if {
	not data.ifp.session.allow with input as {}
}
