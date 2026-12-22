# generated/policy

The policy bundle that the image `ifp/opa` holds, and the same policy data for the Python
services. The layout is fixed in `docs/contracts/generated-layout.md`, section 7.8.

```
generated/policy/
  data.json                 the policy data (the same bytes as bundle/data.json)
  bundle/
    .manifest               revision (the "policy" part of release.json) and roots ("ifp", "system")
    data.json               policy data under the key "ifp"
    ifp/session.rego        may this person open this session?
    ifp/query.rego          may this query run?
    ifp/build.rego          may this build be made?
    ifp/model.rego          which model routes may this content use?
    system/authz.rego       who may use OPA's own HTTP interface
```

Written by the schema compiler (`compiler/`): do not edit here; change the sources and compile
again (`compiler/README.md`). The files stay committed, so the image builds without running the
compiler.

## Where the content comes from today

`data.json` is the real policy data: the walls, wall scopes, standing builds, role table,
purposes, model routing and the nine caps of `generated-layout.md`, section 5, and every contract.

Branch 07 (`feat/policy-opa-bundle`) writes the sources, `policy/`. Until it is merged the
compiler reads its bootstrap copy, `compiler/bootstrap/policy/`, which holds the YAML exactly as
section 5 writes it and the deny-all rules of the skeleton. So the decisions are still the
skeleton's:

| Decision path | Value until branch 07 |
|---|---|
| `ifp/session/allow` | `false` |
| `ifp/query/allow` | `false` |
| `ifp/build/allow` | `false` |
| `ifp/model/routes` | `[]` (no route) |

`system/authz.rego` is already the real rule: OPA's interface answers health checks and
decisions under `data.ifp`, and refuses every write to policy or data.

## Tests

The tests are with the image: `deploy/images/opa/tests/`. Run them with

```
docker build -f deploy/images/opa/Dockerfile --target test .
```
