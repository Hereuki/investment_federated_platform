# policy

The policy sources (`docs/contracts/generated-layout.md`, section 5): walls, wall scopes and
standing builds, roles, purposes, model routing, caps, and the OPA rules in `rego/`.

## Render

The compiler (plan branch 08) does not exist yet. `render_policy.py` is its stand-in for the
policy step: it writes `generated/policy/data.json` and `generated/policy/bundle/` from these
files and from the `contract.yaml` files of `agents/` and `systems/`.

```
docker build -f policy/render.Dockerfile --target out --output type=local,dest=generated/policy .
docker build -f policy/render.Dockerfile --target check .     # fails if generated/policy is stale
```

Tests: `docker build -f deploy/images/opa/Dockerfile --target test .` runs the
`rego/*_test.rego` files against the rendered bundle.

## Choices

- The roles file is `roles.yaml` (the key `role_agents` of the data), as in
  `generated-layout.md`, 7.8, and `api/session-service.md`; section 5 of `generated-layout.md`
  names it `role_agents.yaml`.
- Every wall scope carries `all_walls` (true only for `<cell>-all`); `<cell>-all` lists every
  wall of its cell, which is what `ifp_common.walls` accepts.
- `.manifest` revision: sha256 of `data.json` followed by the five rule files. There is no
  `generated/release.json` yet.

## Not built in the demo branch

- The compiler itself, `generated/release.json`, and the release part `policy`.
- The full test table of `api/opa-policy.md`, section 13: only the slice cases are tested.
