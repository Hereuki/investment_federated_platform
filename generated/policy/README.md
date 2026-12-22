# generated/policy

The policy bundle that the image `ifp/opa` holds, and the same policy data for the Python
services. The layout is fixed in `docs/contracts/generated-layout.md`, section 7.8.

```
generated/policy/
  data.json                 the policy data (the same bytes as bundle/data.json)
  bundle/
    .manifest               revision (the policy fingerprint) and roots ("ifp", "system")
    data.json               policy data under the key "ifp"
    ifp/session.rego        may this person open this session?
    ifp/query.rego          may this query run?
    ifp/build.rego          may this build be made?
    ifp/model.rego          which model routes may this content use?
    system/authz.rego       who may use OPA's own HTTP interface
```

Written by the schema compiler (`compiler/`), which calls the policy's own renderer,
`policy/render_bundle.py`: do not edit here; change `policy/` (or a contract) and compile again
(`compiler/README.md`). The files stay committed, so the image builds without running the
compiler.

- `data.json`: the walls, wall scopes, standing builds, role table, purposes, model routing and
  the nine caps of `policy/`, and every contract of `agents/` and `systems/`. Sorted keys, a
  two-space indent, ASCII only, a final newline.
- The rules are `policy/rego/<name>.rego`, copied unchanged (not the `_test.rego` files).
- The revision in `.manifest` is `"sha256:"` + the SHA-256 of the sorted lines
  `"policy/<path> <file sha256>\n"` over every file here except `.manifest`. It is the `policy`
  part of `generated/release.json`; the compiler refuses to write a release where they differ.

## Tests

The rules and the rendered bundle are tested with the image:

```
docker build -f deploy/images/opa/Dockerfile --target test .
```

That stage also checks that these files equal a fresh render of `policy/`. The compiler's own
check (`docker build --target test -f compiler/Dockerfile .`) does the same as part of
"generated/ is current".
