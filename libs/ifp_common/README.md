# ifp_common

The shared Python package of the in-house services. It is installed in the image
`ifp/python-base`, so every in-house Python image has it.

The contract for this package is `docs/contracts/tokens.md` (section 8 lists the functions).
Where this README and the contract differ, the section "Choices" says so.

## What a service uses

Import from the module, not from the package: `from ifp_common.assertion import make_assertion`.
Names that start with `_` are internal.

### Settings, logs, errors, ids, health, the app

| Function | Example |
|---|---|
| `settings.load(Model)` | `settings = ifp_settings.load(Settings)` - stops the start with a message that names every missing or wrong variable |
| `settings.db_password(role)` | `db_password("session_app")` reads `IFP_PW_SESSION_APP` |
| `logging.log_event(event, level="info", ids=None, **detail)` | `log_event("build_done", ids={"build_id": b}, rows=120)` |
| `logging.setup_logging()` | called by `create_app`; a job calls it first |
| `errors.IfpError(status, code, message, audit_ref=None)` | `raise IfpError(403, "policy_denied", "Not allowed.")` |
| `errors.error_body(code, message, audit_ref=None)` | `{"error": {"code": ..., "message": ..., "audit_ref": ...}}` |
| `errors.install_error_handlers(app)` | every failure of the app gets the standard body |
| `ids.new_id(prefix)`, `ids.is_id(value, prefix)` | `new_id("ses")` gives `ses_` + 32 hex |
| `ids.new_request_id()`, `ids.is_request_id(value)` | 32 hex |
| `clock.now()`, `clock.ts(dt)` | `ts(now())` gives `2026-12-21T09:15:00Z`; tests freeze it with `clock.freeze(dt)` |
| `request_id.current_request_id()` | the id of the request being handled |
| `health.health_router(ready_checks=None, informational=frozenset())` | `GET /healthz`, `GET /readyz` |
| `app.create_app(settings, ready_checks=None, informational=frozenset())` | `app = create_app(settings, ready_checks={"db": db_ok})` |
| `stub.create_stub_app(settings)`, `stub.run_stub_job(settings)` | the skeleton stubs |
| `serve.serve(application, host="0.0.0.0", port=8000, lifespan="auto")` | `CMD ["python", "-m", "ifp_common.serve", "app.main:app"]` - the start of every HTTP service; a stop by SIGTERM ends with exit code 0 after the shutdown code ran |

`informational` names ready checks that are reported but never turn `/readyz` to 503.

A service is not started with the command `uvicorn`: after its clean shutdown Uvicorn sends itself
the signal again, and the process ends as "killed" (exit code 143). The launcher sets its own
SIGTERM handler first, so the same stop ends with exit code 0.

### Keys (`ifp_common.keys`)

A service mounts its keys folder (`IFP_KEYS_DIR`, default `/run/ifp/keys`) with two parts:
`own/` (its private folder, files of mode 0400) and `public/` (`keys.json` and
`<use>/<identity>.pub`, mode 0444). This is the layout that `keys-init` writes.

| Function | Example |
|---|---|
| `KeySet.load(keys_dir=None, cell=None)` | `keyset = KeySet.load()` - the public keys of this cell |
| `load_keysets(keys_dir=None)` | xregion-broker only: `{"eu": KeySet, "us": KeySet}` from `<keys_dir>/<cell>/public` |
| `cell_keys_dir(cell, keys_dir=None)` | xregion-broker only: `<keys_dir>/us`, which holds `own/` and `public/` of that cell |
| `keyset.public_key(kid)` | `keyset.public_key("eu.query-api.envelope")`; unknown: 401 `key_unknown` |
| `keyset.identities(use)` | `keyset.identities("assertion")` |
| `load_private_key(name, keys_dir=None)` | `load_private_key("assertion")` reads `own/assertion.key` |
| `load_secret(name, keys_dir=None)` | `load_secret("question-hash")` gives 32 bytes from `own/question-hash.key` |
| `parse_kid(kid)`, `make_kid(cell, identity, use)` | `make_kid("eu", "query-api", "envelope")` |

A file is refused (`KeyFileError`, which names the file and never its content) when it is
not a regular file, is too large, belongs to a user that is neither uid 10001 nor the user
of the process, is a private file with any mode but 0400, is a public file that anyone can
write or execute (or has a special bit), is not one whole PEM block of an Ed25519 key, or -
for a secret - is not unpadded base64url of exactly 32 bytes. A public key file that was
replaced by rename is picked up at its next use. A key id that is not in `keys.json` makes
the library read `keys.json` again, at most once in 5 seconds.

### Keyed hashes (`ifp_common.hashes`)

| Function | Example |
|---|---|
| `keyed_hash(key, data)` | `keyed_hash(key, b"bytes")` - HMAC-SHA256, unpadded base64url (43 characters) |
| `question_hash(key, question)` | `question_hash(load_secret("question-hash"), text)` - the claim `qh` |
| `person_ref(key, sub)` | `person_ref(key, "person:7d0c...")` - a stable reference to a person without the id |
| `chain_hash(key, prev_hash, event)` | `chain_hash(load_secret("chain"), ZERO_HASH, event)` - 64 hex; the audit chain |
| `same(a, b)` | `same(claims.qh, question_hash(key, text))` - compares two hashes in constant time |

A key shorter than 32 bytes is refused. Compare a hash that came from outside with `same`,
never with `==`. A text that is not valid Unicode (half a surrogate pair from JSON) has no
hash: `ValueError`.

### Service assertions (`ifp_common.assertion`)

| Function | Example |
|---|---|
| `make_assertion(audience, method, path, cell=None)` | `token = make_assertion("session-service", "POST", "/v1/sessions")` |
| `verify_assertion(token, method, path, keyset)` | `caller = verify_assertion(token, "POST", "/v1/sessions", keyset)` - checks 1 to 7 |
| `check_allowed(caller, allowed)` | `check_allowed(caller, ("ask-service", "agent-*"))` - check 8, 403 `caller_not_allowed` |
| `require_caller(*allowed)` | `caller: Caller = Depends(require_caller("agent-risk-*"))` |

An assertion is for one request: one audience, one method, one path, 60 seconds, one use.
`Caller` has `identity`, `jti` and `cell` (the cell of the key that signed: the caller's
cell). A lone `"*"` is not an allowed list. An assertion longer than 2048 characters is not
made (`ValueError`), because no verifier takes it.

Calls to and from `xregion-broker` (api/xregion-broker.md, 5.1). The key id names the cell
of the key; the claim `cell` names the cell of the called service:

| Who | Call | Key id | Claim `cell` |
|---|---|---|---|
| a service of a cell, to the broker | `make_assertion("xregion-broker", "POST", "/v1/legs", cell="global")` | `eu.ask-service.assertion` | `global` |
| the broker, to a service of a cell | `make_assertion("session-service", "POST", path, cell="us")` | `us.xregion-broker.assertion` | `us` |
| the broker, checking a caller | `verify_assertion(token, method, path, load_keysets())` | of either cell | must be `global` |

The broker's keys folder holds `<cell>/own` and `<cell>/public` for both cells. A service of
a cell cannot make an assertion for the other cell, and accepts only keys of its own cell.

### Session and approval tokens (`ifp_common.session`)

| Function | Example |
|---|---|
| `sign_session_token(claims, scopes=None)` | session-service only: `token = sign_session_token(claims)` |
| `verify_session_token(token, audience, keyset, caller=None, scopes=None)` | `claims = verify_session_token(token, "query-api", keyset, caller)` - checks 1 to 6 |
| `require_open(claims, session_client)` | `await require_open(claims, client)` - check 7, asks session-service |
| `require_session(audience, check_open=False)` | `session: SessionClaims = Depends(require_session("query-api", check_open=True))` |
| `sign_approval_token(claims)` | session-service only |
| `verify_approval_token(token, audience, keyset)` | `claims = verify_approval_token(token, "registry-api", keyset)`; every failure: 403 `approval_invalid` |

`SessionClaims` carries the claims as fields (`sid`, `sub`, `wall_scope`, `walls`,
`all_walls`, `purpose`, `run`, ...) and `sees(row_walls)`.

`sign_session_token` refuses (ValueError) to build a token that breaks a rule of
tokens.md, 3.2. In particular `wall_scope` is one registered scope id, and `walls` are
exactly the walls of that one scope: a token for two wall scopes cannot be built, under
one name or two. `verify_session_token` refuses such a token too when it is built by hand.

Both read the registered scopes from the policy data of the image
(`/app/generated/policy/data.json`) when `scopes` is not given. This is the default, and it
fails closed: in an image without that file nothing is signed and no token is accepted
(`PolicyDataError`, a 500 whose text names the file). generated-layout.md, 7.1, gives no
policy data to the images `ifp/audit-service`, `ifp/catalog-api` and `ifp/ontop`, whose
services accept session tokens. Such a service says so:
`verify_session_token(..., scopes=walls.NOT_HELD)`, or `app.state.wall_scopes = NOT_HELD`.
Then, and only then, the `walls` of a token are not compared with the registered scope;
every other rule still holds.

`require_session` is for the services of a cell. `xregion-broker` checks the home session
token itself (api/xregion-broker.md, 5.3):
`verify_session_token(token, "query-api", keysets[caller.cell], caller, cell=caller.cell)`.

### Keycloak tokens (`ifp_common.keycloak`)

The check of tokens.md, 2.5, used by the four services that accept a Keycloak token.

| Function | Example |
|---|---|
| `KeycloakVerifier(issuer, jwks_source, audience, allowed_azp, cache_seconds=600)` | session-service: `KeycloakVerifier("http://localhost:8082/realms/ifp", "http://keycloak:8080", "ifp-platform-eu", ["ifp-portal-eu", "sys-sample-dashboard"])` |
| `await verifier.verify(token, allowed_azp=None)` | `KeycloakClaims` (`sub`, `azp`, `preferred_username`, `name`, `auth_time`, `exp`, `groups`, `system`, `raw`) |
| `await verifier.jwks(force=False)` | the JWKS as Keycloak hands it out (session-service's `GET /v1/keycloak/jwks`) |
| `session_service_jwks(url, signer=None)` | ask-service, oversight-service: `KeycloakVerifier(issuer, session_service_jwks("http://session-service-eu:8000"), ...)` |
| `entitlements_from_claims(claims)` | `Entitlements(roles, regions, mandates, restricted_lists, walls)`; `.as_dict()` is the object of tokens.md, 2.4 and the policy input |
| `require_fresh_sign_in(claims, max_age_seconds=900)` | 403 `fresh_sign_in_required` |
| `require_person(allowed_azp=None)` | FastAPI dependency; reads `app.state.keycloak` |

Order of the checks: present (401 `unauthenticated`); RS256 signature against the JWKS,
`iss` equal to the setting, `exp` with 5 s leeway (401 `keycloak_token_invalid`, the log
line `keycloak_token_check_failed` says which: `signature`, `issuer`, `expired`, ...);
`aud` contains the platform audience (401 `keycloak_wrong_audience`); `azp` allowed (403
`keycloak_client_not_allowed`). The JWKS is kept `cache_seconds` and read again once on an
unknown key id, at most once every 10 seconds; an older JWKS is not used, so Keycloak away
for longer than that is 503 `identity_unavailable`. A token may be up to 16 KiB (a person
in about 200 groups has one of about 7 KB). `require_person` checks the service assertion of
the request first, and audits a refused token as `call.refused` where `app.state.audit` is set.

### Envelopes (`ifp_common.envelope`)

| Function | Example |
|---|---|
| `canonical_json(obj)` | `canonical_json({"b": 1, "a": "x"})` gives `b'{"a":"x","b":1}'`; a float is a TypeError |
| `sha256_ref(data)` | `sha256_ref(file_bytes)` gives `"sha256:" + 64 hex` |
| `sign_envelope(body)` | query API instances only: `envelope = sign_envelope(body)` |
| `verify_envelope(envelope, keyset, signer=None, session_id=..., run_id=...)` | `body = verify_envelope(e, keyset, signer="query-api", session_id=s.sid, run_id=s.run)` |

Failure: 422 `envelope_invalid`; another session or run: 403 `envelope_foreign_session`.
"Do not compare" is the marker `NOT_CHECKED` (the default), never `None`: `session_id=None`
or `run_id=None` is compared like any value. A text that is not valid Unicode has no
canonical form: such an envelope is `envelope_invalid`, such a body is not signed.

### Calls to other services (`ifp_common.http`, `ifp_common.audit`)

| Function | Example |
|---|---|
| `service_client(audience, base_url, timeout=10.0, cell=None)` | `client = service_client("session-service", "http://session-service-eu:8000")` |
| `client.request(method, path, json=None, bearer=None, approval=None, params=None)` | `response = await client.request("GET", "/v1/sessions/" + sid + "/state")` |
| `client.pass_on(response)` | returns a 2xx answer; raises an error answer as `IfpError` with the same status and body |
| `AuditClient(base_url, timeout=5.0)` | `audit = AuditClient("http://audit-service-eu:8000")` |
| `audit.opened(event_type, ...)` | `ref = await audit.opened("query.opened", session_token=token)` |
| `audit.closed(opened_ref, event_type, ...)` | `await audit.closed(ref, "query.closed", fields={"fact_count": 1})` |
| `audit.event(event_type, ...)` | `await audit.event("call.refused", outcome="refused", reason_code="policy_denied")` |
| `audit.event_receipt(event_type, ...)` | as `event`, returns the receipt: `event_id`, `seq`, `event_time`, `payload_refs` |
| `audit.release_loaded(release)` | `await audit.release_loaded(load_release())` |
| `build_event(event_type, ...)` (module `audit`) | the checked request body of `POST /v1/events` |
| `release.load_release(path)` | reads `generated/release.json` |

Every request carries a fresh assertion and the request id. A callee that cannot be reached
raises 503 `<callee>_unavailable`. A redirect is never followed; `pass_on` counts it, like
every answer that is neither a success nor an error, as `<callee>_unavailable`.

`cell` is the cell of the called service when it is not the caller's own:
`service_client("xregion-broker", url, cell="global")` in a cell, and
`service_client("session-service", url_us, cell="us")` in the broker.

The audit rule is "write or refuse": every method of `AuditClient` returns the id of a
stored event or raises `IfpError(503, "audit_unavailable")`. A failed try is repeated once
with the same idempotency key. "fields" may hold numbers, true/false, null and short codes
without spaces; text belongs in a payload.

### Wall sets (`ifp_common.walls`)

| Function | Example |
|---|---|
| `visible(row_walls, scope_walls, all_walls=False)` | `visible(["M-EU-001"], ["M-EU-001", "M-EU-002"])` is True |
| `WallScopes.load(path=None)` | reads `/app/generated/policy/data.json` |
| `WallScopes.from_policy_data(data)` | from the parsed file |
| `scopes.walls_of(scope_id)` | `scopes.walls_of("eu-m001")` gives `{"M-EU-001"}`; `"eu-all"`: every wall of the cell |
| `scopes.sees(scope_id, row_walls)` | `scopes.sees("eu-m001", row["walls"])` |
| `scopes.get(scope_id)` | a `WallScope`: `id`, `slug`, `cell`, `region`, `walls`, `all_walls`, `sees()`, `token_walls()` |
| `default_scopes()` | the scopes of the image, read once; `PolicyDataError` if the file is missing or wrong |
| `NOT_HELD` | the word of a service whose image holds no policy data (see "Session and approval tokens") |

The rule: a row is visible only if every wall of the row is in the scope. A row whose walls
are unknown (`None`) is never visible. A text where a set is expected is a TypeError. An
unknown scope name is an error (`UnknownWallScope`), not an empty set.

### Migrations (`ifp_common.migrate`)

| Function | Example |
|---|---|
| `apply_migrations(host=, dbname=, user=, password=, folder=, lock_key=, schema=None)` | `apply_migrations(host="audit-db-eu", dbname="audit", user="audit_owner", password=db_password("audit_owner"), folder="/app/migrations", lock_key=7801, schema="aud")` |

Files are named `NNNN_<name>.sql`. Each runs once, in one transaction with its row in the
table `schema_migration (version, name, checksum, applied_at)`. The whole run holds one
PostgreSQL advisory lock, so a second instance waits and then finds nothing to do. A file
that was changed, renamed or removed after it was applied stops the start with a
`MigrationError` that names the file.

### Query templates, decimals, test questions (`ifp_common.templates`, `ifp_common.decimals`, `ifp_common.questions`)

| Function | Example |
|---|---|
| `templates.fill(template, parameters, platform_values)` | the query text of a compiled template (`generated-layout.md`, 7.5); every value by its encoder (4.4); a refused value is `ValueError` |
| `templates.encode(parameter, value)` | one typed literal: `<https://ifp.example/id/fund/FND-GL-0001>`, `"4.5"^^<...#decimal>` |
| `decimals.fixed(value, scale)` | `fixed("4.50", 1)` gives `"4.5"`; half up, away from zero; a float is `TypeError` |
| `questions.holds_here(entry, cell, scope_slug)` | is a test question for this cell and scope? |
| `questions.fill_cell(entry, cell)` | `{cell}` and `{CELL}` filled |
| `questions.matches(entry, rows, template)` | `[]` when the SPARQL rows hold what the entry expects; otherwise short codes such as `"fact 2: no row"`, never a value |

Used by the projection builder's publish tests (branch 16) and by the query API (branch 18), so
a test question and a served question build the same query.

### The Cypher parser (`ifp_common.cypher`, branch 43)

A syntax tree for the closed read-only subset of Neo4j 5 Cypher (drawing 07). The schema
compiler's checker uses it for team templates, and the steward-mode supervisor (branch 46) uses
it as guard 1, the closed clause list. It imports only the standard library and nothing else of
this package, so it can be imported on its own.

| Function | Example |
|---|---|
| `parse(text)` | `tree = parse("MATCH (i:Issuer {id: $issuer}) RETURN i.name AS name")`; raises `CypherRefused` (code `clause_not_allowed`: CREATE, INSERT, MERGE, SET, DELETE, DETACH, NODETACH, REMOVE, FOREACH, LOAD CSV, CALL {}, USE, SHOW, TERMINATE, FINISH, UNION, EXPLAIN, PROFILE, CYPHER, every administration command, path selectors and modes, map projections; `procedure_not_allowed`: CALL followed by a procedure name) or `CypherSyntaxError` (code `cypher_syntax`: anything the grammar does not know) |
| `render(tree)` | the canonical text of the tree, one clause per line: names quoted, strings escaped, parentheses from the tree. A comment or a second statement of the input never survives into it, so the text that runs can be the text that was checked |
| `walk(tree)`, `nodes` | every node of the tree, depth first; the node classes (`Match`, `With`, `Unwind`, `Return`, `Pattern`, `NodePattern`, `RelPattern`, `QuantifiedPath`, `FuncCall`, `Subquery`, `PatternComp`, ...) |
| `function_refusal(call)` | `None` when team text may call the function (the function table of `generated-layout.md` 4.4), else `(code, reason)`: `function_not_allowed`, `compiler_only_function` (`gds.graph.project`, `gds.util.asNode`, `gds.util.asNodes`, `gds.similarity.jaccard`, `gds.similarity.cosine`), `procedure_not_allowed` (a GDS procedure name) |
| `TEAM_FUNCTIONS`, `PATH_FUNCTIONS`, `TEAM_CLAUSES`, `STEWARD_CLAUSES`, `GDS_PROCEDURES`, `GDS_FUNCTIONS`, `SLOT_ALLOWLIST` | the closed lists, by name, lower case, no wildcard; `SLOT_ALLOWLIST` equals `dbms.security.procedures.allowlist` of the slot (CMP-64) |

The grammar: MATCH and OPTIONAL MATCH (with WHERE), WITH (DISTINCT, ORDER BY, SKIP, LIMIT,
WHERE), UNWIND, RETURN (DISTINCT, ORDER BY, SKIP, LIMIT); one statement that ends with RETURN.
Patterns with labels `:A:B`, types `:A|B`, variable lengths, quantifiers, quantified path patterns
between node patterns, `shortestPath` and `allShortestPaths`. Expressions as Neo4j 5 has them, with
COUNT {}, EXISTS {}, COLLECT {}, list and pattern comprehensions, CASE, `all/any/none/single` and
`reduce`. Refused although Neo4j has them (fail closed): label expressions (`|`, `&`, `!`, `%`),
inline WHERE in a pattern, path selectors and match modes, map projections, `!=`, `||`, chained
comparisons, `IS ::`, hex and octal numbers, names outside ASCII without quotes, and many keywords
as variable names. Nesting is limited to 40 levels and a text to 100,000 characters.

Grammar source: written for this platform from the openCypher 9 grammar (openCypher
Implementers Group, Apache License 2.0) and the Neo4j 5 Cypher Manual for the forms openCypher 9
lacks; no grammar file or generated parser is copied, so no third-party licence comes with it.
Why not a generated parser: the openCypher ANTLR grammar knows neither COUNT {} nor quantified
path patterns, Neo4j's own Cypher 5 grammar is GPLv3 and Java, and an ANTLR runtime would add a
dependency to every image; a hand-written parser of only the allowed subset refuses everything
else by construction, which is what a closed allow-list needs.

## Rules the package keeps

- Settings come from environment variables only. An empty value counts as not set.
- One signature algorithm exists in the code: EdDSA (Ed25519). The header of a token must
  be exactly `alg`, `typ`, `kid`. `none`, `HS256` and every other name are refused before
  any key is looked at. The token type (`typ`) and the use of the key (`kid`) must fit: an
  assertion key cannot sign a session token or an envelope.
- A check that cannot be made refuses. Examples: session state unknown, key file
  unreadable, audit service silent.
- A log line never holds a body, a token, or the text of an exception. `log_event` drops
  the fields `question`, `answer`, `prompt`, `facts`, `fact`, `fact_values`, `statement`,
  `token`, `password`, `secret`, `authorization` and writes a warning `log_field_dropped`.
- A refused credential is logged (`assertion_refused`, `session_refused`) with the claimed
  issuer, the audience and the code. Where the app has `app.state.audit`, it is also
  written to the audit trail as `call.refused`.
- A module loads only what it needs. `keys`, `hashes`, `assertion`, `session`, `envelope`,
  `walls`, `release` and `migrate` load no FastAPI, pydantic, httpx or psycopg (`migrate`
  loads psycopg when it connects). `settings` loads pydantic; `http` and `audit` load httpx;
  `app` and `deps` load FastAPI. So a job does not load FastAPI.

## What the FastAPI dependencies read from the app

```python
app = create_app(settings)                      # sets app.state.settings
app.state.keyset = KeySet.load()                # loaded at first use if left out
app.state.wall_scopes = default_scopes()        # read at first use if left out; NOT_HELD: see above
app.state.session_client = service_client("session-service", settings.session_url)  # for check_open
app.state.audit = AuditClient(settings.audit_url)   # optional: refusals are audited
app.state.keysets = load_keysets()              # xregion-broker only; loaded at first use if left out
```

The assertion of a request is checked once, whichever dependency asks first. A session
token is never accepted without a checked assertion.

Every session token is checked against the registered wall scopes. A service does not have
to switch this on, and cannot leave it out by forgetting: without `app.state.wall_scopes`
the policy data of the image is read, and without policy data every session is refused.

A route with `require_session` needs a `require_caller` too (on the function, on its
router, or inside one of its dependencies). Without one the route refuses every caller with
403 `caller_not_allowed` and logs the error `route_without_allow_list`: a session token
says nothing about which service may present it on this path (tokens.md, 1.2, check 8).

## Choices

Places where a contract was silent or said two things. Each is also reported as a contract
gap.

1. **Assertion age.** The test plan (LIB-05) says an assertion is refused after 61 seconds.
   tokens.md gives 5 seconds of leeway on every time check and keeps one-time ids for 70
   seconds. The code follows tokens.md: accepted until `exp` + 5 s (65 s after issue),
   refused from 66 s; an `iat` up to 5 s in the future is accepted.
2. **`wrong_cell`.** tokens.md checks the signature before the cell. A token of the other
   cell can never pass the signature check here, because its key is not held. So a token
   whose well-formed key id names the other cell is refused with 403 `wrong_cell` before
   the signature is looked at. For approval tokens it is `approval_invalid`.
3. **Person reference.** No contract defines a keyed hash for a person. `person_ref` is
   the keyed hash of the text `person:<sub>`.
4. **The all-walls scope in `data.json`.** The documented shape has no mark for it. The
   scope `<cell>-all` is the all-walls scope (tokens.md, 3.2, rule 5); its wall set is
   every wall registered for the cell. An entry `all_walls` that says otherwise is refused.
5. **`sign_session_token(claims, scopes=None)`** and **`verify_session_token(...,
   scopes=None)`** take the registered scopes, which the contract's signatures do not show.
   Without them "one wall scope only" could not be checked against the real wall sets.
   Default on both sides: the policy data of the image; no policy data, no token. The
   checker's way out for an image without policy data is the explicit `NOT_HELD`.
   tokens.md, 3.3, has no check "the walls are the walls of the named scope"; the test plan
   (LIB-10) asks for it.
6. **`verify_envelope`** uses the marker `NOT_CHECKED` for "do not compare", where
   tokens.md, 8.9, writes `None`: a run id of `None` is a real value (a session without a
   run). The same holds for `session_id`: `None` is compared and so refuses.
7. **Wall scope ids** are `<cell>-` plus 1 to 40 lower-case letters, digits or underscores.
   The contracts give no grammar; a dash inside the slug is refused.
8. **Audit `fields` depth.** "At most three levels" is read as three levels of lists or
   objects below `fields`.
9. **Key replacement.** tokens.md says keys are not rotated; the test plan (LIB-23) asks
   that a replaced file is picked up. Public key files are checked for change at each use.
10. **Error for a callee's odd answer.** `pass_on` turns an error answer without the
    standard body, and a redirect, into 503 `<callee>_unavailable`; no new code was added.
11. **Two cells in an assertion.** tokens.md, 1.1 and 8.5, know one cell (`eu` or `us`);
    api/xregion-broker.md, 5.1, needs two: the cell of the key in the key id and the cell
    of the called service in the claim, which may be `global`. The code follows the broker's
    contract. `make_assertion(..., cell=)` is always the called service's cell. The broker's
    key folders are read below `IFP_KEYS_DIR` (the broker's contract names `XR_KEYS_DIR`;
    both default to `/run/ifp/keys`), or below the `keys_dir` the broker passes.
12. **A route without an allow-list** refuses every caller (see above). tokens.md, 1.2,
    makes check 8 part of every call; `require_session` alone would have skipped it.
13. **Key file modes and owner.** tokens.md, 1.4, states them (0400, 0444, uid 10001) but
    not whether a reader enforces them. The reader does: see "Keys". A file of the user the
    process runs as is also taken, so that a job or a test can read what it wrote itself.
14. **`hashes.same`** is not in the contracts. It is there so that no service compares a
    keyed hash with `==`.

## Not yet

- `ServiceClient.stream()` for Server-Sent Events.
- `AuditClient` covers `POST /v1/events` only. The other paths of audit-service are called
  with `service_client("audit-service", ...)`.
- The one-time ids of assertions are kept in the memory of one process. A service with
  several worker processes would need a shared store; the contracts run one worker.

## Build and test

Run from the repository root. Only Docker is needed.

```
docker build -f deploy/images/python-base/Dockerfile --target test .
```

This builds the base image and runs the unit tests of `tests/` while it builds: 815 cases,
of which the 9 database cases are skipped; 15 to 25 seconds*. Test names carry the case id
of `docs/test-plans/shared-library.md` (`test_lib_05_...` is LIB-05).

The database cases (LIB-18 to LIB-20 on a real PostgreSQL) run in a throw-away Compose
project: a PostgreSQL and the test stage of the base image, no published port.

```
docker compose -p libtest -f libs/ifp_common/compose.test.yaml up --build --abort-on-container-exit --exit-code-from tests
docker compose -p libtest -f libs/ifp_common/compose.test.yaml down --volumes --rmi local
```

The first command ends with `9 passed` and exit code 0 (about 10 seconds of tests*). The
second removes the containers, the network, the volume and the test image. Pick another
name after `-p` if `libtest` is taken.

The same cases also run without a database, against a store in memory
(`tests/test_lib_18_20_migrate.py`), in the test stage.

## Files

- `pyproject.toml`: the package. It is built as a wheel inside the base image build.
- `requirements.txt`: the run-time packages of every in-house Python image, each pinned.
- `requirements-test.txt`: the test-only packages (pytest), each pinned.
- `compose.test.yaml`: the database tests.
- `ifp_common/`: the code.
- `tests/`: the unit tests.

## Known

- The test client of Starlette prints one warning: it says the use of httpx there is
  deprecated. The contracts name httpx, so it stays. The tests pass.
- FastAPI pulls in `opentelemetry-api`. Nothing uses it yet.
- PyJWT is installed (the contracts name it) but the library does not import it: tokens
  are read and written by a small strict module on top of `cryptography`. The tests use
  PyJWT to cross-check that the tokens are standard.
- Memory: importing `ifp_common.assertion` peaks at about 31 MiB of resident memory,
  `ifp_common.audit` at about 38 MiB*. Much of it is shared library pages. A container with
  a 32 MiB limit that signs and posts should be measured before it is relied on.

\* Measured once on one machine.
