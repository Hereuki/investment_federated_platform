# ifp/opa

Open Policy Agent `1.23.3` with the policy bundle baked in. One per cell (`opa-<cell>`).
Services ask it for decisions over HTTP on port 8181. Contract: `docs/contracts/api/opa-policy.md`.
The rules and the data are written in `policy/` (see `policy/README.md`).

## What the image holds

| Stage | Bundle at `/policy/bundle` | Used by |
|---|---|---|
| `runtime` (default, last stage) | `generated/policy/bundle/`, written by the schema compiler (branch 08) | the stack |
| `preview` | the bundle rendered from `policy/` by `policy/render_bundle.py` | the L2 checks, until `generated/policy/` holds the real bundle |
| `bundle-export` | the rendered `generated/policy/` files, for `--output` | the compiler and the integrator |

Until branch 08 regenerates `generated/policy/`, the `runtime` image still holds the
skeleton's deny-everything bundle; the test stage says so (two cases expected to fail until 08).

- The run command of `docs/contracts/topology.yaml`:
  `run --server --addr 0.0.0.0:8181 --bundle /policy/bundle --authorization=basic --set decision_logs.console=false`.
- User 1000:1000, set in the image. No volume (the base image declares none), no setting, no
  network needed to become healthy. Works with a read-only root file system and all
  capabilities dropped. Measured: 12.3 MiB with the real bundle (limit 96 MiB).
- A `HEALTHCHECK` baked in: the two-step probe of `topology.yaml` (`healthchecks.opa`) with the
  timing of `healthcheck_timing`. The image has no shell and no HTTP client; OPA's own binary
  asks `GET /health`. It exits 1 with nothing listening and 0 with the server up (POL-20).

## What can be asked

| Request | Answer |
|---|---|
| `POST /v1/data/ifp/session` | `{"result": {"allow": <bool>, "deny": [<codes>]}}` (opa-policy.md, 5) |
| `POST /v1/data/ifp/query` | the same shape (6) |
| `POST /v1/data/ifp/build` | the same shape (8) |
| `POST /v1/data/ifp/model` | `{"result": {"routes": {"rule", "permitted", "chosen", "facts", "refusal"}}}` (7) |
| `GET /health`, `GET /health?bundles` | 200 |
| any of the above with `?provenance` | adds `provenance.bundles.<name>.revision`: the bundle fingerprint |

Every other request is refused by `system.authz` with 401: every `PUT`, `PATCH`, `DELETE`;
`/v1/policies`, `/v1/query`, `/v1/compile`, `/v1/config`, `/v1/status`; `GET /v1/data` and
reading `data.ifp` back. A decision is asked with `POST` only.

`routes.refusal` is an addition to section 7.2 of the contract: `"no_model_permitted"` when
`chosen` is null (POL-14), else null.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/opa/Dockerfile -t ifp/opa .                 # the image
docker build -f deploy/images/opa/Dockerfile --target test .              # L1: POL-01 to POL-18, POL-22, POL-25
sh deploy/images/opa/tests/l2/l2.sh                                       # L2 on preview: POL-19, POL-20, POL-21
sh deploy/images/opa/tests/l2/l2.sh runtime                               # L2 on the image the stack runs
docker build -f deploy/images/opa/Dockerfile --target bundle-export \
    --output type=local,dest=generated/policy .                           # write generated/policy/ (branch 08's job)
```

The test stage renders the bundle, runs `opa check --strict` and `opa test` on it in the OPA
image itself, also checks the committed `generated/policy/bundle` with `opa check --strict`,
then runs the Python tests of `policy/tests/`. The cases are in `TESTPLAN.md`.

The L2 script starts its own Compose project (`ifp-t07-opa-l2-<target>`) on a closed network
with no published port and removes it at the end.

## Measured

- Test stage: 210 Rego tests pass; 85 Python tests pass, 2 expected to fail until 08.
  Rule coverage: 100 % of every rule file (the build fails below 95 %).
- L2 on `preview` and on `runtime`: every check passes (Docker Desktop, Windows, 2026-12-22).
- Memory: 12.3 MiB with the real bundle.
