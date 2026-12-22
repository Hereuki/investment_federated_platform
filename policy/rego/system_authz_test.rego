package system.authz_test

# Unit tests of system.authz: what OPA's own HTTP interface accepts and refuses
# (api/opa-policy.md, section 9). The running image is tried in POL-19 (L2).

ask(method, path) if data.system.authz.allow with input as {"method": method, "path": path}

# ---------------------------------------------------------------- allowed

test_health_allowed if {
	ask("GET", ["health"])
}

test_every_decision_package_post_allowed if {
	every pkg in ["session", "query", "model", "build"] {
		ask("POST", ["v1", "data", "ifp", pkg])
	}
}

test_decision_rule_path_post_allowed if {
	ask("POST", ["v1", "data", "ifp", "session", "allow"])
	ask("POST", ["v1", "data", "ifp", "model", "routes"])
}

# ---------------------------------------------------------------- POL-19, C13-13 refused: writes

test_pol19_write_data_refused if {
	not ask("PUT", ["v1", "data", "ifp", "caps"])
}

test_pol19_write_rule_path_refused if {
	not ask("PUT", ["v1", "data", "ifp", "session", "allow"])
}

test_pol19_patch_data_refused if {
	not ask("PATCH", ["v1", "data", "ifp"])
}

test_pol19_delete_data_refused if {
	not ask("DELETE", ["v1", "data", "ifp"])
}

test_pol19_write_policy_refused if {
	not ask("PUT", ["v1", "policies", "x"])
}

test_pol19_delete_policy_refused if {
	not ask("DELETE", ["v1", "policies", "ifp/session.rego"])
}

test_pol19_write_system_data_refused if {
	not ask("PUT", ["v1", "data", "system", "authz"])
}

# ---------------------------------------------------------------- refused: reads and other paths

test_read_policy_sources_refused if {
	not ask("GET", ["v1", "policies"])
}

test_c13_13_read_whole_data_refused if {
	not ask("GET", ["v1", "data"])
	not ask("POST", ["v1", "data"])
}

test_read_ifp_data_refused if {
	# The policy data (and so data.ifp.caps, walls...) is not read back through OPA.
	not ask("GET", ["v1", "data", "ifp"])
	not ask("POST", ["v1", "data", "ifp"])
	not ask("POST", ["v1", "data", "ifp", "caps"])
	not ask("POST", ["v1", "data", "ifp", "wall_scopes"])
}

test_decision_by_get_refused if {
	not ask("GET", ["v1", "data", "ifp", "session", "allow"])
}

test_read_system_data_refused if {
	not ask("POST", ["v1", "data", "system", "authz", "allow"])
}

test_c13_13_free_query_refused if {
	not ask("POST", ["v1", "query"])
	not ask("GET", ["v1", "query"])
}

test_compile_config_status_refused if {
	not ask("POST", ["v1", "compile"])
	not ask("GET", ["v1", "config"])
	not ask("GET", ["v1", "status"])
}

test_health_post_refused if {
	not ask("POST", ["health"])
}

test_health_sub_path_refused if {
	not ask("GET", ["health", "live"])
}

test_metrics_refused if {
	not ask("GET", ["metrics"])
}

test_empty_input_refused if {
	not data.system.authz.allow with input as {}
}
