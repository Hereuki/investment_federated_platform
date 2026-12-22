package ifp.model

# Decision point ifp/model/routes (api/opa-policy.md, section 7; decision Q6, fix F1).
#
# Asked by llm-gateway when a run is opened, for a route preview, and again before every model
# call. Applies data.ifp.model_routing: the first rule whose "when" holds decides which routes
# are permitted; "prefer" picks among the permitted routes that are available.
#
# The package document holds exactly one rule, routes; everything else is a function of the
# input. Fail closed: a fact the input does not state plainly is read in the stricter way. A
# session is walled unless it says walls [] and all_walls false for a registered scope of this
# cell that has no wall; data is resident unless it says resident false; data is synthetic,
# and the cell a synthetic demo, only when the input says true. Whether a session is walled is
# derived here, never taken from the input. Reads input and data.ifp only.

# Without any input at all: nothing is permitted.
default routes := {
	"rule": null,
	"permitted": [],
	"chosen": null,
	"facts": {"session_walled": true, "data_resident": true, "data_synthetic": false, "cell_synthetic_demo": false},
	"refusal": "no_model_permitted",
}

routes := {
	"rule": rule_id(input),
	"permitted": permitted(input),
	"chosen": chosen(input),
	"facts": facts(input),
	"refusal": refusal(input),
}

# ---------------------------------------------------------------- the four facts

facts(inp) := {
	"session_walled": session_walled(inp),
	"data_resident": data_resident(inp),
	"data_synthetic": data_synthetic(inp),
	"cell_synthetic_demo": cell_synthetic_demo(inp),
}

session_walled(inp) := false if {
	inp.session.walls == []
	inp.session.all_walls == false
	s := data.ifp.wall_scopes[inp.session.wall_scope]
	s.walls == []
	s.all_walls == false
	s.cell == inp.cell
} else := true

data_resident(inp) := false if inp.data.resident == false else := true

data_synthetic(inp) := true if inp.data.synthetic == true else := false

cell_synthetic_demo(inp) := true if inp.cell_synthetic_demo == true else := false

# ---------------------------------------------------------------- the rules of the table

when_holds(when, f) if {
	any_of_holds(when, f)
	all_of_holds(when, f)
	not_all_holds(when, f)
}

any_of_holds(when, _) if not "any_of" in object.keys(when)

any_of_holds(when, f) if {
	some fact in when.any_of
	f[fact] == true
}

all_of_holds(when, _) if not "all_of" in object.keys(when)

all_of_holds(when, f) if {
	"all_of" in object.keys(when)
	every fact in when.all_of {
		f[fact] == true
	}
}

not_all_holds(when, _) if not "not_all" in object.keys(when)

not_all_holds(when, f) if {
	some fact in when.not_all
	f[fact] != true
}

# The asking service and cell must be as the contract says; otherwise no rule applies.
request_holds(inp) if {
	inp.caller == "llm-gateway"
	{"eu": "EU", "us": "US"}[inp.cell] == inp.region
}

first_rule(inp) := data.ifp.model_routing.rules[min(matching)] if {
	request_holds(inp)
	f := facts(inp)
	matching := {i | some i, rule in data.ifp.model_routing.rules; when_holds(rule.when, f)}
	count(matching) > 0
}

rule_id(inp) := id if id := first_rule(inp).id else := null

permitted(inp) := permit if permit := first_rule(inp).permit else := []

chosen(inp) := route if {
	allowed := permitted(inp)
	routes_in_order := [r | some r in data.ifp.model_routing.prefer; r in allowed; inp.available[r] == true]
	route := routes_in_order[0]
} else := null

# The reason a caller gives when nothing may be used: model_routing.on_none is "refuse", which
# the gateway answers with 403 no_model_permitted (POL-14).
refusal(inp) := "no_model_permitted" if is_null(chosen(inp)) else := null
