# Test plan - ontology

| | |
|---|---|
| Element | The investment ontology: the shared vocabulary of classes, relations and shapes; the stand-in taxonomies; the glossary |
| Folder | `ontology/` (Turtle files, one sub-folder per domain) |
| Design | sections 3.2, 3.3, 8; decisions D5, D6; drawing 01 (eight ontology domains, eight core graphs) |
| Enforcement | none at run time; it is the one normative schema everything else is generated from |

Terms: **SHACL shapes** are rules that say what a valid record of a class looks like. **FIBO** is the public
Financial Industry Business Ontology. A **stand-in taxonomy** is an invented classification with the same
structure as a licensed one (sector schemes, risk-factor models, ESG frameworks), because no licence is held.

## What it must do

1. Be lean and bespoke, in eight domains: security and instruments; sector hierarchy; ESG framework; risk
   factor taxonomy; client and mandate taxonomy; regulatory; corporate governance taxonomy; macro indicator
   taxonomy.
2. Give every class an explicit link to its FIBO equivalent, or an explicit "no equivalent" marker.
3. Name the eight core graphs as groups of classes and relations: security and corporate structure; fund /
   mandate / benchmark; people and governance; client; risk factor and exposure; ESG and stewardship; supply
   chain and peer; macro linkages.
4. Mark which classes describe people (used by the audit store to tie text to a person's key).
5. Give every class and relation a plain-language definition (the glossary).
6. Hold only invented taxonomy content, with dated membership (membership changes over time).
7. Give each build's identity table a term, so that templates can check it.

## What it must refuse

- A class with no FIBO link and no marker; a class or relation with no definition.
- A class of a domain that belongs to no core graph. There is no "reference only" mark. The
  platform terms of `ontology/ifp.ttl` (the link node, the build identity, the marks) are not
  classes of a domain and need no core graph.
- Any licensed taxonomy content: no real sector codes, no framework texts, no list of labels
  that is the list of a real scheme (a single ordinary word such as "momentum" is allowed), and
  no codes that have the form of a real scheme's codes
  (`docs/contracts/generated-layout.md`, 2.5).
- A shape that cannot be compiled into a data check.

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| OLG-01 | L1 | Parse every Turtle file | All parse; no undefined prefix | conventions |
| OLG-02 | L1 | Every class: FIBO link or "no equivalent" marker | Present for all | decision D5 |
| OLG-03 | L1 | Every FIBO link | Points at an identifier of the FIBO namespace with a well-formed address (the link is checked for form, not fetched from the internet) | decision D5 |
| OLG-04 | L1 | Every class and relation has a definition and a label | Yes | glossary |
| OLG-05 | L1 | Count the domain folders and the classes per domain | Eight domains, none empty | drawing 01 |
| OLG-06 | L1 | Every class and relation of the eight domains is in at least one of the eight core graphs | Yes; all eight core graphs have members; no "reference only" mark exists | drawing 01 |
| OLG-07 | L1 | Validate the shapes themselves (shapes of shapes) | Valid | SHACL as the one schema |
| OLG-08 | L1 | Validate a fixture of good records and a fixture of bad records against the shapes | Good pass; each bad record is reported with the shape it breaks | drawing 01 map + validate |
| OLG-09 | L1 | Every relation's two ends are classes that exist | Yes | consistency |
| OLG-10 | L1 | Classes marked "describes a person" | At least: client contact, person (officer or board member), employee (marked in the ontology; no demo product loads it); none of the instrument classes | decision Q5 |
| OLG-11 | L1 | Search taxonomy files for a list of real scheme names (kept in the test as hashes: a guard, not a copy of a scheme) and for the code forms of real schemes (kept as patterns, one list per scheme: sector, ESG and risk-factor stand-in, `generated-layout.md`, 2.5) | None found: stand-ins only, in names, in the list of labels and in the form of the codes | decision D6 |
| OLG-12 | L1 | Stand-in taxonomies: every membership has a from-date; a member that moves category has two dated rows | Yes | drawing 01 "taxonomy membership is dated" |
| OLG-13 | L1 | The ontology has no class hierarchy cycle and no relation without a domain and a range | Yes | reasoning-safe subset |
| OLG-14 | L1 | The build-identity term exists and is used by the compiler | Yes | fix D1 |
| OLG-15 | L1 | Every term used by any contract, template or data-product mapping exists (run through the compiler) | Yes | compatibility gate |
| OLG-16 | L3 | The steward area's glossary shows a class with its definition and FIBO link | Shown | design 6.2 |

## Test data

- Fixture records, good and bad, per domain.
- The list of real scheme names (as hashes) and code patterns to search for (kept in the test
  folder).

## How to run

The ontology has no image of its own. Today the L1 checks of the ontology, the data products and the agent folders run in the
semantics checker:

```
docker build -f tests/semantics/Dockerfile --target test .
```

The cases that need the compiler (OLG-14, OLG-15) and the L3 case run when the compiler branch
exists, in the compiler's `test` target:

```
docker build --target test -f compiler/Dockerfile .
```
