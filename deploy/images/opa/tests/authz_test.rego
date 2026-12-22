package system.authz_test

# What OPA's own HTTP interface accepts and refuses.

test_health_allowed if {
	data.system.authz.allow with input as {"method": "GET", "path": ["health"]}
}

test_ask_decision_post_allowed if {
	data.system.authz.allow with input as {"method": "POST", "path": ["v1", "data", "ifp", "session", "allow"]}
}

test_ask_decision_get_allowed if {
	data.system.authz.allow with input as {"method": "GET", "path": ["v1", "data", "ifp", "query", "allow"]}
}

test_write_data_refused if {
	not data.system.authz.allow with input as {"method": "PUT", "path": ["v1", "data", "ifp", "session", "allow"]}
}

test_patch_data_refused if {
	not data.system.authz.allow with input as {"method": "PATCH", "path": ["v1", "data", "ifp"]}
}

test_delete_data_refused if {
	not data.system.authz.allow with input as {"method": "DELETE", "path": ["v1", "data", "ifp"]}
}

test_write_policy_refused if {
	not data.system.authz.allow with input as {"method": "PUT", "path": ["v1", "policies", "evil"]}
}

test_delete_policy_refused if {
	not data.system.authz.allow with input as {"method": "DELETE", "path": ["v1", "policies", "ifp/session.rego"]}
}

test_read_policy_sources_refused if {
	not data.system.authz.allow with input as {"method": "GET", "path": ["v1", "policies"]}
}

test_read_whole_data_refused if {
	not data.system.authz.allow with input as {"method": "GET", "path": ["v1", "data"]}
}

test_read_system_data_refused if {
	not data.system.authz.allow with input as {"method": "POST", "path": ["v1", "data", "system", "authz", "allow"]}
}

test_ad_hoc_query_refused if {
	not data.system.authz.allow with input as {"method": "POST", "path": ["v1", "query"]}
}

test_health_post_refused if {
	not data.system.authz.allow with input as {"method": "POST", "path": ["health"]}
}

test_empty_input_refused if {
	not data.system.authz.allow with input as {}
}
