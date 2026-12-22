package ifp_test

# Skeleton: every decision is a refusal, whatever the input says.

sample_input := {
	"caller": "session-service",
	"person": {"roles": ["compliance-officer"], "regions": ["EU", "US"], "walls": ["M-EU-001"]},
	"scope": "eu-m001",
	"agent": "risk",
	"allow": true,
}

test_session_denied_without_input if {
	not data.ifp.session.allow
}

test_session_denied_with_input if {
	not data.ifp.session.allow with input as sample_input
}

test_session_allow_is_false_not_undefined if {
	data.ifp.session.allow == false with input as sample_input
}

test_query_denied if {
	data.ifp.query.allow == false with input as sample_input
}

test_build_denied if {
	data.ifp.build.allow == false with input as sample_input
}

test_model_permits_no_route if {
	data.ifp.model.routes == [] with input as sample_input
}

test_policy_data_root_exists if {
	is_object(data.ifp)
}
