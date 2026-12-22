# generated/policy

The policy bundle that the image `ifp/opa` holds, and the policy data every image that checks
session tokens holds at `/app/generated/policy/data.json`. Layout:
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

Generated from `policy/` and the agent and system contracts. Do not edit here: change the
sources and render again (`policy/README.md`). The files stay committed, so the images build
without rendering.
