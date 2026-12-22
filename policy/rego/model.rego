package ifp.model

# Decision point ifp/model/routes (api/opa-policy.md, section 7; decision Q6, fix F1).
#
# Asked by llm-gateway when a run is opened, for a route preview, and again before every model
# call. Applies data.ifp.model_routing: the first rule whose "when" holds decides which routes
# are permitted; "prefer" picks among the permitted routes that are available.
#
# Fail closed: a fact the input does not state plainly is read in the stricter way. A session
# is walled unless it says walls [] and all_walls false for a scope that has no wall; data is
# resident unless it says resident false; data is synthetic, and the cell a synthetic demo,
# only when the input says true. Whether a session is walled is derived here, never taken
# from the input. Reads input and data.ifp only.

routing := data.ifp.model_routing

session := object.get(input, "session", {})

stamp := object.get(input, "data", {})

available := object.get(input, "available", {})

# ---------------------------------------------------------------- the four facts

default session_walled := true

session_walled := false if {
	session.walls == []
	session.all_walls == false
	scope := data.ifp.wall_scopes[session.wall_scope]
	scope.walls == []
	scope.all_walls == false
	scope.cell == input.cell
}

default data_resident := true

data_resident := false if stamp.resident == false

default data_synthetic := false

data_synthetic := true if stamp.synthetic == true

default cell_synthetic_demo := false

cell_synthetic_demo := true if input.cell_synthetic_demo == true

facts := {
	"session_walled": session_walled,
	"data_resident": data_resident,
	"data_synthetic": data_synthetic,
	"cell_synthetic_demo": cell_synthetic_demo,
}

# ---------------------------------------------------------------- the rules of the table

# Index of every rule whose "when" holds.
matching contains i if {
	some i, rule in routing.rules
	when_holds(rule.when)
}

when_holds(when) if {
	any_of_holds(when)
	all_of_holds(when)
	not_all_holds(when)
}

any_of_holds(when) if not "any_of" in object.keys(when)

any_of_holds(when) if {
	some fact in when.any_of
	facts[fact] == true
}

all_of_holds(when) if not "all_of" in object.keys(when)

all_of_holds(when) if {
	"all_of" in object.keys(when)
	every fact in when.all_of {
		facts[fact] == true
	}
}

not_all_holds(when) if not "not_all" in object.keys(when)

not_all_holds(when) if {
	some fact in when.not_all
	facts[fact] != true
}

# The asking service and cell must be as the contract says; otherwise no rule applies.
request_holds if {
	input.caller == "llm-gateway"
	{"eu": "EU", "us": "US"}[input.cell] == input.region
}

first_rule := routing.rules[min(matching)] if {
	request_holds
	count(matching) > 0
}

default rule_id := null

rule_id := first_rule.id

default permitted := []

permitted := first_rule.permit

route_available(route) if available[route] == true

chosen_routes := [route |
	some route in routing.prefer
	route in permitted
	route_available(route)
]

default chosen := null

chosen := chosen_routes[0]

# The reason a caller gives when nothing may be used: routing.on_none is "refuse", which the
# gateway answers with 403 no_model_permitted (POL-14).
default refusal := null

refusal := "no_model_permitted" if is_null(chosen)

# ---------------------------------------------------------------- the decision

routes := {
	"rule": rule_id,
	"permitted": permitted,
	"chosen": chosen,
	"facts": facts,
	"refusal": refusal,
}
