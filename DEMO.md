# The demo: one question, answered and recorded

You need Docker and nothing else.

## What it shows

A risk analyst of the EU cell signs in, picks the Risk agent and the working context
"Mandate M-EU-001", and asks:

> Which factor exposures moved most this week in mandate M-EU-001?

The platform answers from its knowledge graph, only with the facts of that one mandate, and
records the question, every step and the answer in a tamper-evident audit trail. The answer
comes with a receipt that points to that record. A person who does not hold the mandate, or
whose role may not use the Risk agent, is refused; another person cannot read the answer.

The data is invented. The answer is written by a small built-in stand-in for a language
model (the "stub" route), so it is the same every time and needs no model server time.

## The machine

Memory for Docker 32 GB, free disk 30 GB, internet on the first start (about 2.6 GB of model
files and the base images). `README.md`, "The machine you need", has the measured figures.

## Start

In the folder of this file:

```
docker compose up --build -d
```

The command returns when everything is up. Measured on the build machine (Windows 11, Docker
Desktop, 12 processors):

| Start | Time |
|---|---|
| Start that loads the data and builds the views anew; base images and models already on the machine, a few images rebuilt | 3 minutes 18 seconds |
| Next start, after `docker compose down` | 2 minutes 47 seconds |
| On a real first start, add the model download | 6 to 13 minutes, depending on the internet line (`README.md`) |
| ... and the image builds | not measured on this branch; 1 minute 11 seconds for the skeleton's images (`README.md`) |

To see the addresses and the logins again: `docker compose logs welcome`.

## Try it

1. Open http://localhost:8080 and press "Sign in".
2. On the sign-in page (http://localhost:8082) sign in as `rob.risk` with the password
   `demo-rob.risk`.
3. Pick the working context "Mandate M-EU-001" and the Risk agent.
4. Type the question and press "Send":
   `Which factor exposures moved most this week in mandate M-EU-001?`

The answer lists eight factor exposures, the largest change first. It starts with:

> The exposure of Lindqvist Pension Mandate portfolio to the factor Stand-in Momentum Factor
> changed by -0.12 over the week, from -0.19 to -0.31. [1]

followed by Size (0.08) and Value (0.05). Each sentence cites its fact. The receipt says the
answer was made on the local route by the `stub` model in the EU cell, and gives a reference
(`evt_...`) to the filed answer in the audit trail.

The logins and every password and secret of this demo are demo values, written into the
repository on purpose. They are not secret. Do not put real data into this system.

## Run the demo as a test

With the platform running, in the folder of this file:

```
sh tests/demo/check.sh
```

It signs in like a browser, asks the question, checks the answer, two refusals and that
another person cannot read the answer, then checks the audit trail. It ends with
`demo checks: all hold`. Without a POSIX shell (PowerShell):
`docker compose -f tests/demo/compose.yaml run --build --rm demo`. See `tests/demo/README.md`.

## See the audit check

```
docker compose exec audit-service-eu python -m app.cli verify
```

The last line ends with `"findings": 0, "result": "intact"`: every record is chained to the
one before it and matches the anchors kept outside the audit database.

## Stop and remove

| Want | Command |
|---|---|
| Stop, keep data and models | `docker compose down` |
| Remove everything | `docker compose down -v` |

`docker compose down -v` deletes all data, keys and the 2.6 GB model download; the next start
downloads the models again.

## Not built yet

- Only the Risk agent answers. The Research, Client, Trading and Ops views are not built
  (the start reports "2 of 8 live" per cell).
- The answers come from the stub model. The local model server runs but is not used; the
  hosted model route is not configured.
- No conversation history, follow-up questions, feedback or cancel; an answer is kept in
  memory and is gone after a restart (the audit record stays).
- No cross-region totals, no steward or oversight area, no approvals, no systems door.
