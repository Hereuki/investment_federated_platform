# Test plan: portal

full plan: docs/test-plans/portal.md

## Skeleton cases (implemented now)

Unit tests in `tests/test_skeleton.py`. They run with
`docker build -f portal/api/Dockerfile --target test .` from the repository root.
They use SQLite. No database server is needed.

| # | Case | Test |
|---|---|---|
| 1 | healthz answers 200 | `test_healthz_answers_200` |
| 2 | readyz answers 200 when the database keycloak and ask service answer | `test_readyz_answers_200_when_the_database_keycloak_and_ask_service_answer` |
| 3 | local model is reported and never changes the status | `test_local_model_is_reported_and_never_changes_the_status` |
| 4 | readyz answers 503 when keycloak or ask service does not answer | `test_readyz_answers_503_when_keycloak_or_ask_service_does_not_answer` |
| 5 | the checks ask the addresses of the contract | `test_the_checks_ask_the_addresses_of_the_contract` |
| 6 | readyz answers 503 with its own body when the database does not answer | `test_readyz_answers_503_with_its_own_body_when_the_database_does_not_answer` |
| 7 | the database check is false when the query fails | `test_the_database_check_is_false_when_the_query_fails` |
| 8 | everything under api v1 answers 501 with the standard error body | `test_everything_under_api_v1_answers_501_with_the_standard_error_body` |
| 9 | an unknown path answers 404 not found with the standard error body | `test_an_unknown_path_answers_404_not_found_with_the_standard_error_body` |
| 10 | a wrong method answers 405 with the standard error body | `test_a_wrong_method_answers_405_with_the_standard_error_body` |
| 11 | an unhandled exception answers 500 without details | `test_an_unhandled_exception_answers_500_without_details` |
| 12 | another host header is refused with the standard error body | `test_another_host_header_is_refused_with_the_standard_error_body` |
| 13 | the hosts the portal is reached by are allowed | `test_the_hosts_the_portal_is_reached_by_are_allowed` |
| 14 | a request without an id gets one | `test_a_request_without_an_id_gets_one` |
| 15 | an incoming id is returned unchanged also on errors | `test_an_incoming_id_is_returned_unchanged_also_on_errors` |
| 16 | a malformed incoming id is replaced | `test_a_malformed_incoming_id_is_replaced` |
| 17 | one json log line per request without the path | `test_one_json_log_line_per_request_without_the_path` |
| 18 | cookie names come from the environment and carry the cell | `test_cookie_names_come_from_the_environment_and_carry_the_cell` |
| 19 | secrets are not printed | `test_secrets_are_not_printed` |
| 20 | a missing setting is named | `test_a_missing_setting_is_named` |
| 21 | a missing setting stops the start with a clear message | `test_a_missing_setting_stops_the_start_with_a_clear_message` |
| 22 | the database password comes from ifp pw role | `test_the_database_password_comes_from_ifp_pw_role` |
| 23 | the image refuses another service name | `test_the_image_refuses_another_service_name` |
| 24 | the django secret key is read from the key file | `test_the_django_secret_key_is_read_from_the_key_file` |
| 25 | without the key file a random key is made and a warning is logged | `test_without_the_key_file_a_random_key_is_made_and_a_warning_is_logged` |
| 26 | the migration job creates the tables and can run again | `test_the_migration_job_creates_the_tables_and_can_run_again` |
| 27 | the migration job needs only the database settings | `test_the_migration_job_needs_only_the_database_settings` |
| 28 | manage py migrate works too | `test_manage_py_migrate_works_too` |
| 29 | no migration is missing | `test_no_migration_is_missing` |

## Checked by hand in this branch

Not part of the image build, because they need a PostgreSQL server:

- The migration job against the portal database image, twice. Both runs exit 0. The second
  run applies nothing.
- The role `portal_app` can read and write the tables after the job.
- The serving container with a read-only root, user 10001 and no capabilities:
  `/healthz` 200, `/api/v1/...` 501.
- In the full start, through the front door: `/api/readyz` 200 with `portal_db`, `keycloak`
  and `ask_service` true (`tests/skeleton`, check `front-door`).

## Later

The cases of the real portal come with the branch that builds it. They are listed in the
full plan.
