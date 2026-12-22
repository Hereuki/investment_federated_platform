# generated/ontop

Written by the schema compiler (`compiler/README.md`). Do not edit by hand.

```
generated/ontop/risk/mapping.obda     the Ontop mapping of the Risk contract (native .obda format)
generated/ontop/risk/ontology.ttl     the classes and properties Ontop loads (Turtle)
```

In the mapping, `"__BUILD_SCHEMA__"` stands for the schema of the build (`b_<32 hex>`); the
slot's supervisor replaces it when a build is assigned. The mapping reads the build tables
`build_identity`, `n_<class>` and `e_<relation>` (data-model.md, 3.3). The steward mapping and
the other contracts are not built in the demo branch.

The image `ifp/ontop` copies this folder to `/opt/ifp/generated/ontop/` when it is built.
The format is fixed in `docs/contracts/generated-layout.md`, section 7.3.
