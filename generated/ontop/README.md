# generated/ontop

Written by the schema compiler (`compiler/`). Do not edit these files: change the sources and
compile again (`compiler/README.md`).

```
generated/ontop/<contract>/mapping.obda     the Ontop mapping of one contract
generated/ontop/<contract>/ontology.ttl     the class hierarchy Ontop loads
generated/ontop/steward/mapping.obda        the steward mapping over the stw views
generated/ontop/steward/lenses.json         the steward lenses
generated/ontop/steward/ontology.ttl
```

`<contract>` is each agent contract (`research`, `risk`, `client`, `trading`, `ops`) and each
system contract (`sys-sample-dashboard`, whose mapping is that of its projection, `ops`). The token
`__BUILD_SCHEMA__` stands for the build's schema; the slot's supervisor replaces it.

The image `ifp/ontop` copies this folder to `/opt/ifp/generated/ontop/` when it is built.

The format is fixed in `docs/contracts/generated-layout.md`, section 7.3.
