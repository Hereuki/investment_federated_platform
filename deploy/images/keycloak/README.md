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

From the repository root. Only Docker is needed.

```
docker build -f deploy/images/keycloak/Dockerfile -t ifp/keycloak .
docker build -f deploy/images/keycloak/Dockerfile --target test .
```

The second command checks that the committed realm file is up to date and runs the unit
tests of the script.

The sign-in test starts a real Keycloak, its database and the front door on a closed
network, with test secrets and no published port:

```
docker compose -f deploy/images/keycloak/compose.test.yaml -p ifp-kc-test run --build --rm test
docker compose -f deploy/images/keycloak/compose.test.yaml -p ifp-kc-test down -v --rmi local
```

The cases of both are in `TESTPLAN.md`.

## Measured

- Unit tests: 33 passed. Sign-in test: 62 checks passed, 0 failed.
- First start until the test could sign in: about 48 seconds. Restart: healthy after about
  12 seconds. Memory: 648 MiB of a 1 GiB limit. Each measured once on one machine.
- In the full start: healthy, about 660 MiB of its 1 GiB limit; `master` has 0 users and
  `ifp` 17 (16 people and the service account of the sample system).
- Many sign-ins at once: not measured*.

\* Not measured.
