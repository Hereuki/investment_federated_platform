package system.authz_test

# What OPA's own HTTP interface accepts and refuses (api/opa-policy.md, section 9).

test_health_allowed if {
	data.system.authz.allow with input as {"method": "GET", "path": ["health"]}
}

test_decision_post_allowed if {
	every pkg in ["session", "query", "model", "build"] {
		data.system.authz.allow with input as {"method": "POST", "path": ["v1", "data", "ifp", pkg]}
	}
}

test_read_data_back_refused if {
	not data.system.authz.allow with input as {"method": "GET", "path": ["v1", "data"]}
	not data.system.authz.allow with input as {"method": "GET", "path": ["v1", "data", "ifp", "caps"]}
	not data.system.authz.allow with input as {"method": "POST", "path": ["v1", "data", "ifp", "caps"]}
}

test_writes_refused if {
	not data.system.authz.allow with input as {"method": "PUT", "path": ["v1", "data", "ifp", "caps"]}
	not data.system.authz.allow with input as {"method": "PATCH", "path": ["v1", "data", "ifp"]}
	not data.system.authz.allow with input as {"method": "DELETE", "path": ["v1", "data", "ifp"]}
	not data.system.authz.allow with input as {"method": "PUT", "path": ["v1", "policies", "x"]}
	not data.system.authz.allow with input as {"method": "POST", "path": ["v1", "query"]}
}
