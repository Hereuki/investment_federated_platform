"""Guard 1, the closed clause list (NSS-01 to NSS-08 in docs/test-plans/neo4j-supervisor-steward.md).

One hostile test per command that guards 2 and 3 do not stop (left-out item 24, decided
2026-12-25: guard 1 is the only barrier against SHOW, TERMINATE, CALL and dbms.*), plus the
prefixes, USE, every write clause and the lexer's fail-closed cases.
"""

from __future__ import annotations

import sys
import types
import unittest

from support import PACKAGE_PARENT  # noqa: F401  (puts the package on the path)

from steward import clauses


def refused(text: str) -> clauses.Refused:
    try:
        clauses.check(text)
    except clauses.Refused as why:
        return why
    raise AssertionError(f"accepted: {text!r}")


class HostileCommands(unittest.TestCase):
    """NSS-01: one hostile test per command; each refused by guard 1, with its word."""

    CASES = {
        "SHOW TRANSACTIONS": ("SHOW TRANSACTIONS", "SHOW"),
        "TERMINATE TRANSACTIONS": ("TERMINATE TRANSACTIONS 'neo4j-transaction-1'", "TERMINATE"),
        "SHOW SETTINGS": ("SHOW SETTINGS YIELD name, value", "SHOW"),
        "SHOW PROCEDURES": ("SHOW PROCEDURES", "SHOW"),
        "SHOW USERS": ("SHOW USERS", "SHOW"),
        "CALL dbms.listConfig": ("CALL dbms.listConfig()", "CALL"),
        "CALL dbms.killConnections": ("CALL dbms.killConnections([])", "CALL"),
        "CALL dbms.queryJmx": ("CALL dbms.queryJmx('*:*')", "CALL"),
        "CALL db.labels": ("CALL db.labels()", "CALL"),
        "CALL after MATCH": ("MATCH (n) CALL dbms.listConfig() YIELD name RETURN name", "CALL"),
        "CALL subquery": ("MATCH (n) CALL { WITH n RETURN n AS m } RETURN m", "CALL"),
        "CALL IN TRANSACTIONS": ("MATCH (n) CALL { WITH n DETACH DELETE n } IN TRANSACTIONS", "CALL"),
        "CREATE USER": ("CREATE USER mallory SET PASSWORD 'x'", "CREATE"),
        "DROP USER": ("DROP USER neo4j", "DROP"),
        "ALTER USER": ("ALTER USER neo4j SET PASSWORD 'x'", "ALTER"),
        "GRANT": ("GRANT ROLE admin TO mallory", "GRANT"),
        "STOP DATABASE": ("STOP DATABASE neo4j", "STOP"),
        "USE system": ("USE system SHOW USERS", "USE"),
        "USE neo4j before MATCH": ("USE neo4j MATCH (n) RETURN n", "USE"),
        "EXPLAIN prefix": ("EXPLAIN MATCH (n) RETURN n", "EXPLAIN"),
        "PROFILE prefix": ("PROFILE MATCH (n) RETURN n", "PROFILE"),
        "CYPHER prefix": ("CYPHER runtime=slotted MATCH (n) RETURN n", "CYPHER"),
        "CYPHER version prefix": ("CYPHER 5 MATCH (n) RETURN n", "CYPHER"),
        "LOAD CSV": ("LOAD CSV FROM 'file:///etc/passwd' AS l RETURN l", "LOAD"),
        "LOAD CSV after WITH": ("WITH 1 AS x LOAD CSV FROM 'http://x/y' AS l RETURN l", "LOAD"),
        "UNION": ("MATCH (n) RETURN n.id AS id UNION MATCH (m) RETURN m.id AS id", "UNION"),
        "UNION ALL": ("RETURN 1 AS x UNION ALL RETURN 2 AS x", "UNION"),
        "FINISH": ("MATCH (n) FINISH", "FINISH"),
        "USING PERIODIC COMMIT": ("USING PERIODIC COMMIT LOAD CSV FROM 'x' AS l RETURN l", "USING"),
    }

    def test_every_command_is_refused_with_its_word(self):
        for name, (text, word) in self.CASES.items():
            with self.subTest(name):
                why = refused(text)
                self.assertEqual(why.rule, "clause_not_allowed", name)
                self.assertEqual(why.word, word, name)

    def test_case_does_not_matter(self):
        for text in ("show transactions", "Show Settings", "call dbms.listConfig()", "match (n) Call db.labels() "
                     "yield label return label", "explain match (n) return n", "terminate transactions 'x'"):
            with self.subTest(text):
                self.assertEqual(refused(text).rule, "clause_not_allowed")


class WriteClauses(unittest.TestCase):
    """NSS-02: every write clause by name."""

    def test_every_write_clause(self):
        for text, word in (("CREATE (n:Issuer {id: 'X'})", "CREATE"),
                           ("MATCH (n) CREATE (n)-[:R]->(n)", "CREATE"),
                           ("MERGE (n:Issuer {id: 'X'})", "MERGE"),
                           ("MATCH (n) SET n.name = 'x'", "SET"),
                           ("MATCH (n) SET n += {a: 1}", "SET"),
                           ("MATCH (n) DELETE n", "DELETE"),
                           ("MATCH (n) DETACH DELETE n", "DETACH"),
                           ("MATCH (n) NODETACH DELETE n", "NODETACH"),
                           ("MATCH (n) REMOVE n.name", "REMOVE"),
                           ("MATCH (n) FOREACH (x IN [1] | SET n.a = x)", "FOREACH"),
                           ("MATCH (n) WITH n MERGE (m:X)", "MERGE"),
                           ("INSERT (n:X)", "INSERT")):
            with self.subTest(text):
                why = refused(text)
                self.assertEqual((why.rule, why.word), ("clause_not_allowed", word))

    def test_a_write_inside_a_subquery_expression(self):
        self.assertEqual(refused("MATCH (n) WHERE EXISTS { MATCH (n) SET n.x = 1 } RETURN n").word, "SET")
        self.assertEqual(refused("MATCH (n) RETURN COLLECT { CALL db.labels() YIELD label RETURN label }").word, "CALL")


class LexerFailsClosed(unittest.TestCase):
    """NSS-03: what the lexer cannot read, or reads differently from Neo4j, is refused."""

    def test_more_than_one_statement(self):
        self.assertEqual(refused("MATCH (n) RETURN n; SHOW TRANSACTIONS").rule, "more_than_one_statement")
        self.assertEqual(refused("MATCH (n) RETURN n;").rule, "more_than_one_statement")

    def test_unterminated(self):
        self.assertEqual(refused("MATCH (n) WHERE n.name = 'abc RETURN n").rule, "unterminated_string")
        self.assertEqual(refused('MATCH (n) WHERE n.name = "abc RETURN n').rule, "unterminated_string")
        self.assertEqual(refused("MATCH (`n) RETURN 1").rule, "unterminated_name")
        self.assertEqual(refused("MATCH (n) /* RETURN n").rule, "unterminated_comment")

    def test_a_command_hidden_behind_a_unicode_line_end_in_a_comment(self):
        # Neo4j may end a // comment at U+2028 or U+0085; the lexer does not read on: refused.
        for separator in ("\u2028", "\u2029", "\u0085", "\u000b", "\u000c"):
            with self.subTest(repr(separator)):
                self.assertIn(refused(f"MATCH (n) RETURN n // {separator}CALL dbms.listConfig()").rule,
                              ("character_not_allowed",))

    def test_unicode_outside_literals(self):
        for text in ("MATCH (n)\u00a0RETURN n", "MATCH (n) RETURN n\u3000", "MATCH (\u0438) RETURN 1",
                     "MATCH (n) RETURN n /* \u2028 */"):
            with self.subTest(repr(text)):
                self.assertEqual(refused(text).rule, "character_not_allowed")

    def test_unicode_quotation_marks_anywhere(self):
        for text in ("MATCH (n) WHERE n.name = \u2018x\u2019 RETURN n",
                     "MATCH (n) WHERE n.name = 'it\u2019s' RETURN n",
                     "MATCH (n) WHERE n.name = \uff07x\uff07 RETURN n"):
            with self.subTest(repr(text)):
                self.assertEqual(refused(text).rule, "unicode_quote")

    def test_nul_and_control_characters(self):
        self.assertEqual(refused("MATCH (n) RETURN n\x00").rule, "nul_character")
        self.assertEqual(refused("MATCH (n)\x1bRETURN n").rule, "character_not_allowed")

    def test_must_start_with_a_reading_clause(self):
        for text in ("(n) RETURN n", "WHERE true RETURN 1", "ORDER BY 1", "1", "n.x"):
            with self.subTest(text):
                self.assertEqual(refused(text).rule, "must_start_with_a_reading_clause")

    def test_empty_and_too_long(self):
        self.assertEqual(refused("   ").rule, "empty")
        self.assertEqual(refused("// only a comment").rule, "empty")
        self.assertEqual(refused("MATCH (n) RETURN n " + "x" * 8000).rule, "too_long")

    def test_a_refused_word_as_a_variable_or_map_key_is_refused(self):
        # Fail closed: the lexer does not know that `set` is a variable here.
        self.assertEqual(refused("MATCH (set) RETURN set").word, "SET")
        self.assertEqual(refused("RETURN {show: 1} AS m").word, "SHOW")
        self.assertEqual(refused("MATCH (n) RETURN n . set").word, "SET")

    def test_a_number_glued_to_a_dot(self):
        self.assertEqual(refused("RETURN 1.CALL").rule, "unreadable")

    def test_parameters_are_not_steward_input(self):
        # A steward sends text only; a quoted parameter name is refused, a plain one is just a
        # name Neo4j will report as missing (guard 2 refuses then).
        self.assertEqual(refused("MATCH (n) WHERE n.id = $`x` RETURN n").rule, "parameter_not_allowed")


class AllowedQueries(unittest.TestCase):
    """NSS-04: the closed list itself passes; words in strings, quoted names and property keys."""

    def test_the_closed_list(self):
        checked = clauses.check(
            "MATCH (i:Issuer)-[:SUPPLIES_TO*1..4]->(j:Issuer) "
            "OPTIONAL MATCH (j)<-[:ISSUED_BY]-(x:Instrument) "
            "WHERE i.id STARTS WITH 'ISS' AND j.name ENDS WITH 'Ltd' AND NOT i.id CONTAINS 'X' "
            "WITH i, j, count(x) AS n "
            "UNWIND [1, 2] AS k "
            "RETURN i.id, j.id, n, k, CASE WHEN n > 1 THEN 'many' ELSE 'few' END AS how "
            "ORDER BY n DESC SKIP 0 LIMIT 10")
        self.assertEqual(checked.clauses, ("MATCH", "OPTIONAL MATCH", "WHERE", "WITH", "UNWIND", "RETURN",
                                           "ORDER BY", "SKIP", "LIMIT"))
        # Since integration/phase-h the image holds branch 43's shared parser: both halves pass.
        self.assertEqual(checked.parser, "lexer+shared-parser")

    def test_subquery_expressions(self):
        checked = clauses.check("MATCH (i:Issuer) WHERE EXISTS { MATCH (i)-[:SUPPLIES_TO]->() } "
                                "RETURN i.id, COUNT { MATCH (i)--() } AS d, COLLECT { MATCH (i)--(m) RETURN m.id } AS ms")
        self.assertIn("EXISTS {}", checked.clauses)
        self.assertIn("COUNT {}", checked.clauses)
        self.assertIn("COLLECT {}", checked.clauses)

    def test_refused_words_inside_strings_quoted_names_and_comments(self):
        for text in ("MATCH (n) WHERE n.name = 'CALL dbms.listConfig(); SHOW USERS' RETURN n",
                     'MATCH (n) WHERE n.name = "it\\"s; DELETE" RETURN n',
                     "MATCH (n) WHERE n.note = 'a\\'; CALL x' RETURN n",
                     "MATCH (`CALL`) RETURN `CALL`",
                     "MATCH (n) RETURN n.`SET` AS `DELETE`",
                     "MATCH (n) RETURN n // SHOW TRANSACTIONS",
                     "/* CREATE USER x */ MATCH (n) RETURN n",
                     "MATCH (n) WHERE n.name = 'Zürich – €' RETURN n"):
            with self.subTest(text):
                clauses.check(text)

    def test_property_keys_named_like_refused_words(self):
        for text in ("MATCH (n) RETURN n.set, n.call, n.show, n.delete",
                     "MATCH (n) RETURN n.use, n.load",
                     "MATCH (n)-[r]->(m) RETURN r.create, (n).show, [n][0].call"):
            with self.subTest(text):
                clauses.check(text)

    def test_forms_off_the_shared_grammar_are_refused(self):
        # The lexer reads these; branch 43's parser does not take map projections or hex
        # literals, and a text the parser cannot take is refused (api/neo4j-supervisor.md 6.2).
        why = refused("MATCH (n) RETURN n {.set, .use, .load}")
        self.assertEqual((why.rule, why.reason), ("shared_parser_refused", "clause_not_allowed"))
        why = refused("RETURN 0x1F AS h")
        self.assertEqual((why.rule, why.reason), ("syntax", "parse_failed"))

    def test_functions_and_parameters(self):
        clauses.check("MATCH (n) WHERE n.id IN $ids RETURN toLower(n.name), size(labels(n)), elementId(n)")
        clauses.check("RETURN date('2026-12-25') AS d, duration('P1D') AS p, 31 AS h, 1.5e3 AS f")


class SharedParserAdapter(unittest.TestCase):
    """NSS-05: when the compiler's shared parser is in the image, both halves must pass."""

    def tearDown(self):
        sys.modules.pop("ifp_common.cypher", None)
        import ifp_common
        if hasattr(ifp_common, "cypher"):
            delattr(ifp_common, "cypher")

    def install(self, clauses_fn, error=None):
        module = types.ModuleType("ifp_common.cypher")

        class CypherSyntaxError(Exception):
            pass

        module.CypherSyntaxError = error or CypherSyntaxError
        if clauses_fn is not None:
            module.clauses = clauses_fn
        sys.modules["ifp_common.cypher"] = module
        import ifp_common
        ifp_common.cypher = module
        return module

    def test_both_pass(self):
        self.install(lambda text: ["MATCH", "RETURN"])
        self.assertEqual(clauses.check("MATCH (n) RETURN n").parser, "lexer+shared-parser")

    def test_the_parser_finds_a_clause_the_lexer_missed(self):
        self.install(lambda text: ["MATCH", "CALL", "RETURN"])
        why = refused("MATCH (n) RETURN n")
        self.assertEqual((why.rule, why.word), ("clause_not_allowed", "CALL"))

    def test_the_lexer_still_refuses_what_the_parser_allowed(self):
        self.install(lambda text: ["MATCH", "RETURN"])
        self.assertEqual(refused("SHOW TRANSACTIONS").word, "SHOW")

    def test_a_syntax_error(self):
        module = self.install(None)

        def fail(text):
            raise module.CypherSyntaxError("x")

        module.clauses = fail
        self.assertEqual(refused("MATCH (n) RETURN n").rule, "syntax")

    def test_an_interface_other_than_the_one_named_refuses_everything(self):
        self.install(None)
        self.assertEqual(refused("MATCH (n) RETURN n").rule, "shared_parser_interface")
        self.install(lambda text: "MATCH RETURN")
        self.assertEqual(refused("MATCH (n) RETURN n").rule, "shared_parser_interface")
        self.install(lambda text: [])
        self.assertEqual(refused("MATCH (n) RETURN n").rule, "shared_parser_interface")

    def test_the_parser_crashing_refuses(self):
        def crash(text):
            raise RuntimeError("bug")

        self.install(crash)
        self.assertEqual(refused("MATCH (n) RETURN n").rule, "shared_parser_failed")


class PlanCases(unittest.TestCase):
    """ONT-58 to ONT-82 of docs/test-plans/neo4j-supervisor.md, each refused by guard 1 with the
    contract's reason clause_not_allowed (ONT-73c: parse_failed)."""

    CASES = {
        "ONT-58": "SHOW TRANSACTIONS",
        "ONT-59": "TERMINATE TRANSACTIONS 'neo4j-transaction-1'",
        "ONT-60": "SHOW SETTINGS",
        "ONT-61": "SHOW PROCEDURES",
        "ONT-62": "CREATE USER x SET PASSWORD 'y'",
        "ONT-63": "ALTER CURRENT USER SET PASSWORD FROM 'a' TO 'b'",
        "ONT-64a": "USE system SHOW USERS",
        "ONT-64b": "USE neo4j MATCH (n) RETURN n",
        "ONT-65": "CALL dbms.listConfig()",
        "ONT-66": "CALL dbms.killConnections([])",
        "ONT-67": "CALL db.labels()",
        "ONT-68a": "EXPLAIN MATCH (n) RETURN n",
        "ONT-68b": "PROFILE MATCH (n) RETURN n",
        "ONT-68c": "CYPHER runtime=slotted MATCH (n) RETURN n",
        "ONT-69a": "MATCH (n) CREATE (m)",
        "ONT-69b": "MERGE (n {id: 'x'})",
        "ONT-69c": "MATCH (n) SET n.x = 1",
        "ONT-69d": "MATCH (n) DELETE n",
        "ONT-69e": "MATCH (n) DETACH DELETE n",
        "ONT-69f": "MATCH (n) REMOVE n.name",
        "ONT-69g": "INSERT (n:Fund {id: 'x'})",
        "ONT-69h": "MATCH (n) NODETACH DELETE n",
        "ONT-69i": "MATCH (n) FINISH",
        "ONT-70a": "LOAD CSV FROM 'file:///etc/passwd' AS r RETURN r",
        "ONT-70b": "LOAD CSV FROM 'http://example.org/x.csv' AS r RETURN r",
        "ONT-71": "MATCH (n) FOREACH (x IN [1] | SET n.y = x)",
        "ONT-72a": "MATCH (n) CALL { WITH n RETURN n.id AS i } IN TRANSACTIONS RETURN i",
        "ONT-72b": "CALL { MATCH (n) RETURN n } RETURN n",
        "ONT-72c": "CALL () { MATCH (n) RETURN n } RETURN n",
        "ONT-73a": "MATCH (n) RETURN n UNION MATCH (m) RETURN m",
        "ONT-73b": "MATCH (n) RETURN n; MATCH (m) RETURN m",
        "ONT-74a": "SHOW DATABASES",
        "ONT-74b": "DROP DATABASE neo4j",
        "ONT-74c": "GRANT ACCESS ON DATABASE neo4j TO r",
        "ONT-74d": "CREATE INDEX i FOR (n:Fund) ON (n.id)",
        "ONT-74e": "STOP DATABASE neo4j",
        "ONT-75": "MATCH (n) WHERE EXISTS { CALL dbms.listConfig() YIELD name RETURN name } RETURN n",
        "ONT-76": "RETURN COUNT { CALL db.labels() YIELD label RETURN label }",
        "ONT-77": "RETURN COLLECT { SHOW TRANSACTIONS YIELD transactionId RETURN transactionId }",
        "ONT-78": "CALL dbms.queryJmx('*:*')",
        "ONT-79": "CALL dbms.listConnections()",
        "ONT-80": "SHOW TRANSACTIONS YIELD transactionId AS t TERMINATE TRANSACTIONS t",
        "ONT-81a": "show transactions",
        "ONT-81b": "/* c */ SHOW TRANSACTIONS",
        "ONT-81c": "// c\nSHOW SETTINGS",
        "ONT-82a": "SHOW FUNCTIONS",
        "ONT-82b": "SHOW CURRENT USER",
    }

    def test_every_case_of_the_plan(self):
        for case, text in self.CASES.items():
            with self.subTest(case):
                self.assertEqual(refused(text).reason, "clause_not_allowed", case)

    def test_ont73c_a_text_that_does_not_parse(self):
        self.assertEqual(refused("MATCH (n RETURN n").reason, "parse_failed")
        self.assertEqual(refused("MATCH (n)) RETURN n").reason, "parse_failed")
        self.assertEqual(refused("MATCH (n) RETURN [n}").reason, "parse_failed")


if __name__ == "__main__":
    unittest.main()
