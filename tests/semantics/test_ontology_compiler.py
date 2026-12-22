"""Ontology: what the compiler needs from it.

Test cases OLG-14 and OLG-15 of docs/test-plans/ontology.md. Their second
halves need the schema compiler (compiler/, branch 08). Those parts are
skipped here with that pointer; the compiler's own test image runs
them (docs/test-plans/ontology.md, "How to run").
"""

import pytest
from rdflib.namespace import OWL, RDF, RDFS, XSD

import semlib
from semlib import IFP

semlib.require_folder("ontology")

NEEDS_COMPILER = ("runs in the schema compiler's test image, not here: docker build --target test -f compiler/Dockerfile . "
                  "(compiler/tests/test_templates.py and test_outputs.py)")


def test_olg14_the_build_identity_term_exists():
    """ifp:Build and its four values, so that a template can check which build it reads."""
    header = semlib.header_graph()
    assert (IFP.Build, RDF.type, OWL.Class) in header
    for name in ("buildId", "buildProjection", "buildWallScope", "buildRegion"):
        term = IFP[name]
        assert (term, RDF.type, OWL.DatatypeProperty) in header, name
        assert header.value(term, RDFS.domain) == IFP.Build, name
        assert header.value(term, RDFS.range) == XSD.string, name


def test_olg14_the_provenance_and_link_terms_exist():
    """The terms the compiler adds to every query and mapping (section 2.2)."""
    header = semlib.header_graph()
    for name in ("recSource", "recValidFrom", "recValidTo", "recKnownAt", "weight"):
        assert (IFP[name], RDF.type, OWL.DatatypeProperty) in header, name
    assert (IFP.Link, RDF.type, OWL.Class) in header
    for name in ("linkRelation", "linkFrom", "linkTo"):
        assert (IFP[name], RDF.type, OWL.ObjectProperty) in header, name
        assert header.value(IFP[name], RDFS.domain) == IFP.Link, name


@pytest.mark.skip(reason=NEEDS_COMPILER)
def test_olg14_the_compiler_uses_the_build_identity_term():
    """Every compiled template and the identity probe join ifp:Build."""


@pytest.mark.skip(reason=NEEDS_COMPILER)
def test_olg15_every_term_used_by_a_contract_template_or_mapping_exists():
    """Run through the compiler: python -m compiler validate, code unknown_term."""
