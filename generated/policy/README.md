# generated/policy

The policy bundle that the image `ifp/opa` holds. The layout is fixed in
`docs/contracts/generated-layout.md`, section 7.8.

```
generated/policy/
  data.json                 the policy data (the same bytes as bundle/data.json)
  bundle/
    .manifest               revision and roots ("ifp", "system")
    data.json               policy data under the key "ifp"
    ifp/session.rego        may this person open this session?
    ifp/query.rego          may this query run?
    ifp/build.rego          may this build be made?
    ifp/model.rego          which model routes may this content use?
    system/authz.rego       who may use OPA's own HTTP interface
```

## Skeleton: deny everything

Nothing is generated yet. The files here are a hand-written placeholder with the final
names and decision paths:

| Decision path | Value in the skeleton |
|---|---|
| `ifp/session/allow` | `false` |
| `ifp/query/allow` | `false` |
| `ifp/build/allow` | `false` |
| `ifp/model/routes` | `[]` (no route) |

Each `allow` has a default of `false`, so a caller always gets a value and never "undefined".
`data.json` holds an empty object under `ifp`. The revision in `.manifest` is
`skeleton-deny-all`.

`system/authz.rego` is already the real rule: OPA's interface answers health checks and
decisions under `data.ifp`, and refuses every write to policy or data.

## Later

The compiler writes these files from the policy sources. From then on they are generated:
change the sources and run the compiler, do not edit here. The files stay committed, so the
image builds without running the compiler.

## Tests

The tests are with the image: `deploy/images/opa/tests/`. Run them with

```
docker build -f deploy/images/opa/Dockerfile --target test .
```
