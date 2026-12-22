# ifp_common

The shared Python package of the in-house services. It is installed in the image
`ifp/python-base`, so every in-house Python image has it.

The contract for this package is `docs/contracts/tokens.md`, section 8.

## Built now

| Module | What it gives |
|---|---|
| `settings` | `BaseSettings`: settings read from environment variables only. `load(Model)` stops the start with a plain message that names every missing or wrong variable. `db_password(role)` reads `IFP_PW_<ROLE>`. |
| `logging` | `log_event(event, level, ids=..., **detail)`: one JSON line per event with `time`, `service`, `cell`, `level`, `event`, `ids`, `detail`. `setup_logging()` sends the logs of other packages through the same format. |
| `errors` | `IfpError` and the standard error body `{"error": {"code", "message", "audit_ref"}}`. `install_error_handlers(app)` gives every error of a FastAPI app that body. |
| `ids` | `new_id(prefix)`, `is_id(value, prefix)`, `new_request_id()`, `is_request_id(value)`. |
| `clock` | `now()` and `ts(dt)`: the one place time comes from. Tests can freeze it. |
| `request_id` | Middleware for the header `X-IFP-Request-Id`: keeps a good incoming id, makes one otherwise, returns it on every answer and puts it in the log lines. |
| `health` | `health_router(ready_checks)`: `GET /healthz` and `GET /readyz`. |
| `app` | `create_app(settings, ready_checks=None)`: a FastAPI app with the logging, the error bodies, the request id and the two health paths. |
| `stub` | `create_stub_app(settings)`: an app where every other path answers 501. `run_stub_job(settings)`: logs `skeleton: nothing to do yet` and returns 0. |

## Not yet

These parts of the contract are not built in this branch. Each comes with the branch that
first needs it.

- `keys`: reading key files and the public key set.
- `assertion`: making and checking service assertions.
- `http`: the outgoing HTTP client with assertions, time limits and request ids.
- `keycloak`: checking Keycloak tokens.
- `session`: checking session tokens.
- `envelope`: the answer envelope of the query API.
- `audit`: writing audit records.
- `migrate`: applying the SQL migrations of a service.
- `release`: the release decision helpers.

## Rules the package keeps

- Settings come from environment variables only. An empty value counts as not set.
- `IFP_CELL` is `eu`, `us` or `global`. `IFP_REGION` must match it (`EU`, `US`, `GLOBAL`).
- A secret setting has the type `SecretStr`. It does not show when settings are printed.
- A log line never holds a path of a request, a body, or the text of an exception. An
  exception is logged by its type and the place in the code.
- A log detail is a flat set of short values. Text is cut at 200 characters.
- The error body never holds internal details. An unhandled exception answers 500 with
  code `internal_error`.
- A job does not load FastAPI. The web parts are imported only when an app is made.

## Use in a service

```python
# app/config.py
from ifp_common import settings as ifp_settings
from ifp_common.settings import BaseSettings

class Settings(BaseSettings):
    # ANCHOR_FILE: the file anchor lines are appended to.
    anchor_file: str

def load_settings() -> Settings:
    return ifp_settings.load(Settings)
```

```python
# app/main.py
from ifp_common.stub import create_stub_app
from app.config import load_settings

app = create_stub_app(load_settings())
```

A field named `anchor_file` is read from the variable `ANCHOR_FILE`.

## Build and test

Run from the repository root. Only Docker is needed.

```
docker build -f deploy/images/python-base/Dockerfile --target test .
```

This builds the base image and runs the unit tests of `tests/` while it builds
(105 cases, about 3 seconds*).

## Files

- `pyproject.toml`: the package. It is built as a wheel inside the base image build.
- `requirements.txt`: the run-time packages of every in-house Python image, each pinned.
- `requirements-test.txt`: the test-only packages (pytest), each pinned.
- `ifp_common/`: the code.
- `tests/`: the unit tests.

## Known

- The test client of Starlette prints one warning: it says the use of httpx there is
  deprecated. The contracts name httpx, so it stays. The tests pass.
- FastAPI pulls in `opentelemetry-api`. Nothing uses it yet.

\* Measured once on one machine.
