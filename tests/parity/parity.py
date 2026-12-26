"""The comparators of the parity suite (drawing 07; tests/parity/TESTPLAN.md, PAR-01 to PAR-04
at L1, PAR-08 and PAR-10 to PAR-17).

Every approved operation of a contract, answered on Neo4j, is compared with the SQL-computed
expected answer of its test question, and two answers of one build (two loads of it on two
slots) are compared with each other, with no tolerance:

    compare_envelopes(first, second)        -> [] when equal, else one difference code per finding
    compare_with_expected(envelope, entry, template)
                                            -> [] when the answer is the SQL-computed expected
                                               answer of the test question (questions.yaml)
    same_partition(facts_a, facts_b, member, community)
                                            -> communities compared as partitions (the labels and
                                               the order of communities do not matter)
    run_contract(contract, cases, ask)      -> a Report over every operation of the contract

What "no tolerance" means (tests/parity/TESTPLAN.md, "What is compared"): every fact in the same
position (ORDER BY counts), the same statement, subject, values, provenance, marks and live mark,
each value as the exact text written ("4.5" and "4.50" differ: a decimal is written by
ifp_common.decimals.fixed at its column's scale, so a difference is a fault of a template or of a
scale), the same truncated flag, withheld block, build, time pair, completion and operation. Not
compared: envelope_id, issued_at, audit_ref, the fact ids' prefix, session_id, run_id and `engine`
(it names the slot that answered). Two envelopes of different builds are not compared at all
(DifferentBuilds; the command line exits 1).

The differences name the fact and the field, never a value (they are written to test logs).
The harness has no dependency but the standard library and ifp_common.questions; `ask` is
given by the caller: an L1 test passes the envelopes it made, a stack run calls the query API.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Envelope fields that differ on every call or by slot and are not part of the answer.
_NOT_COMPARED_BODY = {"envelope_id", "issued_at", "audit_ref", "session_id", "run_id", "facts", "engine", "signer"}


class DifferentBuilds(Exception):
    """PAR-04: the two envelopes are answers of different builds; they compare one frozen build."""


def _body(envelope: dict) -> dict:
    return envelope.get("body", envelope) if isinstance(envelope, dict) else {}


def compare_envelopes(first: dict, second: dict) -> list[str]:
    """Every difference between two answers of one operation on one build (see the module text)."""
    a, b = _body(first), _body(second)
    if (a.get("build") or {}).get("build_id") != (b.get("build") or {}).get("build_id"):
        raise DifferentBuilds("the two envelopes are answers of different builds; parity compares one build")
    out: list[str] = []
    for name in sorted((set(a) | set(b)) - _NOT_COMPARED_BODY):
        if a.get(name) != b.get(name):
            out.append(f"envelope: {name}")
    facts_a, facts_b = a.get("facts") or [], b.get("facts") or []
    if len(facts_a) != len(facts_b):
        out.append(f"fact_count: {len(facts_a)} against {len(facts_b)}")
    for number, (fa, fb) in enumerate(zip(facts_a, facts_b), start=1):
        for part in ("statement", "subject", "live", "marks"):
            if fa.get(part) != fb.get(part):
                out.append(f"fact {number}: {part}")
        for part in ("values", "provenance"):
            va, vb = fa.get(part) or {}, fb.get(part) or {}
            for key in sorted(set(va) | set(vb)):
                if key not in va or key not in vb:
                    out.append(f"fact {number}: {part}.{key} missing in one answer")
                elif va[key] != vb[key] or type(va[key]) is not type(vb[key]):
                    out.append(f"fact {number}: {part}.{key}")
    return out


def partition(facts: list[dict], member: str, community: str) -> frozenset[frozenset[str]]:
    """The communities of an algorithm's facts as a partition of the members: a set of sets of
    member ids, whatever the communities are called and in whatever order they come."""
    groups: dict[str, set[str]] = {}
    for fact in facts:
        values = fact.get("values") or {}
        groups.setdefault(str(values.get(community)), set()).add(str(values.get(member)))
    return frozenset(frozenset(members) for members in groups.values())


def same_partition(facts_a: list[dict], facts_b: list[dict], member: str, community: str) -> list[str]:
    a, b = partition(facts_a, member, community), partition(facts_b, member, community)
    if a == b:
        return []
    return [f"partition: {len(a)} against {len(b)} communities" if len(a) != len(b) else "partition: other groups"]


def compare_with_expected(envelope: dict, entry: dict, template: dict) -> list[str]:
    """The answer against the SQL-computed expected answer of a test question
    (ifp_common.questions.matches: entity by id, decimal as a number, dateTime as a moment). The
    facts are given back as the rows the matcher reads."""
    from ifp_common.questions import matches

    rows = []
    for fact in _body(envelope).get("facts") or []:
        row = {}
        for column in template["result"]["columns"]:
            value = (fact.get("values") or {}).get(column["name"])
            if value is not None:
                row[column["var"]] = {"type": "literal", "value": value if isinstance(value, str) else
                                      ("true" if value is True else "false" if value is False else str(value))}
        provenance = fact.get("provenance") or {}
        for name, var in (("data_product", "_prov_source"), ("valid_from", "_prov_valid_from"),
                          ("valid_to", "_prov_valid_to"), ("known_at", "_prov_known_at")):
            if provenance.get(name) is not None:
                row[var] = {"type": "literal", "value": str(provenance[name])}
        rows.append(row)
    return list(matches(entry, rows, template))


@dataclass
class Case:
    """One operation of a contract with the parameters of one test question, and the expected
    answer it is compared with."""

    operation: str
    parameters: dict
    template: dict
    expected: dict | None = None          # the test question's entry (questions.yaml, test form)
    partition: tuple[str, str] | None = None  # (member column, community column) of an algorithm


@dataclass
class Report:
    contract: str
    results: dict = field(default_factory=dict)  # "<operation> #n" -> list of differences

    @property
    def equal(self) -> bool:
        return all(not differences for differences in self.results.values())

    def lines(self) -> list[str]:
        out = []
        for name, differences in sorted(self.results.items()):
            out.append(f"{self.contract}/{name}: {'equal' if not differences else '; '.join(differences)}")
        return out


def run_contract(contract: str, cases: list[Case], ask) -> Report:
    """Ask every case and compare it with its expected answer. `ask(operation, parameters)`
    returns the signed envelope of the query API instance that runs the contract. A case of an
    algorithm (a partition) is compared by two loads of its build (PAR-08), not here."""
    report = Report(contract)
    for number, case in enumerate(cases, start=1):
        answer = ask(case.operation, case.parameters)
        differences: list[str] = []
        if case.expected is not None and case.partition is None:
            differences += compare_with_expected(answer, case.expected, case.template)
        report.results[f"{case.operation} #{number}"] = differences
    return report


def main(argv: list[str] | None = None) -> int:
    """python parity.py <envelope file> <envelope file>: two answers of one build (two loads); one
    line per difference; exit 0 equal, 1 different or refused (two builds)."""
    import json
    import sys

    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: parity.py <first envelope.json> <second envelope.json>")
        return 2
    with open(args[0], encoding="utf-8") as one, open(args[1], encoding="utf-8") as two:
        first, second = json.load(one), json.load(two)
    try:
        differences = compare_envelopes(first, second)
    except DifferentBuilds as refused:
        print(f"refused: {refused}")
        return 1
    for line in differences:
        print(line)
    return 1 if differences else 0


if __name__ == "__main__":
    raise SystemExit(main())
