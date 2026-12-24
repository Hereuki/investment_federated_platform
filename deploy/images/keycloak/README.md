# ifp/keycloak

Keycloak `26.8.4` with the realm `ifp` built in. The realm file is
`deploy/keycloak/realm-ifp.json`. It is made from `deploy/keycloak/realm-ifp.template.json`
and `deploy/keycloak/demo-users.yaml` by `tools/render_realm.py` (see
`deploy/keycloak/README.md`). Keycloak imports it on the first start. Contract:
`docs/contracts/api/keycloak-realm.md`.

**There is no administrator.** No bootstrap admin is set, the realm `master` has no user,
and the built-in clients `account`, `account-console`, `admin-cli` and
`security-admin-console` are switched off. The realm is changed by changing its sources and
resetting the volumes.

Everything in the realm is a DEMO: sixteen invented people with fixed passwords, for
synthetic data only.

## What the image adds

- The realm file at `/opt/keycloak/data/import/realm-ifp.json`.
- A Keycloak that is already built for PostgreSQL with the health endpoints on, so a start
  does not rebuild it.
- A small entrypoint. On `start` or `start-dev` it refuses to run (exit 64) when one of the
  three client secrets is empty. Then it runs `kc.sh` with the given command.

The default command is `start --import-realm`. The image runs as user 1000, like the base
image.

## The login theme "ifp" (branch 38)

The sign-in pages in the portal's look (the owner's mock-up "Sign in form"): a navy page, the
product's mark and name with the cell badge of the calling portal ("EU cell" for `ifp-portal-eu`,
"US cell" for `ifp-portal-us`) above a white card, Inter, the action blue on "Sign in", and the
hint "Demonstration users are listed in the welcome text. Each password is demo- followed by the
username." The realm names it (`loginTheme: ifp`).

| File | What |
|---|---|
| `theme/ifp/login/theme.properties` | parent `keycloak.v2` (Keycloak's own login theme of 26.8.4), its style sheets plus `css/ifp.css`; one light look |
| `theme/ifp/login/template.ftl` | keycloak.v2's template, only its header block replaced (marked `ifp (begin)` / `ifp (end)`) |
| `theme/ifp/login/footer.ftl` | the card's footer: the demo password hint |
| `theme/ifp/login/messages/messages_en.properties` | the wording above, and "Sign in" on the button |
| `theme/ifp/login/resources/css/ifp.css`, `resources/img/` | the look; the mark and the hint's icon |
| `theme/fonts/package.json`, `package-lock.json` | Inter (`@fontsource/inter` 5.3.2, OFL-1.1, the same pin as portal/web), copied into `resources/fonts/` with its licence when the image is built (stage `theme-fonts`) |

The form keeps Keycloak's own fields and ids (`kc-form-login`, `username`, `password`,
`kc-login`), which the sign-in tests drive. Every file the pages load is served by Keycloak itself
under `/resources/`: no font, script or style comes from another address. A realm imported before
this branch keeps the theme it had (Keycloak skips the import of an existing realm): the theme shows
after a start with new identity volumes.

## Settings

Keycloak reads its own `KC_*` variables. The values are fixed in
`docs/contracts/topology.yaml` (service `keycloak`). The image itself needs three more:

| Variable | Meaning |
|---|---|
| `IFP_KC_SECRET_PORTAL_EU` | Client secret of `ifp-portal-eu`. |
| `IFP_KC_SECRET_PORTAL_US` | Client secret of `ifp-portal-us`. |
| `IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD` | Client secret of the sample system `sys-sample-dashboard`. |

The realm file holds the text `${IFP_KC_SECRET_...}` in place of each secret. Keycloak puts
the value in when it imports the realm. So no secret is written into the image or the
repository. Demo defaults are in the Compose files (`docs/contracts/tokens.md`, section 7).

## What the realm holds

- Realm `ifp`, shown as `Investment federated platform (DEMO)`. Access tokens live 300
  seconds. Sign-in events are kept for seven days.
- Sixteen users, their groups under `/roles`, `/regions`, `/mandates`, `/restricted-lists`.
- Clients `ifp-portal-eu` and `ifp-portal-us` (sign-in with authorization code and PKCE),
  `ifp-platform-eu` and `ifp-platform-us` (accept tokens only), `sys-sample-dashboard`
  (client credentials).
- The claim `ifp_groups` in access tokens: the full paths of the person's groups.

Token exchange: a portal swaps the person's sign-in token for a token with the audience of
one platform. The request must name `audience=ifp-platform-<cell>` AND
`scope=ifp-aud-platform-<cell>`. With the audience alone Keycloak answers
`Requested audience not available`. Each portal may ask for either cell's scope; the other
cell's scope is the cross-region case of the contract.

## First start and later starts

On the first start Keycloak makes its tables in the database `keycloak` and imports the realm.
On a later start it logs `Realm 'ifp' already exists. Import skipped`. A change to the realm
file therefore needs a reset of the volumes (`docker compose down -v`).

## Build and test

From the repository root. Only Docker is needed (and a POSIX shell for the two scripts:
Linux, macOS, Git Bash, WSL).

```
docker build -f deploy/images/keycloak/Dockerfile -t ifp/keycloak .
docker build -f deploy/images/keycloak/Dockerfile --target test .
sh deploy/images/keycloak/tests/l2.sh
```

The second command (L1) checks that the committed realm file is up to date, runs the unit
tests of the script and the KCK file checks: the realm against `policy/` (walls, job roles,
regions, wall scopes) and the Compose files (no Keycloak port published).

The third (L2) starts a real Keycloak, its database and the front door on closed networks,
with test secrets, as its own Compose project, and removes it at the end. In order: the first
start on an empty database while a watcher polls the health probe (KCK-03); every login the
welcome banner prints signs in, the exchange, the refusals (KCK-05 to KCK-09, KCK-18); the
admin paths from the host on the test port `127.0.0.1:18082` (KCK-12); a restart on the same
database (KCK-04); a user in 200 groups added through a temporary administrator made with
Keycloak's `bootstrap-admin` (KCK-10); then a real session service of the EU cell (its
database, keys, the platform's opa and an audit stand-in, profile `l2`) is asked with real
sign-ins: rob.risk gets a session for {`M-EU-001`}, gina.global is refused {`M-EU-002`}, a
sign-in token that was not exchanged is refused, and the 202-group token of KCK-10 is
accepted (step 6). The tokens pass from the sign-in test to the probe in the environment
(lines `handoff <name> <token>`, which `l2.sh` never prints). The cases are in `TESTPLAN.md`.

The checks of the running platform (KCK-11 to KCK-17) are `sh deploy/images/keycloak/tests/stack.sh`,
run after a full start.

## The temporary administrator

The operator procedure of `docs/contracts/api/keycloak-realm.md`, 9.5, works on 26.8.4 with
these flags (step 5 of `tests/l2.sh` runs it):

```
docker compose stop keycloak
docker compose run --rm --no-deps -e TMP_ADMIN_USER -e TMP_ADMIN_PASSWORD keycloak \
    bootstrap-admin user --username:env TMP_ADMIN_USER --password:env TMP_ADMIN_PASSWORD --no-prompt
docker start "$(docker compose ps -aq keycloak)"
```

`docker start`, not `docker compose start keycloak`: Compose (v5.8.1) refuses `start` for every
service of the project, because each service depends on its image builder, which has scale 0
("no such service: image-keycloak").

The account lives in realm `master`; its token comes from
`http://keycloak:8080/realms/master/protocol/openid-connect/token` with client `admin-cli`,
on Keycloak's own network only (the door does not forward `master`).

## Measured

- L1: 54 tests pass (33 of the script, 21 KCK file checks).
- L1, branch 38 (24 Dec 2026): 60 tests pass (33 of the script, 21 KCK file checks and the 6
  cases of the login theme, T1 to T6); the stage took 24 s with the Keycloak build cached. L2 was
  not run in branch 38 (no stack may start during branch 37's measurements).
- L2 (`tests/l2.sh`, once on one machine): every step holds; the main phase makes 121
  checks. On an empty database the health probe turned ready about 30 seconds after the
  watcher started, and never before realm `ifp` answered. Keycloak 26.8.4 opens its ports
  first and imports the realm afterwards on a worker thread (the log says `started in` before
  `Realm 'ifp' imported`); the probe waits for the import.
- KCK-10: a person in 202 groups (200 test mandates, a role, a region) signs in; the access
  token is 6,899 bytes, the exchanged token 6,919 bytes, the whole token answer 8,761 bytes.
  An `Authorization` header with it stays under 16 KiB. A token of this size does not fit
  into one browser cookie (about 4 KiB). The session service accepts it (a header of 6,941
  bytes) and issues a session token of 1,453 characters (step 6, branch 17).
- Earlier figures: first start until the test could sign in about 48 seconds; restart
  healthy after about 12 seconds; memory 648 MiB of a 1 GiB limit. In the full start:
  healthy, about 660 MiB of its 1 GiB limit; `master` has 0 users and `ifp` 17 (16 people and
  the service account of the sample system).
- Many sign-ins at once: not measured*.

\* Not measured.
