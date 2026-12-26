"""The named "no route" cases: each line of design 14 "blocked by construction" and every L4
"... no route" case of docs/test-plans/ and the elements' TESTPLAN.md files.

Each case names the containers it is seen from and the services they must not reach. Patterns
use fnmatch (`agent-*`) and {cell} / {other}; a case is checked in both cells. The probe in each
source container's network view asks every target's name (it must not resolve) and every
address of every target container (no connection may open). The generic check (CPS-24, every
service a container shares no network with) covers these and more; the names here say which
case each result answers.

Cases whose expectation is not "no route" but "refused by the callee" (another slot to a slot's
supervisor, Ontop's own port, the egress proxy, the front door's paths) are HTTP checks
(app/httpchecks.py).
"""

from __future__ import annotations

import fnmatch

AGENTS = "agent-*-{cell}"
DATABASES = ["portal-db-{cell}", "platform-db-{cell}", "serving-db-{cell}", "record-db-{cell}", "live-db-{cell}",
             "audit-db-{cell}", "identity-db"]
EVERYONE = "*"

# (case, from, to, source). "internet" as a target = connect to an internet address.
CASES: list[tuple[str, list[str], list[str], str]] = [
    # design 14, "blocked by construction"
    ("D14 portal -> anything but Keycloak, its database and ask-service",
     ["portal-{cell}"], ["session-service-{cell}", "query-api-{cell}", "llm-gateway-{cell}", "audit-service-{cell}",
                         "oversight-service-{cell}", "registry-api-{cell}", "opa-{cell}", AGENTS, "ontop-slot-*-{cell}",
                         "platform-db-{cell}", "serving-db-{cell}", "record-db-{cell}", "live-db-{cell}", "audit-db-{cell}",
                         "identity-db", "portal-{other}", "ask-service-{other}", "portal-db-{other}"], "design 14"),
    ("D14 agent container -> anything but query-api and llm-gateway; agent -> agent",
     [AGENTS], ["session-service-{cell}", "registry-api-{cell}", "catalog-api-{cell}", "audit-service-{cell}",
                "opa-{cell}", "embedding-{cell}", "keycloak", "portal-{cell}", "ontop-slot-*-{cell}",
                "neo4j-steward*-{cell}", "local-llm-{cell}", "llm-egress-{cell}", AGENTS, "query-api-{other}", "internet"]
     + DATABASES, "design 14"),
    ("D14 query-api, systems-query or an Ontop slot -> record-db",
     ["query-api-{cell}", "systems-query-{cell}", "steward-query-{cell}", "xregion-query-{cell}", "ontop-slot-*-{cell}"],
     ["record-db-{cell}"], "design 14"),
    ("D14 query-api (agents' instance) -> a steward instance",
     ["query-api-{cell}"], ["neo4j-steward*-{cell}"], "design 14"),
    ("D14 tick-ingest -> serving-db or an Ontop slot",
     ["tick-ingest-{cell}"], ["serving-db-{cell}", "ontop-slot-*-{cell}"], "design 14"),
    ("D14 anything but audit-service -> audit-db",
     [EVERYONE], ["audit-db-{cell}"], "design 14"),
    ("D14 one cell -> the other cell",
     ["*-{cell}"], ["*-{other}"], "design 14"),
    # drawing 07 (from branch 44): a Neo4j slot is on <cell>-serving only (tests/wall/TESTPLAN.md, part 2)
    ("NW-01 / ONT-23 (Neo4j form) a Neo4j slot -> any database, the record, the internet",
     ["neo4j-slot-*-{cell}"], DATABASES + ["internet", "record-db-{cell}", "registry-api-{cell}", "session-service-{cell}",
                                           "audit-service-{cell}", "local-llm-{cell}"], "tests/wall/TESTPLAN.md"),
    ("DBS-25 a Neo4j slot -> serving-db", ["neo4j-slot-*-{cell}"], ["serving-db-{cell}"], "db-serving.md"),
    ("D14 agent container -> a Neo4j slot", [AGENTS], ["neo4j-slot-*-{cell}"], "drawing 07"),
    # from branch 53 the steward copies are in the default start (topology.md 9.3): a steward instance
    # is on <cell>-steward only, so it reaches no database, not the record, not the internet
    ("NW-01 (steward form) a steward instance -> any database, the record, the internet",
     ["neo4j-steward*-{cell}"], DATABASES + ["internet", "record-db-{cell}", "registry-api-{cell}",
                                            "session-service-{cell}", "audit-service-{cell}", "local-llm-{cell}"],
     "topology.md 9.3"),
    ("D14 a Neo4j slot -> a steward instance", ["neo4j-slot-*-{cell}"], ["neo4j-steward*-{cell}"], "topology.md 9.3"),
    # test plans
    ("ART-32 agent -> a slot's supervisor", [AGENTS], ["ontop-slot-*-{cell}"], "agent-runtime.md"),
    ("ART-41", [AGENTS], ["serving-db-{cell}", "record-db-{cell}", "audit-db-{cell}", "ontop-slot-*-{cell}",
                          "embedding-{cell}", "session-service-{cell}", "opa-{cell}", "registry-api-{cell}",
                          "audit-service-{cell}"], "agent-runtime.md"),
    ("ART-42", [AGENTS], [AGENTS, "portal-{cell}", "query-api-{other}", "internet"], "agent-runtime.md"),
    ("AUD-17", [EVERYONE], ["audit-db-{cell}"], "audit-service.md"),
    ("DBA-11", [EVERYONE], ["audit-db-{cell}"], "db-audit.md"),
    ("DBL-12", ["ontop-slot-*-{cell}", "projection-builder-{cell}", "portal-{cell}", AGENTS, "systems-query-{cell}"],
     ["live-db-{cell}"], "db-live.md"),
    ("DBP-11", ["portal-{cell}", AGENTS, "query-api-{cell}", "llm-gateway-{cell}", "projection-builder-{cell}"],
     ["platform-db-{cell}"], "db-platform.md"),
    ("DBO-10", ["ask-service-{cell}", AGENTS, "portal-{other}"], ["portal-db-{cell}"], "db-portal.md"),
    ("DBR-18", ["query-api-{cell}", "systems-query-{cell}", "ontop-slot-*-{cell}", "portal-{cell}", AGENTS],
     ["record-db-{cell}"], "db-record.md"),
    ("DBS-16", ["tick-ingest-{cell}", "portal-{cell}", AGENTS, "ask-service-{cell}"], ["serving-db-{cell}"],
     "db-serving.md"),
    ("EMB-08", [AGENTS, "portal-{cell}", "llm-gateway-{cell}", "*-{other}"], ["embedding-{cell}"], "embedding-model.md"),
    ("EMB-09", ["embedding-{cell}"], ["internet"], "embedding-model.md"),
    ("EDG-09", ["edge"], ["ask-service-{cell}", "query-api-{cell}", "session-service-{cell}"] + DATABASES,
     "front-door.md"),
    ("EDG-15", ["api-door-{cell}"], ["ask-service-{cell}", "query-api-{cell}", "registry-api-{cell}", "audit-service-{cell}",
                                     "portal-{cell}", AGENTS, "ontop-slot-*-{cell}"] + DATABASES, "front-door.md"),
    ("ING-19", ["ingest-batch-{cell}"], ["serving-db-{cell}", AGENTS, "internet"], "ingest.md"),
    ("KCK-13", ["portal-{cell}"], ["session-service-{cell}"], "keycloak-realm.md"),
    ("KCK-14", [AGENTS, "query-api-{cell}", "llm-gateway-{cell}"], ["keycloak"], "keycloak-realm.md"),
    ("KCK-15", [EVERYONE], ["identity-db"], "keycloak-realm.md"),
    ("LLM-31", ["local-llm-{cell}"], ["query-api-{cell}", "ask-service-{cell}", "serving-db-{cell}", "embedding-{cell}",
                                      "llm-egress-{cell}", "internet"], "llm-gateway.md"),
    ("LLC-07", ["local-llm-{cell}"], ["internet", "serving-db-{cell}", "local-llm-{other}"], "local-model.md"),
    ("LLC-08", [EVERYONE], ["local-llm-{cell}"], "local-model.md"),
    ("ONT-19 (no route part)", ["tick-ingest-{cell}", AGENTS], ["ontop-slot-*-{cell}"], "ontop-supervisor.md"),
    ("ONT-20 (Neo4j form)", ["query-api-{cell}"], ["neo4j-steward*-{cell}"], "neo4j-supervisor.md"),
    ("ONT-23", ["ontop-slot-*-{cell}"], ["record-db-{cell}", "internet"], "ontop-supervisor.md"),
    ("OVS-15", ["portal-{cell}"], ["oversight-service-{cell}"], "oversight-service.md"),
    ("POL-24", [AGENTS, "portal-{cell}"], ["opa-{cell}"], "policy-bundle.md"),
    ("PRT-16", ["portal-{cell}"], ["session-service-{cell}", "query-api-{cell}", "llm-gateway-{cell}", AGENTS,
                                   "audit-service-{cell}", "platform-db-{cell}", "serving-db-{cell}", "record-db-{cell}",
                                   "live-db-{cell}", "audit-db-{cell}", "ontop-slot-*-{cell}",
                                   "oversight-service-{cell}"], "portal-backend.md"),
    ("PRT-17 (no route part)", ["portal-{cell}"], ["session-service-{cell}"], "portal-backend.md"),
    ("BLD-24", ["projection-builder-{cell}"], [AGENTS, "portal-{cell}", "internet"], "projection-builder.md"),
    ("QRY-23", ["query-api-{cell}"], ["neo4j-steward*-{cell}", "record-db-{cell}"],
     "query-api.md"),
    ("SES-19", ["portal-{cell}"], ["session-service-{cell}"], "session-service.md"),
    ("TIN-11", ["tick-ingest-{cell}"], ["serving-db-{cell}", "ontop-slot-*-{cell}"], "tick-ingest.md"),
    ("TRP-08", ["tick-replay-{cell}"], ["record-db-{cell}", "live-db-{cell}", "serving-db-{cell}", "internet"],
     "tick-replay.md"),
    ("XRB-12", ["xregion-broker"], ["portal-{cell}", "registry-api-{cell}", "audit-service-{cell}", AGENTS,
                                    "llm-gateway-{cell}"] + DATABASES, "xregion-broker.md"),
    ("POL-24 (stack form, opa TESTPLAN)", ["agent-risk-m001-{cell}", "agent-research-public-{cell}", "portal-{cell}"],
     ["opa-{cell}"], "deploy/images/opa/TESTPLAN.md"),
    ("BLD-24 (TESTPLAN)", ["projection-builder-{cell}"], [AGENTS, "portal-{cell}", "internet"],
     "services/projection-builder/TESTPLAN.md"),
    ("DBS-16 (TESTPLAN)", ["tick-ingest-{cell}", "portal-{cell}", AGENTS], ["serving-db-{cell}"],
     "services/projection-builder/TESTPLAN.md"),
]

# Callers a case's "from" leaves out because the design lets them reach the target (sources only).
EXEMPT = {
    "D14 anything but audit-service -> audit-db": {"audit-service-{cell}", "audit-db-{cell}"},
    "AUD-17": {"audit-service-{cell}", "audit-db-{cell}"},
    "DBA-11": {"audit-service-{cell}", "audit-db-{cell}"},
    "KCK-15": {"keycloak", "identity-db"},
    "LLC-08": {"llm-gateway-{cell}", "local-llm-{cell}"},
    "D14 one cell -> the other cell": set(),
}


def _expand(patterns: list[str], cell: str, names: set[str]) -> set[str]:
    other = "us" if cell == "eu" else "eu"
    out: set[str] = set()
    for pattern in patterns:
        if pattern == "internet":
            out.add("internet")
            continue
        concrete = pattern.format(cell=cell, other=other)
        out.update(n for n in names if fnmatch.fnmatchcase(n, concrete))
    return out


def expand(names: set[str]) -> list[tuple[str, str, set[str], set[str], str]]:
    """(case, cell, sources, targets, source document) for both cells, over the given service names."""
    out = []
    for case, sources, targets, where in CASES:
        for cell in ("eu", "us"):
            exempt = _expand(sorted(EXEMPT.get(case, set())), cell, names)
            src = _expand(sources, cell, names) - exempt
            dst = _expand(targets, cell, names)
            if case.startswith("D14 one cell"):
                # global services (no cell suffix) are shared by design (decision Q2)
                src = {s for s in src if s.endswith("-" + cell)}
            out.append((case, cell, src, dst, where))  # the judge never asks a container about itself
    return out
