# Keycloak realm `ifp`

The sign-in server and what is loaded into it. Keycloak says **who** a person or a registered
system is and **what they are entitled to**. It decides nothing about data: the platform's
session service turns its tokens into sessions (`tokens.md`, sections 2 and 3).

Terms used here:

- **Realm**: Keycloak's container for one set of users, groups and client applications.
- **Client**: one application registered in the realm. A **confidential** client has a secret.
- **Client scope**: a named bundle of protocol mappers that a client may use.
- **Protocol mapper**: a rule that puts one claim into a token.
- **Token exchange**: a client swaps a token it holds for another one with a narrower audience
  (the standard RFC 8693, which Keycloak calls "standard token exchange").
- **Issuer**: the `iss` claim. Every verifier compares it with one fixed string.

## 1. Purpose

`keycloak` signs people in for both portals, holds the sixteen demo users with their job roles
and entitlements, and signs in registered systems with client credentials. It exists once and
serves both cells. It never issues a session token and holds no business data.

## 2. Runs as

Copied from `topology.yaml`.

| Item | Value |
|---|---|
| Container | `keycloak` (global, one) |
| Image | `ifp/keycloak`, built from `deploy/images/keycloak/Dockerfile`, `FROM quay.io/keycloak/keycloak:26.8.4` |
| Command | `start --import-realm` |
| Listens on | 8080 (HTTP), 9000 (health, inside the container only) |
| Networks | `id-db`, `id-front`, `eu-id-portal`, `eu-id-session`, `eu-id-systems`, `us-id-portal`, `us-id-session`, `us-id-systems` |
| Database | `identity-db`, database `keycloak`, role `keycloak` (`data-model.md`, section 8) |
| Host port | none. The browser reaches it through `edge` on `http://localhost:8082` |
| Memory limit | 1024 MiB |
| Health check | `keycloak` in `topology.yaml` (`/health/ready` on port 9000) |

Who may call it (`allowed_calls`):

| Caller | Network | Credential | What for |
|---|---|---|---|
| `edge` (for the browser) | `id-front` | none | the realm's sign-in pages (section 9.3) |
| `portal-<cell>` | `<cell>-id-portal` | client secret of `ifp-portal-<cell>` | code-for-token swap, refresh, token exchange, public keys, sign-out |
| `session-service-<cell>` | `<cell>-id-session` | none | the public keys (JWKS) only |
| `api-door-<cell>` (for registered systems) | `<cell>-id-systems` | forwards the system's client secret | `POST /realms/ifp/protocol/openid-connect/token` only |

No other container shares a network with Keycloak.

## 3. Settings

All are in `topology.yaml`. Shown here with their meaning.

| Variable | Value | Meaning |
|---|---|---|
| `KC_DB` | `postgres` | database kind |
| `KC_DB_URL` | `jdbc:postgresql://identity-db:5432/keycloak` | |
| `KC_DB_USERNAME` | `keycloak` | |
| `KC_DB_PASSWORD` | `${IFP_PW_KEYCLOAK}` (default `demo-keycloak`, DEMO) | |
| `KC_HOSTNAME` | `http://localhost:8082` | the one public address. It fixes the issuer (section 9) |
| `KC_HOSTNAME_BACKCHANNEL_DYNAMIC` | `true` | containers may call Keycloak by another address (`http://keycloak:8080`) and still get tokens with the public issuer |
| `KC_HTTP_ENABLED` | `true` | plain HTTP; this is a demo on one machine |
| `KC_HTTP_PORT` | `8080` | |
| `KC_HEALTH_ENABLED` | `true` | health endpoints on port 9000 |
| `KC_PROXY_HEADERS` | `xforwarded` | trust the `X-Forwarded-*` headers the front door sets |
| (not set) `KC_BOOTSTRAP_ADMIN_USERNAME`, `KC_BOOTSTRAP_ADMIN_PASSWORD` | - | **There is no standing administrator.** The realm comes from the imported file, so none is needed to run the demo. Section 9.5 says why, and how a temporary one is made |
| `IFP_KC_SECRET_PORTAL_EU` | default `demo-portal-eu-secret` (DEMO) | read by the realm file as `${IFP_KC_SECRET_PORTAL_EU}` |
| `IFP_KC_SECRET_PORTAL_US` | default `demo-portal-us-secret` (DEMO) | same for the US portal client |
| `IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD` | default `demo-sample-dashboard-secret` (DEMO) | same for the sample system |

## 4. Files

| File | Written by | Holds |
|---|---|---|
| `deploy/keycloak/demo-users.yaml` | hand | the one source of the demo users (section 8.1) |
| `deploy/keycloak/realm-ifp.template.json` | hand | everything in sections 5 to 7, without users |
| `deploy/keycloak/realm-ifp.json` | `tools/render_realm.py` | template plus users. **Committed.** A test renders it again and fails if a byte differs |
| `deploy/images/keycloak/Dockerfile` | hand | copies `realm-ifp.json` to `/opt/keycloak/data/import/realm-ifp.json` |

Rules for `realm-ifp.json`:

- It contains the three placeholders `${IFP_KC_SECRET_PORTAL_EU}`, `${IFP_KC_SECRET_PORTAL_US}`
  and `${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}` as the `secret` of the three confidential clients.
  Keycloak replaces them from its environment when it imports the file. No secret value is
  written in the file.
- Keycloak imports the file only if realm `ifp` does not exist yet. A later change to the file
  takes effect only after `docker compose down -v`.
- JSON with sorted keys, two-space indentation, LF, a final newline.

## 5. Realm settings

| Realm field | Value | Why |
|---|---|---|
| `realm` | `ifp` | |
| `enabled` | `true` | |
| `displayName` | `Investment federated platform (DEMO)` | shown on the sign-in page |
| `loginTheme` | `ifp` | the sign-in pages in the portal's look (branch 38): `deploy/images/keycloak/theme/ifp`, built into the image; it loads nothing from another address |
| `internationalizationEnabled`, `supportedLocales`, `defaultLocale` | `true`, `en` and `fr`, `en` | the sign-in pages in English or French (branch 56a): the portal sends `ui_locales` (`web.md` 4.4); the theme's own words are in `messages_en.properties` and `messages_fr.properties`, the rest is Keycloak's own |
| `sslRequired` | `none` | plain HTTP on `127.0.0.1`. A demo setting |
| `registrationAllowed` | `false` | people come from the realm file only |
| `resetPasswordAllowed`, `rememberMe`, `verifyEmail`, `loginWithEmailAllowed`, `editUsernameAllowed` | `false` | no e-mail is used anywhere |
| `bruteForceProtected` | `false` | tests sign in with wrong passwords on purpose. A demo setting |
| `defaultSignatureAlgorithm` | `RS256` | `tokens.md`, 2.1 |
| `accessTokenLifespan` | `300` | access tokens (and exchanged tokens) live 300 seconds |
| `ssoSessionIdleTimeout` | `1800` | sign-in session: 30 minutes idle |
| `ssoSessionMaxLifespan` | `28800` | sign-in session: 8 hours at most |
| `accessCodeLifespan` | `60` | the authorization code |
| `accessCodeLifespanLogin` | `1800` | time allowed on the sign-in page |
| `accessCodeLifespanUserAction` | `300` | |
| `revokeRefreshToken` | `false` | a refresh token may be used more than once; the portal still serialises refreshes |
| `offlineSessionIdleTimeout` | not used | no client may ask for `offline_access` |
| `eventsEnabled` | `true`, `eventsExpiration` `604800` | Keycloak's own sign-in log, kept 7 days. It is NOT part of the platform's audit trail |
| `adminEventsEnabled` | `true` | recorded in Keycloak only (forwarding into the audit chain is left out of this build) |
| Required action `VERIFY_PROFILE` | `enabled: false` | demo users have no e-mail; without this Keycloak would show an "update your account" page at first sign-in. It is the only entry of the realm file's `requiredActions` list; no demo user has a required action |
| User profile | attribute `email` not required | same reason |

Built-in clients of the realm that are switched off (`enabled: false`): `account`,
`account-console`, `admin-cli`, `security-admin-console`. Nobody edits a profile, and no
password grant exists.

## 6. Groups, and how they reach a token

Everything a person may do is group membership (`tokens.md`, 2.4). **No user attribute and no
realm or client role carries an entitlement.**

### 6.1 Groups in the realm file

| Group path | Becomes | Members (section 8) |
|---|---|---|
| `/roles/research-analyst` | job role | rita.research, ravi.research, uma.research |
| `/roles/risk-analyst` | job role | rob.risk, ulf.risk, gina.global |
| `/roles/client-manager` | job role | clara.client, chen.client, una.client |
| `/roles/trader` | job role | tom.trader, tess.trader |
| `/roles/ops-analyst` | job role | olga.ops |
| `/roles/data-steward` | job role | stella.steward |
| `/roles/compliance-officer` | job role | carl.compliance, cora.compliance |
| `/regions/EU` | region | every EU user, and olga, stella, carl, cora, gina |
| `/regions/US` | region | every US user, and olga, stella, carl, cora, gina |
| `/mandates/M-EU-001` | wall | rob.risk, clara.client, tom.trader, gina.global |
| `/mandates/M-EU-002` | wall | rob.risk, chen.client |
| `/mandates/M-US-001` | wall | ulf.risk, una.client, tess.trader, gina.global |
| `/mandates/M-US-002` | wall | ulf.risk |
| `/restricted-lists/RL-EU-01` | wall | rita.research |
| `/restricted-lists/RL-US-01` | wall | uma.research |

The four parent groups (`/roles`, `/regions`, `/mandates`, `/restricted-lists`) have no members.
Group names are exact and case-sensitive. A group path with any other prefix is ignored by the
platform.

### 6.2 Client scopes

| Client scope | Kind | Protocol mapper | Mapper settings |
|---|---|---|---|
| `ifp-entitlements` | made here | `ifp-groups`, type `oidc-group-membership-mapper` | `claim.name = ifp_groups`, `full.path = true`, `access.token.claim = true`, `id.token.claim = false`, `userinfo.token.claim = false` |
| `ifp-aud-platform-eu` | made here | `aud-platform-eu`, type `oidc-audience-mapper` | `included.client.audience = ifp-platform-eu`, `access.token.claim = true`, `id.token.claim = false` |
| `ifp-aud-platform-us` | made here | `aud-platform-us`, type `oidc-audience-mapper` | `included.client.audience = ifp-platform-us`, `access.token.claim = true`, `id.token.claim = false` |
| `basic` | built in | `sub`, `auth_time` | unchanged. It gives the access token its `sub` and `auth_time` |
| `profile` | built in | `preferred_username`, `name` and others | unchanged |

Not used by any client of section 7 (removed from their default and optional lists): `roles`,
`web-origins`, `email`, `address`, `phone`, `microprofile-jwt`, `offline_access`, `acr`. This
keeps `aud` exact: no `account` audience, no `realm_access` claim.

## 7. Clients

Five clients. Fields not listed keep Keycloak's default. All use protocol `openid-connect`.

### 7.1 `ifp-portal-eu` and `ifp-portal-us` (the two portals)

`<cell>` is `eu` or `us`; `<port>` is `8080` for `eu` and `8081` for `us`; `<other>` is the
other cell.

| Client field | Value |
|---|---|
| `clientId` | `ifp-portal-<cell>` |
| `publicClient` | `false` (confidential) |
| `clientAuthenticatorType` | `client-secret` |
| `secret` | `${IFP_KC_SECRET_PORTAL_<CELL>}` |
| `standardFlowEnabled` | `true` (authorization code) |
| `implicitFlowEnabled`, `directAccessGrantsEnabled`, `serviceAccountsEnabled` | `false` |
| `redirectUris` | `["http://localhost:<port>/api/v1/auth/callback"]` (exact, no wildcard) |
| `webOrigins` | `[]` (the browser never calls Keycloak with script) |
| `rootUrl`, `baseUrl` | `http://localhost:<port>/` |
| `attributes."pkce.code.challenge.method"` | `S256` (a sign-in without PKCE is refused) |
| `attributes."post.logout.redirect.uris"` | `http://localhost:<port>/` |
| `attributes."standard.token.exchange.enabled"` | `true` |
| `fullScopeAllowed` | `false` |
| `consentRequired`, `frontchannelLogout` | `false` |
| `defaultClientScopes` | `["basic", "profile", "ifp-entitlements"]` |
| `optionalClientScopes` | `["ifp-aud-platform-<cell>", "ifp-aud-platform-<other>"]` |
| `protocolMappers` | one: `aud-self`, type `oidc-audience-mapper`, `included.client.audience = ifp-portal-<cell>`, `access.token.claim = true`, `id.token.claim = false` |

What this gives:

- **The sign-in token** (what the portal gets from the code swap and from a refresh): `aud` is
  `ifp-portal-<cell>`, `azp` is `ifp-portal-<cell>`. The platform refuses it
  (`keycloak_wrong_audience`).
- **The exchanged token** (section 7.4): `aud` is `ifp-platform-<cell>` only.
- `aud-self` is needed because Keycloak lets a client exchange only a token that names the
  client in `aud`.
- The scope `ifp-aud-platform-<other>` exists only for cross-region questions
  (`xregion-broker.md`). The portal asks for it only then.

### 7.2 `ifp-platform-eu` and `ifp-platform-us` (audiences only)

| Client field | Value |
|---|---|
| `clientId` | `ifp-platform-<cell>` |
| `bearerOnly` | `true` |
| `publicClient` | `false` |
| `standardFlowEnabled`, `implicitFlowEnabled`, `directAccessGrantsEnabled`, `serviceAccountsEnabled` | `false` |
| `redirectUris`, `webOrigins` | `[]` |
| `secret` | none |

Nobody signs in with these clients. Each exists so that `ifp-platform-<cell>` can be the `aud`
of a token meant for that cell's platform (setting `PLATFORM_AUDIENCE`).

### 7.3 `sys-sample-dashboard` (the registered sample system)

| Client field | Value |
|---|---|
| `clientId` | `sys-sample-dashboard` |
| `publicClient` | `false` |
| `secret` | `${IFP_KC_SECRET_SYS_SAMPLE_DASHBOARD}` |
| `serviceAccountsEnabled` | `true` (client credentials) |
| `standardFlowEnabled`, `implicitFlowEnabled`, `directAccessGrantsEnabled` | `false` |
| `redirectUris`, `webOrigins` | `[]` |
| `fullScopeAllowed` | `false` |
| `defaultClientScopes` | `["basic"]` |
| `optionalClientScopes` | `[]` |
| `protocolMappers` | `aud-platform-eu` and `aud-platform-us` (type `oidc-audience-mapper`, as in 6.2), and `ifp-system`: type `oidc-hardcoded-claim-mapper`, `claim.name = ifp_system`, `claim.value = sample-dashboard`, `jsonType.label = String`, `access.token.claim = true` |

Its token: `azp = sys-sample-dashboard`, `aud = ["ifp-platform-eu", "ifp-platform-us"]`,
`ifp_system = "sample-dashboard"`, no `ifp_groups`. The service account is in no group.

A new registered system gets its own client `sys-<system>` with the same shape and its own
`ifp_system` value (`generated-layout.md`, section 6).

### 7.4 The token exchange, exactly

Made by `portal-<cell>` before every call to `ask-service-<cell>` (`portal.md`, section 5.4).

```
POST http://keycloak:8080/realms/ifp/protocol/openid-connect/token
Authorization: Basic base64( ifp-portal-eu : <client secret> )
Content-Type: application/x-www-form-urlencoded

grant_type=urn:ietf:params:oauth:grant-type:token-exchange
&subject_token=<the person's current access token>
&subject_token_type=urn:ietf:params:oauth:token-type:access_token
&requested_token_type=urn:ietf:params:oauth:token-type:access_token
&audience=ifp-platform-eu
&scope=ifp-aud-platform-eu
```

Answer, status 200:

```json
{
  "access_token": "<the exchanged token>",
  "expires_in": 300,
  "token_type": "Bearer",
  "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
  "scope": "profile ifp-entitlements ifp-aud-platform-eu"
}
```

The exchanged token, decoded (this is the token `tokens.md`, 2.3 describes):

```json
{
  "iss": "http://localhost:8082/realms/ifp",
  "aud": "ifp-platform-eu",
  "azp": "ifp-portal-eu",
  "sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
  "preferred_username": "rob.risk",
  "name": "Rob Risk",
  "auth_time": 1797844200,
  "iat": 1797844490,
  "exp": 1797844790,
  "typ": "Bearer",
  "ifp_groups": ["/roles/risk-analyst", "/regions/EU", "/mandates/M-EU-001", "/mandates/M-EU-002"]
}
```

Rules:

- `audience` narrows `aud` to the one value asked for; `scope` makes that audience available.
  Without `scope` Keycloak refuses the request ("requested audience not available").
- No refresh token is returned, and none is asked for.
- Keycloak reads the person's groups again at every exchange. A change of group membership
  therefore reaches the platform at the person's next request, and never later than 300 seconds.
- Errors: `invalid_grant` (the subject token is expired or the sign-in session has ended),
  `invalid_client` / `unauthorized_client` (wrong secret, or exchange not enabled),
  `invalid_request` (audience not available). The portal's reaction is in `portal.md`, 5.4.

## 8. Demo users

### 8.1 Source file `deploy/keycloak/demo-users.yaml`

```yaml
# The one source of the demo users. The realm file and the welcome banner are rendered from it.
users:
  - username: rob.risk
    first_name: Rob
    last_name: Risk
    role: risk-analyst            # one of the seven job roles, or null
    regions: [EU]
    mandates: [M-EU-001, M-EU-002]
    restricted_lists: []
```

One entry per user, in the order of `demo-world.md`, section 4.

The file holds more than the realm needs, because the welcome banner is made from it too and
the renderer checks it against the demo world. These keys are part of the file; Keycloak never
sees them:

| Key | Where | Meaning |
|---|---|---|
| `version`, `realm` | top | `1`, `ifp` |
| `job_roles`, `regions`, `walls` | top | the seven job roles, the two regions, the six walls with kind and cell (`demo-world.md`, section 2); the renderer refuses a user that names anything else |
| `wall_scopes` | top | every wall scope with `id`, `cell`, `slug`, `walls`, `label` (the text the banner and the portal show) and `steward_only` |
| `role_agents` | top | which agents a job role may use; the first is the default |
| `standing_builds` | top | the eight standing builds of a cell as `{agent, scope}` |
| `working_contexts` | per user | the wall scope ids the banner prints for the user, in order. It must be what the rule of `demo-world.md`, section 4 gives from the four keys above; the renderer checks that and stops if it is not |
| `note` | per user | free text for the reader |

`wall_scopes`, `role_agents` and `standing_builds` repeat what the policy data will hold
(`generated-layout.md`, 7.8). Until branch 07 writes the real `generated/policy/data.json`,
this file is where `welcome` and the `first-builds` stub read them. From then on a test of
branch 07 compares the two, and the three keys stay here only for the banner.

The renderer turns each entry into a Keycloak user:

| User field in the realm file | Value |
|---|---|
| `id` | `uuid5(NAMESPACE_URL, "https://ifp.example/users/<username>")`, so that `sub` is the same after every reset |
| `username` | as given |
| `firstName`, `lastName` | as given. The token's `name` is `"<first_name> <last_name>"` |
| `email` | absent |
| `enabled` | `true` |
| `emailVerified` | `true` |
| `requiredActions` | `[]` |
| `credentials` | `[{ "type": "password", "value": "demo-<username>", "temporary": false }]` |
| `groups` | `/roles/<role>` if a role is given; `/regions/<R>` per region; `/mandates/<id>` per mandate; `/restricted-lists/<id>` per restricted list |

### 8.2 The sixteen users and their groups

Password of every user: `demo-` + user name.

| User name | Name | Groups |
|---|---|---|
| `rita.research` | Rita Research | `/roles/research-analyst`, `/regions/EU`, `/restricted-lists/RL-EU-01` |
| `ravi.research` | Ravi Research | `/roles/research-analyst`, `/regions/EU` |
| `rob.risk` | Rob Risk | `/roles/risk-analyst`, `/regions/EU`, `/mandates/M-EU-001`, `/mandates/M-EU-002` |
| `clara.client` | Clara Client | `/roles/client-manager`, `/regions/EU`, `/mandates/M-EU-001` |
| `chen.client` | Chen Client | `/roles/client-manager`, `/regions/EU`, `/mandates/M-EU-002` |
| `tom.trader` | Tom Trader | `/roles/trader`, `/regions/EU`, `/mandates/M-EU-001` |
| `olga.ops` | Olga Ops | `/roles/ops-analyst`, `/regions/EU`, `/regions/US` |
| `stella.steward` | Stella Steward | `/roles/data-steward`, `/regions/EU`, `/regions/US` |
| `carl.compliance` | Carl Compliance | `/roles/compliance-officer`, `/regions/EU`, `/regions/US` |
| `cora.compliance` | Cora Compliance | `/roles/compliance-officer`, `/regions/EU`, `/regions/US` |
| `nina.none` | Nina None | none |
| `uma.research` | Uma Research | `/roles/research-analyst`, `/regions/US`, `/restricted-lists/RL-US-01` |
| `ulf.risk` | Ulf Risk | `/roles/risk-analyst`, `/regions/US`, `/mandates/M-US-001`, `/mandates/M-US-002` |
| `una.client` | Una Client | `/roles/client-manager`, `/regions/US`, `/mandates/M-US-001` |
| `tess.trader` | Tess Trader | `/roles/trader`, `/regions/US`, `/mandates/M-US-001` |
| `gina.global` | Gina Global | `/roles/risk-analyst`, `/regions/EU`, `/regions/US`, `/mandates/M-EU-001`, `/mandates/M-US-001` |

The working contexts that follow from these groups are in `demo-world.md`, section 4. Keycloak
does not know about working contexts; `session-service` derives them.

## 9. One issuer from the browser and from the containers

### 9.1 The rule

Every token carries `iss = http://localhost:8082/realms/ifp`, whoever asked for it and by
whichever address. `KC_HOSTNAME` fixes it. `KC_HOSTNAME_BACKCHANNEL_DYNAMIC=true` lets
containers call Keycloak as `http://keycloak:8080` without changing it.

Verifiers therefore use two things (`tokens.md`, 2.1):

- `KEYCLOAK_ISSUER = http://localhost:8082/realms/ifp`: compared with `iss`. Never fetched.
- A place to fetch the public keys (the JWKS document) from. Only two services share a network
  with Keycloak and fetch from it: `portal-<cell>` and `session-service-<cell>`, with
  `KEYCLOAK_INTERNAL_URL = http://keycloak:8080`. `ask-service` and `oversight-service` have no
  network to Keycloak and no such setting; they fetch the same document from
  `session-service`, `GET /v1/keycloak/jwks` (`api/session-service.md`, 5.1), with a service
  assertion. Every verifier keeps the keys for 10 minutes and reads them again once when a token
  names a key id it does not know.

No container fetches Keycloak's discovery document to learn addresses. The addresses below are
built from the two settings. (The discovery document mixes browser and container addresses and
is not needed.)

### 9.2 Exact addresses

| Purpose | Used by | Address |
|---|---|---|
| Sign-in page (authorization endpoint) | the browser, sent there by the portal | `http://localhost:8082/realms/ifp/protocol/openid-connect/auth` |
| Sign-in form posts | the browser | `http://localhost:8082/realms/ifp/login-actions/...` |
| Page styles and scripts | the browser | `http://localhost:8082/resources/...` |
| Code-for-token swap, refresh, token exchange | `portal-<cell>` | `http://keycloak:8080/realms/ifp/protocol/openid-connect/token` |
| Sign-out (ends the sign-in session) | `portal-<cell>` | `http://keycloak:8080/realms/ifp/protocol/openid-connect/logout` |
| Public keys (JWKS) | `portal-<cell>`, `session-service-<cell>` | `http://keycloak:8080/realms/ifp/protocol/openid-connect/certs` |
| The same public keys, for services without a network to Keycloak | `ask-service`, `oversight-service` | `http://session-service-<cell>:8000/v1/keycloak/jwks` |
| Client-credentials token for a registered system | a system on the host | `http://localhost:8090/realms/ifp/protocol/openid-connect/token` (EU door), `http://localhost:8091/...` (US door) |
| Same, inside Docker | `sample-system-<cell>` | `http://api-door-<cell>:<systems_port>/realms/ifp/protocol/openid-connect/token` |
| Readiness probe of the banner | `welcome` | `http://edge:8082/realms/ifp/.well-known/openid-configuration` |

### 9.3 What the front door forwards to Keycloak

Port 8082 of `edge` (`edge.md`, section 4.3):

| Path | Forwarded |
|---|---|
| `/realms/ifp/*` | yes, to `keycloak:8080`, path unchanged |
| `/resources/*` | yes |
| `/healthz` | answered by `edge` itself |
| everything else, including `/admin/*`, `/realms/master/*`, `/metrics`, `/health/*`, `/` | no: 404 |

`edge` passes the `Host` header unchanged (`localhost:8082`) and sets `X-Forwarded-For`,
`X-Forwarded-Proto: http` and `X-Forwarded-Host: localhost:8082`.

The systems doors forward exactly one Keycloak path: `POST
/realms/ifp/protocol/openid-connect/token`.

The administration console and the administration API are not reachable from the host by any
door, and no administrator account exists (9.5).

### 9.4 One sign-in, two portals

Keycloak's own cookies live on `localhost` with path `/realms/ifp/`. A person who signed in for
the EU portal and then opens the US portal is sent to Keycloak, is recognised, and comes back
without typing a password again. Each portal still has its own cookie, its own session and its
own tokens. Signing out in either portal ends the Keycloak sign-in session, so the other portal's
session ends at its next token refresh (at most 300 seconds later).

### 9.5 No administrator

Keycloak's administration API lives on the same port as sign-in (`/admin/...` and the `master`
realm). `edge` and the systems doors hide it from the host, but `portal-<cell>` and
`session-service-<cell>` share a network with Keycloak and could reach it. A Keycloak
administrator can put any person into any group, so an administrator password known to a
container would be an all-walls key. Therefore:

| Rule | How |
|---|---|
| No administrator exists while the stack runs | `KC_BOOTSTRAP_ADMIN_USERNAME` and `KC_BOOTSTRAP_ADMIN_PASSWORD` are not set, there is no `IFP_KC_ADMIN_PASSWORD`, and the realm file creates no user in the `master` realm. Everything the demo needs is in the imported realm file |
| The realm's own administration clients are off | in realm `ifp`: `admin-cli` and `security-admin-console` disabled (section 5) |
| A temporary administrator, when a person must look inside | `docker compose stop keycloak`, then `docker compose run --rm --no-deps keycloak bootstrap-admin user --username tmp-admin --password:env TMP_ADMIN_PASSWORD` (Keycloak's own command for a short-lived administrator; it works on the stopped server's database), then `docker start "$(docker compose ps -aq keycloak)"` (`docker compose start` refuses every service of the project, because each depends on its image builder, which has scale 0). The person uses `docker compose exec keycloak /opt/keycloak/bin/kcadm.sh` and deletes the account when done. This is an operator action on the host, never part of the start |

The exact flags of `bootstrap-admin` are to be confirmed on Keycloak 26.8.4 when the image is
built; the rule (no standing administrator) does not depend on them.

## 10. What Keycloak records

Keycloak keeps its own sign-in events (7 days) and administration events in `identity-db`.
**Nothing is written to the platform's audit trail by Keycloak.** The platform audits what
happens with a token: `session.opened`, `session.refused`, `approval.*` (written by
`session-service`).

Stated risk: a Keycloak administrator can put any person into any group, in both cells. That
makes "Keycloak administrator" an all-walls role. The demo has no such account (9.5); whoever
can run Docker commands on the host can make a temporary one, and is trusted anyway. Feeding Keycloak's administration events into
the audit chain is left out of this build on purpose.

## 11. Failure behaviour

| Case | Behaviour |
|---|---|
| `identity-db` not reachable | Keycloak does not become healthy. Nobody waits for it: services retry (`topology.md`, 5.4) |
| Keycloak down while people are signed in | the portal answers 503 `identity_unavailable` at the next refresh or exchange; `session-service` keeps verifying with its cached keys for 10 minutes |
| A client secret in the environment differs from the realm | sign-in fails with Keycloak's `unauthorized_client`; the portal shows "Sign-in is not configured" |
| The realm exists and the file has changed | the change is ignored until `docker compose down -v` |
| A user is removed from a group | effective at that person's next request through the portal (the exchange reads groups again), at most 300 seconds |

## 12. Test plan

Unit level (no running stack; `tools/` test image):

| # | Case | Expected |
|---|---|---|
| R1 | render `realm-ifp.json` again | identical bytes |
| R2 | every user of `demo-world.md`, section 4 | present, with exactly the groups of section 8.2 |
| R3 | no secret value and no e-mail address in the file | only the three `${IFP_KC_SECRET_...}` placeholders |
| R4 | clients | exactly the five of section 7 enabled; the four built-in ones of section 5 disabled |
| R5 | user ids | equal `uuid5` of the user name |

Against the running stack (profile `test`, from `e2e`, which shares the network of `edge`):

| # | Case | Expected |
|---|---|---|
| K1 | `GET http://localhost:8082/realms/ifp/.well-known/openid-configuration` | 200; `issuer` is `http://localhost:8082/realms/ifp` |
| K2 | `GET http://localhost:8082/admin/`, `/realms/master/`, `/metrics`, `/health/ready` | 404 each |
| K3 | sign in as `rob.risk` through the EU portal | no extra Keycloak page (no "update account"); the portal session exists |
| K4 | the exchanged token of K3 (read by a test hook of `ask-service`, or decoded in a portal unit test against a real Keycloak) | `iss`, `aud = ifp-platform-eu`, `azp = ifp-portal-eu`, `auth_time` present, `ifp_groups` as in 8.2, `exp - iat = 300` |
| K5 | the sign-in token presented to `ask-service` | 401 `keycloak_wrong_audience` |
| K6 | exchange with `audience=ifp-platform-us` and no `scope` | Keycloak refuses |
| K7 | authorization request without `code_challenge` | Keycloak refuses |
| K8 | authorization request with `redirect_uri=http://localhost:8081/api/v1/auth/callback` for client `ifp-portal-eu` | Keycloak refuses |
| K9 | password grant (`grant_type=password`) for any client | refused |
| K10 | client credentials for `sys-sample-dashboard` through the EU door | 200; `aud` holds both platform audiences; `ifp_system = sample-dashboard`; `iss` is the public issuer |
| K11 | client credentials with a wrong secret | 401 `invalid_client` / `unauthorized_client` |
| K12 | `nina.none` signs in | token has no `ifp_groups` entry of any known prefix; the portal shows "You have no working context" |
| K13 | sign in at the EU portal, then open the US portal | no second password prompt; two different cookies |
| K14 | sign out at the EU portal | the US portal's session ends within 300 seconds |
| K15 | operator check, not part of the automatic tests (it needs the temporary administrator of 9.5): remove `rob.risk` from `/mandates/M-EU-002` through `kcadm.sh`, then ask in `eu-m002` | refused `not_entitled` at the next question |
| K16 | **barrier** (the only two containers of a cell that share a network with Keycloak; the test is run inside each with `docker compose exec`, a small Python script using `httpx`): a password grant at `http://keycloak:8080/realms/master/protocol/openid-connect/token` with client `admin-cli`, user `admin` and the passwords `admin`, `demo-kc-admin`; `GET http://keycloak:8080/admin/realms` without a token; the same grant in realm `ifp` with `admin-cli` | refused each time (401 `invalid_grant` or `unauthorized_client`; 401); no administrator token can be obtained from inside a cell |
| K17 | **barrier**: the users of realm `master` after the first start (counted in `identity-db` with `docker compose exec identity-db psql`) | none |
| K16 | access token lifetime | a token older than 305 seconds is refused by the platform |

## Choices made here

- Entitlements are group paths only, in one claim `ifp_groups`; no user attributes, no realm
  roles (this follows `tokens.md`).
- The platform audience is made available by an **optional** client scope
  (`ifp-aud-platform-<cell>`) that the portal names in the exchange request, so that the sign-in
  token never carries the platform audience.
- Each portal client carries a mapper that adds its own id to `aud` (`aud-self`), because
  Keycloak exchanges only tokens that name the requesting client.
- No container reads the discovery document; addresses are built from `KEYCLOAK_ISSUER` and
  `KEYCLOAK_INTERNAL_URL`.
- User ids are derived from the user name (`uuid5`), so `sub` values survive a reset and tests
  can rely on them.
- Demo users have no e-mail address; the "verify profile" step is switched off so that sign-in
  shows no extra page.
- `sslRequired = none`, `bruteForceProtected = false`, refresh tokens not rotated: demo settings,
  stated as such.
- The realm's built-in `account`, `account-console`, `admin-cli` and `security-admin-console`
  clients are disabled.
- The realm file has a hand-written template and a rendered, committed result
  (`tools/render_realm.py`); there is no render job at start.
- The client attribute name `standard.token.exchange.enabled` and the behaviour of `audience`
  plus `scope` in an exchange are taken from Keycloak's documentation; tests K4 and K6 prove
  them on the pinned version.
- No standing Keycloak administrator: no bootstrap variables, no administrator password. A
  temporary one is made by an operator with Keycloak's `bootstrap-admin` command when needed.
- Only `portal` and `session-service` fetch keys from Keycloak; `ask-service` and
  `oversight-service` get the same key document from `session-service`.
