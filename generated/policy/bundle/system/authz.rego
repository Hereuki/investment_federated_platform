package system.authz

# Who may use OPA's own HTTP interface (OPA runs with --authorization=basic).
# api/opa-policy.md, section 9: GET /health, and POST on the four decision packages.
# Everything else is refused: every write, /v1/policies, /v1/query, reading data back.

default allow := false

allow if {
	input.method == "GET"
	input.path[0] == "health"
}

decision_packages := {"session", "query", "model", "build"}

allow if {
	input.method == "POST"
	count(input.path) >= 4
	input.path[0] == "v1"
	input.path[1] == "data"
	input.path[2] == "ifp"
	input.path[3] in decision_packages
}
