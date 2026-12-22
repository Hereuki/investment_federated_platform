# ifp/opa

Open Policy Agent `1.23.3` with the policy bundle of `generated/policy/bundle/` built in.
One per cell (`opa-<cell>`). Services ask it for decisions over HTTP on port 8181.

**Skeleton:** the bundle denies everything. See `generated/policy/README.md`.

## What the image adds

- The bundle at `/policy/bundle`.
- The run command of `docs/contracts/topology.yaml`:
  `run --server --addr 0.0.0.0:8181 --bundle /policy/bundle --authorization=basic --set decision_logs.console=false`.

The base image has no shell. The image runs as user 1000. It needs no settings, no volume and
no network to become healthy. It works with a read-only root file system and all capabilities
dropped.

## What can be asked

| Request | Answer in the skeleton |
|---|---|
| `POST /v1/data/ifp/session/allow` | `{"result": false}` |
| `POST /v1/data/ifp/query/allow` | `{"result": false}` |
| `POST /v1/data/ifp/build/allow` | `{"result": false}` |
| `POST /v1/data/ifp/model/routes` | `{"result": []}` |
| `GET /health` | 200 |

`--authorization=basic` makes OPA ask the rule `system.authz.allow` for every request to its
own interface. That rule allows health checks and reading decisions under `data.ifp`. It
refuses every write to policy or data, reading the policy sources, reading the whole data
document, and free queries. Refused requests get 401.

## Health check

The command in `docs/contracts/topology.yaml` is

```
/opa eval --fail "http.send({...}).status_code == 200"
```

It can never fail: when the port is closed the comparison is `false`, which is still a
result, so the exit code is 0. This was measured. A form that exits 1 when the server is down
and 0 when it is up (also measured):

```
/opa eval --fail "r := http.send({\"method\":\"GET\",\"url\":\"http://127.0.0.1:8181/health\",\"raise_error\":false}); r.status_code == 200"
```

The contract file is not changed here. This is reported to the integrator.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/opa/Dockerfile -t ifp/opa .
docker build -f deploy/images/opa/Dockerfile --target test .
```

The second command runs `opa check --strict` on the bundle and `opa test` on the bundle and
the tests of `tests/`. The cases are in `TESTPLAN.md`.

## Measured

- Test stage: 21 of 21 tests pass.
- A running container (read-only, no capabilities, 96 MB limit) answered the requests of the
  table above and refused writes with 401. Measured once.
- Decision time under load: not measured*.
