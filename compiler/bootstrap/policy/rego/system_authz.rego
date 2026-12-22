package system.authz

# Who may use OPA's own HTTP interface (OPA runs with --authorization=basic).
#
# Allowed: health probes, and reading decisions under data.ifp.
# Refused: everything else - above all every write to policy or data
# (PUT, PATCH, DELETE), and reading the policy sources.
#
# OPA does not verify service assertions in this build (tokens.md, section 1.2).
# Its protection is membership of the control network plus this rule.

default allow := false

# GET /health and its sub-paths
allow if {
	input.method == "GET"
	input.path[0] == "health"
}

# GET or POST /v1/data/ifp/... : ask for a decision. POST carries the input document.
allow if {
	input.method in {"GET", "POST"}
	count(input.path) >= 3
	input.path[0] == "v1"
	input.path[1] == "data"
	input.path[2] == "ifp"
}
