# Test plan: ifp/opa

The tests are Rego tests in `tests/`. They run while the stage `test` is built, after
`opa check --strict` has accepted the bundle:

```
docker build -f deploy/images/opa/Dockerfile --target test .
```

## What it must do

| # | Case | Test |
|---|---|---|
| 1 | The bundle passes `opa check --strict`. | build step |
| 2 | A health probe is allowed. | `test_health_allowed` |
| 3 | Asking for a decision with POST is allowed. | `test_ask_decision_post_allowed` |
| 4 | Asking for a decision with GET is allowed. | `test_ask_decision_get_allowed` |
| 5 | `ifp.session.allow` has the value `false`. It is not undefined. | `test_session_allow_is_false_not_undefined` |
| 6 | `ifp.model.routes` is an empty list: no model route is permitted. | `test_model_permits_no_route` |
| 7 | The data root `data.ifp` exists. | `test_policy_data_root_exists` |

## What it must refuse

| # | Case | Test |
|---|---|---|
| 10 | A session without input. | `test_session_denied_without_input` |
| 11 | A session with a full, plausible input. | `test_session_denied_with_input` |
| 12 | A query. | `test_query_denied` |
| 13 | A build. | `test_build_denied` |
| 14 | Writing data (PUT). | `test_write_data_refused` |
| 15 | Changing data (PATCH). | `test_patch_data_refused` |
| 16 | Deleting data. | `test_delete_data_refused` |
| 17 | Writing a policy. | `test_write_policy_refused` |
| 18 | Deleting a policy. | `test_delete_policy_refused` |
| 19 | Reading the policy sources. | `test_read_policy_sources_refused` |
| 20 | Reading the whole data document. | `test_read_whole_data_refused` |
| 21 | Reading `data.system`. | `test_read_system_data_refused` |
| 22 | A free query (`/v1/query`). | `test_ad_hoc_query_refused` |
| 23 | POST to the health path. | `test_health_post_refused` |
| 24 | A request without method and path. | `test_empty_input_refused` |

## Checked by hand (a running container)

Run with `docker run -d --read-only --cap-drop ALL --network <a closed test network> ifp/opa`
and ask from a second container on that network.

| # | Case |
|---|---|
| 30 | `POST /v1/data/ifp/session/allow` gives `{"result": false}`. |
| 31 | `POST /v1/data/ifp/model/routes` gives `{"result": []}`. |
| 32 | `PUT /v1/data/x`, `PUT /v1/policies/x`, `GET /v1/policies`, `DELETE /v1/data/ifp` give 401. |
| 33 | The health command of the contract exits 0 with the server up AND with nothing listening (a defect, see `README.md`). The replacement exits 0 and 1. |

## Not tested

- Real policy rules: there are none in the skeleton.
- Decision time under load*.
