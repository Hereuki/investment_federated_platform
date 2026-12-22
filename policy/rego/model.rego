package ifp.model

# Decision point ifp/model/routes (api/opa-policy.md, section 7).
# The first rule of data.ifp.model_routing.rules whose "when" holds decides.

in_session := object.get(input, "session", {})

in_data := object.get(input, "data", {})

session_walled if count(object.get(in_session, "walls", [])) > 0

session_walled if object.get(in_session, "all_walls", false) == true

fact_values := {
	"session_walled": session_walled,
	"data_resident": object.get(in_data, "resident", false) == true,
	"data_synthetic": object.get(in_data, "synthetic", false) == true,
	"cell_synthetic_demo": object.get(input, "cell_synthetic_demo", false) == true,
}

default session_walled := false

holds(when) if {
	any_ok(when)
	all_ok(when)
	not_all_ok(when)
}

any_ok(when) if not when.any_of

any_ok(when) if {
	some name in when.any_of
	fact_values[name] == true
}

all_ok(when) if not when.all_of

all_ok(when) if {
	when.all_of
	every name in when.all_of {
		fact_values[name] == true
	}
}

not_all_ok(when) if not when.not_all

not_all_ok(when) if {
	some name in when.not_all
	fact_values[name] != true
}

matching := [i | some i, rule in data.ifp.model_routing.rules; holds(rule.when)]

first_rule := data.ifp.model_routing.rules[min(matching)] if count(matching) > 0

rule_id := first_rule.id if first_rule

default rule_id := null

permitted := first_rule.permit if first_rule

default permitted := []

available(route) if input.available[route] == true

candidates := [r | some r in data.ifp.model_routing.prefer; r in permitted; available(r)]

chosen := candidates[0] if count(candidates) > 0

default chosen := null

routes := {
	"rule": rule_id,
	"permitted": permitted,
	"chosen": chosen,
	"facts": fact_values,
}
