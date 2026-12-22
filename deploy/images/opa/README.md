# ifp/opa

Open Policy Agent `1.23.3` with the policy bundle of `generated/policy/bundle/` built in.
One per cell (`opa-<cell>`). Services ask it for decisions over HTTP on port 8181.
Contract: `docs/contracts/api/opa-policy.md`.

## What the image adds

- The bundle at `/policy/bundle` (rendered from `policy/`, see `policy/README.md`).
- The run command of `docs/contracts/topology.yaml`:
  `run --server --addr 0.0.0.0:8181 --bundle /policy/bundle --authorization=basic --set decision_logs.console=false`.

The base image has no shell. The image runs as user 1000. It needs no settings, no volume and
no network to become healthy. It works with a read-only root file system and all capabilities
dropped.

## What can be asked

A caller asks for the whole package and reads the rule from the result
(`api/opa-policy.md`, section 4):

| Request | Read |
|---|---|
| `POST /v1/data/ifp/session` | `result.allow`, `result.deny` |
| `POST /v1/data/ifp/query` | `result.allow`, `result.deny` |
| `POST /v1/data/ifp/build` | `result.allow`, `result.deny` |
| `POST /v1/data/ifp/model` | `result.routes` (`rule`, `permitted`, `chosen`, `facts`) |
| `GET /health` | 200 |

`system.authz` allows exactly `GET /health` and `POST` on the four packages (and paths below
them). Every write, `GET /v1/data`, `/v1/policies`, `/v1/query` are refused.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/opa/Dockerfile -t ifp/opa .
docker build -f deploy/images/opa/Dockerfile --target test .
```

The second command runs `opa check --strict` on the bundle and `opa test` on the bundle and
the `*_test.rego` files of `policy/rego/`.

## Measured

- Test stage: 31 of 31 tests pass.
- In the session service's compose test, a container of this image answered
  `POST /v1/data/ifp/session` with allow for the demo risk analyst in `eu-m001`.

## Not built in the demo branch

- The API tests against a running container (POL-19, case 13 of the contract).
- Only the slice cases of each package are tested (`policy/rego/*_test.rego`); the full
  table of `api/opa-policy.md`, section 13, is not.
