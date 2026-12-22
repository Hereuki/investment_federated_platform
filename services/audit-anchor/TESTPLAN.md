# Test plan: audit-anchor

Contract and its cases: `docs/contracts/api/audit-service.md`, section 9 and case 34 of
section 10. The plan rows that touch this service are AUD-03 and AUD-18 of
`docs/test-plans/audit-service.md`.

## Unit tests

`tests/test_anchor.py`, 55 cases. They run while the `test` stage is built:

```
docker build -f services/audit-anchor/Dockerfile --build-context ifp/python-base=docker-image://<base image> --target test .
```

| What | Test |
|---|---|
| `GET /healthz` answers 200 | `test_healthz_answers_200` |
| `GET /readyz` reports `anchor_file`; 503 when the file cannot be appended to | `test_readyz_reports_the_anchor_file`, `test_readyz_is_503_when_the_file_cannot_be_appended_to` |
| the request id is returned | `test_the_request_id_is_returned` |
| settings: a missing one is named and stops the start; the default of `ANCHOR_FILE`; another service name is refused | `test_a_missing_setting_is_named`, `test_a_missing_setting_stops_the_start_with_a_clear_message`, `test_anchor_file_has_the_default_of_the_contract`, `test_the_image_refuses_another_service_name` |
| an unknown path is 404 with the standard error body | `test_an_unknown_path_is_404_with_the_standard_error_body` |
| an anchor is appended and acknowledged with its line | `test_an_anchor_is_appended_and_acknowledged_with_its_line` |
| the same `seq` and `hash` again: 200, the same `ack`, nothing appended | `test_the_same_seq_and_hash_again_gives_200_with_the_same_ack_and_appends_nothing` |
| case 34: a lower `seq` is 409 `anchor_out_of_order` | `test_case_34_a_lower_seq_is_out_of_order` |
| case 34: the same `seq` with another `hash` is 409 `anchor_conflict` | `test_case_34_the_same_seq_with_another_hash_is_a_conflict` |
| case 34: a caller other than `audit-service` is refused | `test_case_34_a_caller_other_than_audit_service_is_refused` |
| no assertion: refused before the body is looked at | `test_no_assertion_is_refused_before_the_body_is_looked_at` |
| a replayed assertion; an assertion for another path or audience | `test_a_replayed_assertion_is_refused`, `test_an_assertion_for_another_path_or_audience_is_refused` |
| a malformed anchor is 422 and nothing is written | `test_a_malformed_anchor_is_422_and_nothing_is_written` |
| listing from a position with a limit; an empty or missing file; wrong query parameters | `test_the_lines_are_listed_from_a_seq_on_with_a_limit`, `test_an_empty_or_missing_file_lists_nothing`, `test_wrong_query_parameters_are_422` |
| the file is only ever appended to; the source opens it for appending only | `test_the_file_is_only_ever_appended_to`, `test_the_module_opens_the_file_for_appending_only` |
| the answer is what the file holds, also after it was cut behind the service's back | `test_what_is_answered_is_what_the_file_holds_also_after_it_was_cut_behind_its_back` |
| a torn last line is never returned; the next line starts on its own line | `test_a_torn_last_line_is_never_returned_and_the_next_line_starts_on_its_own_line` |
| a changed line is not a line | `test_a_changed_line_is_not_a_line` |
| a long file is read from its end for an append | `test_a_long_file_is_read_from_its_end` |
| a line longer than a line can be is one bad line and is never held whole | `test_a_line_longer_than_a_line_can_be_is_one_bad_line_and_is_never_held_whole` |
| a listing stops reading at the end of its page; the next page goes on where the page before stopped; a remembered place is not trusted when the file changed; a listing after the last line reads only the end of the file | `test_a_listing_stops_reading_at_the_end_of_its_page`, `test_the_next_page_goes_on_where_the_page_before_stopped`, `test_a_remembered_place_is_not_used_when_the_file_no_longer_holds_that_line_there`, `test_a_listing_after_the_last_line_reads_only_the_end_of_the_file` |
| no hash and no body is logged | `test_no_hash_and_no_body_is_logged` |
| it stops with exit code 0 on SIGTERM | `test_it_stops_with_exit_code_0_when_asked_to` |

## With the real audit-service (L2)

`sh services/audit-service/checks/l2.sh` starts this image at 64 MiB without swap next to
PostgreSQL and two instances of `audit-service`:

| What | Where |
|---|---|
| AUD-18: the last line read through this service equals the chain's last hash | `test_aud_18_case_30_the_anchor_holds_the_chains_last_hash`; check 3 of `checks/stack.sh` |
| AUD-03: a rewritten, consistent chain does not match the lines kept here | `test_aud_03_a_rewritten_consistent_chain_is_a_mismatch_with_the_anchor` |
| the anchor file changed and cut behind the service's back is found by `verify` | `test_tampered_and_truncated_anchor_file_is_found_by_verify` |
| stopped and started again: `audit-service` goes on, the line arrives after the start | part 6 of the script |
| a line acknowledged here and not recorded by `audit-service` (crash) is recorded at its next start | part 7 of the script |

## Memory

Measured by hand, not by a test: the table in `README.md`.
