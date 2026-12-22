# generated/ontop

Placeholder. Nothing is generated yet.

The compiler will write the Ontop mappings here:

```
generated/ontop/<contract>/mapping.obda     the Ontop mapping of one contract
generated/ontop/<contract>/ontology.ttl     the class hierarchy Ontop loads
generated/ontop/steward/mapping.obda        the steward mapping over the stw views
generated/ontop/steward/lenses.json         the steward lenses
generated/ontop/steward/ontology.ttl
```

`<contract>` is each agent contract (`research`, `risk`, `client`, `trading`, `ops`) and each
system contract (`sys-sample-dashboard`).

The image `ifp/ontop` copies this folder to `/opt/ifp/generated/ontop/` when it is built.
The files are committed. Do not edit them by hand once they exist: change the sources and
run the compiler.

The format is fixed in `docs/contracts/generated-layout.md`, section 7.3.
