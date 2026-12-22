# Test plan: projection-builder

Full plan: `docs/contracts/api/projection-builder.md`, section 15.

## Unit cases (`tests/test_builder.py`, the test stage of the Dockerfile)

| Case | Test |
|---|---|
| `GET /healthz` answers 200 | `test_healthz_answers_200` |
| each required setting, when missing, is named | `test_a_missing_setting_is_named` |
| the image holds the plan, the templates and the test questions | `test_the_image_holds_the_risk_plan_templates_and_test_questions` |
| a template is filled with typed values; a value that is not an id is refused | `test_the_slice_template_is_filled_with_typed_values` |
| 34: comparison by id and as numbers; fact count; must_not_contain | `test_matches_compares_ids_decimals_counts_and_markers` |
| decimals: half up, no minus zero, no float | `test_fixed_writes_decimals_half_up_without_minus_zero` |
| 37: weight from an attribute times scale; constant | `test_weights_follow_the_plan` |
| 36, 38, 39: chunk text, id, references by path and by whole-word name | `test_chunk_text_ids_and_references` |
| batches of at most `BUILDER_EMBED_BATCH`, contract body | `test_embedding_in_batches_with_384_numbers` |
| 19a: a caller error (4xx) fails at once, one call | `test_a_caller_error_of_the_embedding_server_fails_at_once` |
| 18, 19: a server failure is tried again; 383 numbers fail | `test_a_server_failure_is_tried_again_and_a_wrong_length_fails` |

## Slice check (`compose.test.yaml`, `itest/check_slice.py`)

The Risk `eu-m001` build goes live on a slot; the slice template through the slot returns
the M-EU-001 changes with MOMENTUM -0.12 first; plus the EP2 barriers 3 (no row of another wall,
independent count as `build_verifier`), 8 (the builder cannot change a locked build) and the
first-builds status file. See README, "Build and test".
