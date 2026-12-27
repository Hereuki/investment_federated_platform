# Test plan - Keycloak realm (and its database)

| | |
|---|---|
| Element | `keycloak` with the committed demo realm, and `identity-db`. Keycloak says who a person is and what they are entitled to |
| Folder | `deploy/images/keycloak/` (the realm file and the derived image) |
| Design | sections 2.1, 4.1, 4.3, 7.2, 7.3, 7.4; owner's answer on sign-in and entitlements |
| Enforcement | the source of entitlements; it enforces nothing about data itself |

## What it must do

1. Import the committed realm at first start: demo users for every job role in each cell; groups per mandate
   and per restricted list; regions; client applications for the two portals and for each registered system.
2. Put the entitlements into signed claims of the token: job roles, mandates, restricted lists, regions.
3. Support the authorization-code sign-in with PKCE for the portals, token refresh, the standard token
   exchange that narrows a token to one cell, and client credentials for registered systems.
4. Issue access tokens that live 5 minutes.
5. Report healthy only after the realm is imported (`KC_HEALTH_ENABLED=true`, probe on the management port).
6. Use fixed demo secrets, so that a later start never disagrees with what `identity-db` already holds.
7. Be connectable to a company directory later, with nothing else changing.

## What it must refuse

- Its admin console and management port to the host (the front door does not forward them).
- A token for a client that is not registered; a token exchange towards a cell the client is not allowed.
- Sign-in with a wrong password; a redirect address that is not one of the two portals'.
- Direct calls from platform services other than the portal (its own network) and the session service (its
  own network).

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| KCK-01 | L1 | Check the realm file: it parses; every demo user has a role, a cell and at least one group or the "no wall" context; no real e-mail addresses or names of real people | Pass | hand-over, repository rules |
| KCK-02 | L1 | Check the realm against `policy/`: every mandate and restricted list named in a group exists as a registered wall; every job role exists in the role-to-agent table | Pass | design 4.3 |
| KCK-03 | L2 | Start Keycloak with an empty `identity-db` | The realm is imported; the health probe turns healthy only afterwards | fix H3 |
| KCK-04 | L2 | Restart with the existing database | No re-import error; the same client secrets still work | review 1 finding 1.8 |
| KCK-05 | L2 | Sign in as each demo user (password grant enabled for the test client only, or the code flow by script) | A token whose claims list exactly that user's job roles, mandates, restricted lists and regions | owner's answer on entitlements |
| KCK-06 | L2 | Read the access token's lifetime | 5 minutes | fix D5 |
| KCK-07 | L2 | Token exchange for the EU cell; present the result to a US-audience check | Accepted for EU; refused for US | design 4.2 step 2 |
| KCK-08 | L2 | Client credentials of the registered sample system; of an unknown client | A token; a refusal | decision D13 |
| KCK-09 | L2 | Code flow with a redirect address that is not a portal's | Refused | design 4.1 |
| KCK-10 | L2 | A user in 200 groups (a test user added by script) | Sign-in works; the token is accepted by the session service; its size is recorded | risk 10 |
| KCK-11 | L3 | Remove a user's mandate group; ask a question after the token has ended | The context is no longer offered; a question in it is refused | fix D5, design 4.3 |
| KCK-12 | L4 | From the host: the admin console and the management port | Not reachable | fix C8 |
| KCK-13 | L4 | From `portal-eu`: reach `session-service-eu` through Keycloak's networks | No route: the portal and the session service meet Keycloak on different networks | fix C5 |
| KCK-14 | L4 | From an agent container, `query-api`, `llm-gateway`: resolve `keycloak` | No route | design 5.4 |
| KCK-15 | L4 | From any container but `keycloak`: connect to `identity-db` | No route | design 7.2 |
| KCK-16 | L4 | The same person signs in to the EU and then the US portal | No second password is asked; each portal has its own session | design 6.3 |
| KCK-17 | L4 | The demo logins printed by `welcome` | Each one signs in | owner's hand-over rule |
| KCK-18 | L2 | Two compliance officers and one steward exist per cell | Yes: two-person approvals can be shown | decision Q3, fix D5 |
| KCK-19 | L1 | The realm's languages and the theme's French words | Internationalisation on, locales `en` and `fr`, English by default; `messages_fr.properties` has every key of `messages_en.properties`, each in French | web.md 4.4 (branch 56a) |

## Test data

- The committed realm file; `policy/` wall and role tables.
- A PostgreSQL with `IFP_DB_ROLE` of the identity server.

## How to run

```
docker build -f deploy/images/keycloak/Dockerfile --target test .     # L1: KCK-01, KCK-02, files of KCK-12, KCK-18
sh deploy/images/keycloak/tests/l2.sh                                  # L2: KCK-03 to KCK-10, KCK-18, host half of KCK-12
sh deploy/images/keycloak/tests/stack.sh                               # L3/L4 on the running platform: KCK-11 to KCK-17
```

KCK-01 and KCK-02 are checks of files and run with no Keycloak at all. Which case is where,
and which ones are expected to fail until a later branch: `deploy/images/keycloak/TESTPLAN.md`.

**Known gap, on purpose:** changes made by a Keycloak administrator are not in the audit chain in this build
(`docs/design/left-out.md`).
