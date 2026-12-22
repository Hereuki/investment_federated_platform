# Test plan: ifp/keycloak

Two sets of tests.

**A. The realm file** - unit tests of `tools/render_realm.py`, in
`deploy/keycloak/tests/test_render_realm.py`.
They run while the stage `test` is built:

```
docker build -f deploy/images/keycloak/Dockerfile --target test .
```

**B. Sign-in** - `tests/signin_test.py`, against a real Keycloak behind the real front door,
started by `compose.test.yaml` (closed network, test secrets, no published port):

```
docker compose -f deploy/images/keycloak/compose.test.yaml -p ifp-kc-test run --build --rm test
docker compose -f deploy/images/keycloak/compose.test.yaml -p ifp-kc-test down -v --rmi local
```

## A. The realm file

The number of a case is the number in its test name (`test_05_...` is A05). The case text
is the test name in plain words.

| # | Case |
|---|---|
| A01 | Sixteen users in the contract order. |
| A02 | Every user matches the contract table. |
| A03 | Password is demo plus user name. |
| A04 | Working contexts follow the rule. |
| A05 | Nobody gets the all walls scope. |
| A06 | Realm basics. |
| A07 | Groups. |
| A08 | Users and their groups. |
| A09 | User ids are stable and distinct. |
| A10 | The five clients of the contract. |
| A11 | Portal client. |
| A12 | Platform client is bearer only. |
| A13 | System client. |
| A14 | Entitlements scope has the group mapper. |
| A14b | The audience scopes. |
| A15 | Only the three client secrets come from the environment. |
| A16 | No secret value and no mail address in the realm file. |
| A17 | Rendering is stable. |
| A18 | The committed realm file is up to date. |
| A20 | Refuses a password written in the file. |
| A21 | Refuses an unknown job role. |
| A22 | Refuses an unknown wall. |
| A23 | Refuses an unknown region. |
| A24 | Refuses a working context the rule does not give. |
| A25 | Refuses a user listed twice. |
| A26 | Refuses another realm name. |
| A27 | Check mode fails on a stale file. |
| A29 | Refuses a template with users or without a group. |
| A30 | The template is sorted json with lf. |
| A28 | Check mode passes on a fresh file. |

## B. Sign-in - what it must do

| # | Case |
|---|---|
| 1 | The realm's discovery document is served through the door. The issuer is the browser address. The public keys can be fetched. |
| 2 | A person obtains tokens through the login page (authorization code with PKCE). |
| 3 | The access token is signed RS256 by the realm's key. It carries `iss`, `azp`, `aud` (the portal client), `sub`, the names, `auth_time`, a 300 second life, and `ifp_groups`. |
| 4 | The ID token does not carry `ifp_groups`. |
| 5 | All sixteen demo users sign in and get exactly the groups of `demo-users.yaml`. The user without groups signs in too. The US portal client works with its own secret and address. |
| 6 | The sample system gets a token with client credentials: both platform audiences, `ifp_system`, no `ifp_groups`. |
| 7 | The portal swaps the sign-in token for one with the audience `ifp-platform-eu` only (audience and scope `ifp-aud-platform-eu` named). It keeps the person, the groups and `auth_time`, lives at most 300 seconds and carries no refresh token. |
| 8a | With the scope `ifp-aud-platform-us` the EU portal gets a token for the US platform only. This is the cross-region case of the contract. |

## B. Sign-in - what it must refuse

| # | Case |
|---|---|
| 8 | Token exchange without the scope. The US audience with the EU scope, or with no scope. Another client exchanging a person's token. A token with a broken signature. |
| 9 | A wrong password. An unknown user. |
| 10 | Sign-in without PKCE. |
| 11 | A redirect address that is not registered. |
| 12 | The password grant for the portal client. |
| 13 | A wrong client secret. The placeholder text `${...}` used as the secret. |
| 14 | A token request by the platform client, which only accepts tokens. |
| 15 | An authorization code used twice. |
| 16 | At the door: `/admin`, the master realm, path tricks, `/health` and `/metrics` all give 404. No administrator exists, and the master realm cannot be reached from the host side. |
| 17 | The built-in clients `account`, `account-console`, `admin-cli` and `security-admin-console` are switched off. |

## Checked in the running platform

| # | Case | How |
|---|---|---|
| 20 | A start without one of the three client secrets exits with code 64 and names the variable. | `docker run --rm ifp/keycloak start` |
| 21 | On a second start the realm is still there and the import is skipped. | `docker compose up` again, then `docker compose logs keycloak` |
| 22 | In the full start a demo user of each cell signs in through the real front door. | `docker compose -f tests/skeleton/compose.yaml up --build front-door` |
| 23 | The realm `master` has no user: nobody can administer Keycloak. | `sh tests/skeleton/check.sh`, part 6 (or the command of `tests/README.md`) |

## Not tested

- Sign-in from a real browser*. The test drives the login page with a small HTTP client.
- Many sign-ins at once*.

\* Not tried.
