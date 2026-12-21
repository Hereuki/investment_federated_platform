# Test plan - one-shot job `welcome`

| | |
|---|---|
| Element | `welcome`: the last job. It tells the person who ran the one command that the system is ready and how to get in |
| Folder | `services/welcome/` |
| Design | sections 2.1, 7.4, 7.5; build brief shape 10; the owner's hand-over rule on printed logins |
| Enforcement | none |

## What it must do

1. Wait until every door is healthy and until `first-builds` of both cells has ended.
2. Print in the console, in plain words:
   - the addresses: EU `http://localhost:8080`, US `http://localhost:8081`, sign-in `http://localhost:8082`,
     and the two systems doors `8090`, `8091`;
   - every demo username with its password, job role, cell and working contexts;
   - which model routes are live (local model or stub; hosted on or "not configured");
   - how each first build ended, with any failure named;
   - a clear warning that these are demo logins on synthetic data.
3. Take the usernames, passwords, roles and contexts from the same realm file Keycloak imports, so the print
   cannot drift from the truth.
4. Exit with success. Print the same text again when started again.

## What it must refuse

- Printing before the doors are healthy.
- Printing any secret other than the demo logins: no database password, no key, no API key (not even whether
  its value is long or short - only "set" or "not set").
- Claiming a build is live when it failed.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| JWL-01 | L1 | Unit: a realm fixture with three users | Three lines, each with username, password, role, cell and contexts | shape 10 |
| JWL-02 | L1 | Compare the printed users with the committed realm file | The same set, the same passwords | owner's hand-over rule |
| JWL-03 | L1 | A first-builds summary with one failure | The failure is printed with its reason; the text still says the system can be used | fix H2 |
| JWL-04 | L1 | With and without `ANTHROPIC_API_KEY` set | "hosted route: on" or "hosted route: not configured"; the key's value never appears | shape 5 |
| JWL-05 | L1 | `LOCAL_ROUTE=stub` and the default | "local route: stub" or "local route: local model" | shape 5 |
| JWL-06 | L1 | Search the output for database passwords, key material and host paths | None | conventions |
| JWL-07 | L1 | The text | Plain sentences; the demo-login warning is present; line width fits a normal console | hand-over |
| JWL-08 | L4 | A clean start with the one command | `welcome` is the last container to finish; its text is the last block in the console | owner's hand-over rule |
| JWL-09 | L4 | Every printed address | Answers from the host | shape 3 |
| JWL-10 | L4 | Every printed login | Signs in, in its cell, and sees the printed contexts | definition of done |
| JWL-11 | L4 | In the Compose files | `welcome` depends on the doors being healthy and on both `first-builds` jobs; every other one-shot job has a dependant | fix H2, review 1 finding 1.6 |
| JWL-12 | L4 | `docker compose wait welcome` after `docker compose up --build -d` | Returns exit code 0 | merge gate |
| JWL-13 | L4 | Stop one door before `welcome` runs | `welcome` waits; it does not print "ready" | shape 10 |
| JWL-14 | L4 | `docker compose logs welcome` later | Prints the same text again, so a newcomer can find the logins | hand-over |

## Test data

- A realm fixture; a first-builds summary fixture.

## How to run

```
docker compose build python-base
docker build --target test services/welcome
docker compose up --build -d
docker compose wait welcome
docker compose logs welcome
```
