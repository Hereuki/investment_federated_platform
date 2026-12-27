# Test plan: ifp/keycloak

The cases of `docs/test-plans/keycloak-realm.md` (KCK-01 to KCK-18) and the cases of this
image (A.. and B..). Four sets of tests:

| Set | Level | Where | Command (from the repository root) |
|---|---|---|---|
| A. The realm file | L1 | `deploy/keycloak/tests/test_render_realm.py` | `docker build -f deploy/images/keycloak/Dockerfile --target test .` |
| KCK file checks | L1 | `deploy/keycloak/tests/test_kck_files.py` | the same command |
| B. Sign-in, and the L2 KCK cases | L2 | `tests/signin_test.py`, `tests/l2.sh`, `compose.test.yaml`, `compose.host-port.yaml` | `sh deploy/images/keycloak/tests/l2.sh` |
| KCK on the running platform | L3, L4 | `tests/stack.sh`, `tests/stack_test.py` | `sh deploy/images/keycloak/tests/stack.sh` (the platform must run) |
| C. The login theme (branch 38) | L1 | `tests/test_login_theme.py` | `docker build -f deploy/images/keycloak/Dockerfile --target test .` |

`l2.sh` uses its own project (`KC_TEST_PROJECT`, default `ifp-kc-l2`) and removes it at
the end. It publishes one port, `127.0.0.1:18082` (`KCK12_HOST_PORT`), for the host half
of KCK-12. Only the main phase, in any shell:

```
docker compose -f deploy/images/keycloak/compose.test.yaml -p ifp-kc-test run --build --rm test
docker compose -f deploy/images/keycloak/compose.test.yaml -p ifp-kc-test down -v --rmi all
```

Scope of branch 09: the EU cell. The realm is one file for both cells, so the file checks
cover all of it. No check of US-only behaviour was added; the ones that already existed (B5,
B8a) stay. KCK-05 and KCK-17 sign in with every printed login, the four US-only people
included, because the acceptance of branch 09 is "every printed login".

## The KCK cases

| Case | Level | Where | State |
|---|---|---|---|
| KCK-01 | L1 | `test_kck_files.py`, `test_kck01_*` | passes |
| KCK-02 | L1 | `test_kck_files.py`, `test_kck02_*` | passes |
| KCK-03 | L2 | `l2.sh` step 1 and `signin_test.py --watch-start` (the probe watched twice a second from Keycloak's start on an empty database) | passes |
| KCK-04 | L2 | `l2.sh` step 4 and `signin_test.py --after-restart` | passes |
| KCK-05 | L2 | `signin_test.py`: the banner rendered with welcome's own code from the realm file; every printed login signs in; its token lists exactly that person's role, mandates, restricted lists and regions | passes |
| KCK-06 | L2 | `signin_test.py`: sign-in, refreshed, exchanged and system tokens | passes |
| KCK-07 | L2 | `signin_test.py`: the EU exchange, then the checks of `tokens.md` 2.5 for the EU and for the US platform; `l2.sh` step 6: the real verifier (`ifp_common.keycloak` in session-service) accepts the exchanged token and refuses the sign-in token with `keycloak_wrong_audience` | passes |
| KCK-08 | L2 | `signin_test.py` | passes |
| KCK-09 | L2 | `signin_test.py`: four redirect addresses, among them the US portal's | passes |
| KCK-10 | L2 | `l2.sh` step 5 and `signin_test.py --many-groups`; "accepted by the session service": `l2.sh` step 6 (`services/session-service/l2/tests/kc_probe.py` against a real session-service of the EU cell) | passes, all of it (branch 17) |
| KCK-11 | L3 | `stack_test.py --portal` | passes since branch 22 (rob.risk is offered `eu-m001` and `eu-m002` through the real portal). The removal of the group needs the operator's temporary administrator and is the operator check K15 of the contract |
| KCK-12 | L4 | file half: `test_kck_files.py`; door: B16; host: `l2.sh` step 3 (test port) and `stack.sh` (port 8082 of the platform) | file, door and host halves pass in L1 and L2; `stack.sh` not run in branch 09 |
| KCK-13 | L4 | `stack.sh` | written, not run in branch 09 (needs the full start) |
| KCK-14 | L4 | `stack.sh` | written, not run in branch 09 |
| KCK-15 | L4 | `stack.sh` | written, not run in branch 09 |
| KCK-16 | L4 | `stack_test.py --portal` | passes since branch 22 (gina.global: EU portal with password, US portal without, two sessions) |
| KCK-17 | L4 | `stack.sh`, `stack_test.py --printed-logins` (the banner of the running welcome job on stdin: its stdout only, since branch 22) | written; tried against the L2 project with a rendered banner; not run on the full start in branch 09 |
| KCK-18 | L2 | file half: `test_kck_files.py`; running: `signin_test.py` (EU cell) | passes |

An expected failure is printed as `xfail` with its branch and does not fail the run. When one
holds, it is printed as `XPASS`: then the mark is to be removed.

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

## C. The login theme "ifp" (branch 38)

In the image's test stage, with the theme's sources, the theme as the image holds it, Keycloak's own
theme jar (for keycloak.v2) and portal/web's package.json.

| # | Case | Result |
|---|---|---|
| T1 | The realm's `loginTheme` is `ifp` (also A06); the theme's parent is `keycloak.v2`, with keycloak.v2's style sheets plus `css/ifp.css`, the common ones unchanged, one light look | pass |
| T2 | `template.ftl` is keycloak.v2's template of Keycloak 26.8.4 except the marked header block (product mark and name, the cell from the client id `-eu` / `-us`); a new Keycloak version with another header makes this fail | pass |
| T3 | The form is keycloak.v2's own (no `login.ftl`, `field.ftl` or `buttons.ftl` of ours): `kc-form-login`, `username`, `password`, `kc-login` stay; the footer the template imports holds the hint | pass |
| T4 | The wording: the demo password hint, "Sign in", the product, "EU cell" and "US cell"; the page title stays Keycloak's "Sign in to your account" | pass |
| T4b | The same words in French (`messages_fr.properties`, branch 56a, KCK-19): every key, each different from the English | pass |
| T5 | Nothing from another address: no `http(s)://` address and no `@import` in our files (the SVG namespace aside; in the template only our block is ours, the rest is T2's); every `url()` of `ifp.css` is a file the image holds | pass |
| T6 | The font is Inter of the same version as portal/web (5.3.2, OFL-1.1 in the lock file), four weights as WOFF2 files in the image, with the SIL Open Font License | pass |

Not run in branch 38 (no stack may start during branch 37's measurements): the sign-in through the
themed pages in a browser. `signin_test.py` (L2) drives the form by its id and field names, which T3
shows unchanged; the gate's browser suites sign in through it (`#username`, `#password`,
`#kc-login`), and `portal/web/checks/design_browser.sh` checks the hint and the cell badge and takes
its screenshots.

## B. Sign-in - what it must do

In `signin_test.py` each check names its B case and, where it has one, its KCK case.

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
| 16b | Behind the door, on Keycloak's own network: no administrator token for `admin` with `admin` or `demo-kc-admin`; the administration API without a token answers 401. |

## Checked in the running platform

| # | Case | How |
|---|---|---|
| 20 | A start without one of the three client secrets exits with code 64 and names the variable. | `docker run --rm ifp/keycloak start` |
| 21 | On a second start the realm is still there and the import is skipped. | automatic in `tests/l2.sh`, step 4 (KCK-04); in the platform: `docker compose up` again, then `docker compose logs keycloak` |
| 22 | In the full start a demo user of each cell signs in through the real front door. | `docker compose -f tests/skeleton/compose.yaml up --build front-door` |
| 23 | The realm `master` has no user: nobody can administer Keycloak. | `sh tests/skeleton/check.sh`, part 6 |

## Not tested

- Sign-in from a real browser*. The test drives the login page with a small HTTP client.
- Many sign-ins at once*.

\* Not tried.
