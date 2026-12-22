package system.authz

# Who may use OPA's own HTTP interface (api/opa-policy.md, section 9).
#
# OPA runs with --authorization=basic and asks data.system.authz.allow before it serves any
# request of its own API. Allowed are exactly:
#
#   GET  /health (with any query string)                     the health check
#   POST /v1/data/ifp/<package> and any path below it,        decisions
#        <package> one of session, query, model, build
#
# Everything else is refused by OPA (401): every PUT, PATCH and DELETE, so the policy and its
# data cannot change at run time (a change is a new image); every path under /v1/policies,
# /v1/query, /v1/compile, /v1/config, /v1/status; reading the policy data back (GET /v1/data).
#
# OPA does not verify service assertions in this build (tokens.md, section 1.2). Its protection
# is membership of the control network plus this rule.

default allow := false

decision_packages := {"session", "query", "model", "build"}

allow if {
	input.method == "GET"
	input.path == ["health"]
}

allow if {
	input.method == "POST"
	count(input.path) >= 4
	input.path[0] == "v1"
	input.path[1] == "data"
	input.path[2] == "ifp"
	input.path[3] in decision_packages
}
