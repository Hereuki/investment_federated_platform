# tests/demo: the end-to-end demo, re-run with one command

Asks the demo question the way a browser does, against a running platform, and checks what
was recorded. `DEMO.md` in the repository root says what the demo is.

## Run

Start the platform first (`docker compose up --build -d` in the repository root) and wait
until the command returns. Then, in the repository root:

```
sh tests/demo/check.sh
```

It prints one line per check and ends with `demo checks: all hold` and exit code 0, or with the
number of failed checks and exit code 1. It takes about 20 seconds once the image is built.

Without a POSIX shell (for example in PowerShell), run the browser part alone:

```
docker compose -f tests/demo/compose.yaml run --build --rm demo
```

and the audit check by hand:

```
docker compose exec audit-service-eu python -m app.cli verify
```

## What it checks

| Part | What |
|---|---|
| 1 the demo | `demo_check.py`, in a container that shares the network view of the front door (`edge`), so `http://localhost:8080` and `http://localhost:8082` are the addresses a browser on the host uses. `rob.risk` signs in on Keycloak's own form (portal login, form post, callback; the portal's session and CSRF cookies). His working contexts offer the Risk agent in `eu-m001`. `POST /api/v1/turns` with the demo question; the event stream is read to `done` with no error event; the receipt names the stub model (`engine: stub`). `GET /api/v1/turns/{id}`: status `answered`, the first fact is `FAC-MOMENTUM` with the weekly change `-0.12`, from `-0.19` to `-0.31`, from `derived.factor_exposures`, and the receipt reference is the one of the stream. Refusals: `clara.client` cannot read rob's turn or its event stream (404) and, as a client manager, may not ask the Risk agent (403); `gina.global`, who does not hold `M-EU-002`, is refused in `eu-m002` (403 `not_entitled`). |
| 2 the receipt | the receipt reference is the `answer.filed` event of that turn in `eu-m001` in the EU audit trail, and the turn's ten event types are there (question, session, run, model call, query, answer) |
| 3 the trail | `python -m app.cli verify` of `audit-service-eu` reports `intact` |

`demo_check.py` uses the Python standard library only. The image `ifp/demo-check` holds that one
script. Nothing mounts a folder or the Docker socket; parts 2 and 3 use `docker compose exec`.

Each run adds one answered turn (and the refused attempts) to the audit trail of the EU cell.

## Settings

`DEMO_PORTAL` (default `http://localhost:8080`), `DEMO_SIGN_IN` (`http://localhost:8082`),
`DEMO_TURN_SECONDS` (240, the longest wait for the event stream).
