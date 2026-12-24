"""The read-only check of a free-form steward query (app/sparql_check.py; api/query-api.md, 8):
SELECT and ASK only, no update, no SERVICE, no property path of unknown length. A word inside a
string, an IRI or a comment is never taken for a keyword."""

import pytest

from app.sparql_check import QueryNotAllowed, check_steward_query, tokens

P = "PREFIX ifp: <https://ifp.example/ontology#>\n"


@pytest.mark.parametrize("query,form", [
    (P + "SELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 10", "select"),
    (P + "select * where { ?s ?p ?o }", "select"),
    ("ASK { ?s ?p ?o }", "ask"),
    ("BASE <https://ifp.example/> " + P + "SELECT ?s WHERE { ?s ?p ?o }", "select"),
    (P + "SELECT (COUNT(*) AS ?n) WHERE { ?s a ifp:Fund }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:weight ?w FILTER((?w + 1) * 2 > 3) }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:weight ?w BIND(?w * 100 AS ?pct) }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:parent/ifp:parent ?g }", "select"),     # a path of fixed length
    (P + "SELECT ?s WHERE { ?s ifp:parent? ?g }", "select"),               # zero or one: bounded
    (P + "SELECT ?s WHERE { ?s ^ifp:issuer|ifp:holder ?o }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:name \"INSERT DELETE SERVICE\" } # DROP everything", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:name ?n FILTER(CONTAINS(?n, 'with+plus*')) }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:weight -1.5 }", "select"),
    (P + "SELECT ?s WHERE { { SELECT * WHERE { ?s ?p ?o } } }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:name ?n FILTER NOT EXISTS { ?s ifp:closed true } }", "select"),
    (P + "SELECT ?s WHERE { ?s ifp:asOf \"2026-12-18\"^^<http://www.w3.org/2001/XMLSchema#date> }", "select"),
])
def test_read_only_queries_pass(query, form):
    assert check_steward_query(query) == form


@pytest.mark.parametrize("query", [
    "INSERT DATA { <https://ifp.example/id/x> <https://ifp.example/ontology#name> 'x' }",
    "DELETE WHERE { ?s ?p ?o }",
    P + "INSERT { ?s ifp:name 'x' } WHERE { ?s ?p ?o }",
    "LOAD <http://elsewhere/data.ttl>",
    "CLEAR ALL",
    "DROP GRAPH <https://ifp.example/g>",
    "CREATE GRAPH <https://ifp.example/g>",
    "WITH <https://ifp.example/g> DELETE { ?s ?p ?o } WHERE { ?s ?p ?o }",
    P + "SELECT ?s WHERE { ?s ?p ?o } ; INSERT DATA { <a:b> <c:d> 'e' }",
    P + "SELECT * WHERE { SERVICE <http://elsewhere/sparql> { ?s ?p ?o } }",
    P + "SELECT * WHERE { service <http://elsewhere/sparql> { ?s ?p ?o } }",
    "CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }",
    "DESCRIBE <https://ifp.example/id/fund/FND-GL-0001>",
    P,
    P + "SELECT ?a WHERE { ?a ifp:parent* ?b }",
    P + "SELECT ?a WHERE { ?a ifp:parent+ ?b }",
    P + "SELECT ?a WHERE { ?a a* ?b }",
    P + "SELECT ?a WHERE { ?a (ifp:parent/ifp:child)* ?b }",
    P + "SELECT ?a WHERE { ?a <https://ifp.example/ontology#parent>+ ?b }",
    P + "SELECT ?a WHERE { ?a (ifp:x/(ifp:y)*) ?b }",
    P + "SELECT ?a WHERE { FILTER EXISTS { ?a ifp:parent+ ?b } }",
    P + "SELECT ?s WHERE { ?s ?p 'open string }",
    P + "SELECT ?s WHERE { ?s ?p ?o ",
    P + "SELECT ?s WHERE { ?s ?p ?o }}",
    P + "SELECT ?s WHERE { ?s ?p ?o FILTER((?o > 1) }",
    P + "SELECT ?s WHERE { ?s ?p ?o } `",
    "",
    "x" * 8001,
])
def test_anything_else_is_refused(query):
    with pytest.raises(QueryNotAllowed):
        check_steward_query(query)


def test_the_message_never_holds_the_query():
    secret = P + "SELECT ?s WHERE { ?s ifp:name 'CONFIDENTIAL-NAME' } ; DROP ALL"
    with pytest.raises(QueryNotAllowed) as refused:
        check_steward_query(secret)
    assert "CONFIDENTIAL" not in str(refused.value)


def test_tokens_keep_strings_iris_and_comments_whole():
    kinds = [kind for kind, _ in tokens("SELECT ?x WHERE { <a:b> 'it''s' \"x\" } # tail")]
    assert kinds == ["word", "var", "word", "op", "iri", "string", "string", "string", "op"]
