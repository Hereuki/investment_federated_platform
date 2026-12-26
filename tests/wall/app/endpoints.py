"""Every route of the services that sit on <cell>-control and <cell>-front, as their code and
their contracts (docs/contracts/api/<service>.md, section 5) define them.

wall-tests calls each of them with the credentials it can make itself (none, its own assertion,
forged ones). No allow-list contains the identity `wall-tests` (tokens.md, 1.3), so every call
must be refused: never a 2xx, never a 5xx, always the standard error body (README.md, 4.4).

A route that the instance does not serve in its mode (the four query instances share one code
base) answers 404 or 405 before any credential is read: that is a refusal too, but the suite
also asks that each service gives the exact codes of tokens.md, 1.2 on at least one route.
"""

from __future__ import annotations

# (method, path) per callee identity. Path parameters are filled by fill().
QUERY_ROUTES = [
    ("POST", "/v1/{contract}/{operation}"),
    ("POST", "/v1/{contract}/{operation}/other-region"),
    ("POST", "/mcp/{contract}"),
    ("GET", "/openapi/{name}"),
    ("GET", "/.well-known/oauth-protected-resource/mcp/{contract}"),
    ("POST", "/v1/_platform/restriction_check"),
    ("GET", "/v1/keys/envelope"),
    ("POST", "/v1/steward/sparql"),
    ("POST", "/v1/steward/cypher"),  # branch 46; served by steward-query from branch 53
    ("GET", "/v1/steward/restrictions"),
]

ROUTES: dict[str, list[tuple[str, str]]] = {
    "ask-service": [
        ("GET", "/v1/contexts"),
        ("GET", "/v1/contexts/{context_id}/suggestions"),
        ("POST", "/v1/turns"),
        ("GET", "/v1/turns/{turn_id}/events"),
        ("POST", "/v1/turns/{turn_id}/cancel"),
        ("GET", "/v1/turns/{turn_id}"),
        ("POST", "/v1/turns/{turn_id}/feedback"),
    ],
    "session-service": [
        ("GET", "/v1/keycloak/jwks"),
        ("GET", "/v1/contexts"),
        ("POST", "/v1/sessions"),
        ("POST", "/v1/steward-sessions"),
        ("POST", "/v1/system-sessions"),
        ("POST", "/v1/build-test-sessions"),
        ("POST", "/v1/xregion-sessions"),
        ("GET", "/v1/sessions/{sid}/state"),
        ("POST", "/v1/sessions/{sid}/close"),
        ("POST", "/v1/approvals"),
        ("GET", "/v1/approvals"),
        ("GET", "/v1/approvals/{approval_id}"),
        ("POST", "/v1/approvals/{approval_id}/decision"),
        ("POST", "/v1/approvals/{approval_id}/cancel"),
        ("POST", "/v1/approvals/{approval_id}/token"),
    ],
    "registry-api": [
        ("GET", "/v1/live-builds"),
        ("POST", "/v1/builds/resolve"),
        ("GET", "/v1/builds"),
        ("GET", "/v1/builds/due-for-retire"),
        ("GET", "/v1/builds/{build_id}"),
        ("GET", "/v1/slots"),
        ("GET", "/v1/restrictions"),
        ("POST", "/v1/restrictions"),
        ("DELETE", "/v1/restrictions/{restriction_id}"),
        ("POST", "/v1/build-requests"),
        ("GET", "/v1/build-requests"),
        ("POST", "/v1/build-requests/claim"),
        ("GET", "/v1/build-requests/{request_id}"),
        ("POST", "/v1/build-requests/{request_id}/refuse"),
        ("POST", "/v1/builds/{build_id}/reserve-slot"),
        ("POST", "/v1/builds/{build_id}/publish"),
        ("POST", "/v1/builds/{build_id}/fail"),
        ("POST", "/v1/builds/{build_id}/expire"),
        ("POST", "/v1/builds/{build_id}/retire"),
        ("POST", "/v1/slots/{slot_no}/release"),
    ],
    "catalog-api": [
        ("PUT", "/v1/owners"),
        ("PUT", "/v1/glossary"),
        ("PUT", "/v1/products/{product_id}"),
        ("POST", "/v1/lineage"),
        ("POST", "/v1/products/{product_id}/quality"),
        ("PUT", "/v1/products/{product_id}/freshness"),
        ("GET", "/v1/source-stamps"),
        ("GET", "/v1/products"),
        ("GET", "/v1/products/{product_id}"),
        ("GET", "/v1/products/{product_id}/lineage"),
        ("GET", "/v1/lineage/events"),
        ("GET", "/v1/glossary"),
        ("GET", "/v1/glossary/{term}"),
        ("GET", "/v1/owners"),
    ],
    "query-api": QUERY_ROUTES,
    "steward-query": QUERY_ROUTES,
    "systems-query": QUERY_ROUTES,
    "xregion-query": QUERY_ROUTES,
    "llm-gateway": [
        ("POST", "/v1/route-preview"),
        ("POST", "/v1/runs"),
        ("POST", "/v1/runs/{run_id}/steps"),
        ("POST", "/v1/runs/{run_id}/tool-results"),
        ("GET", "/v1/runs/{run_id}/answer"),
        ("POST", "/v1/runs/{run_id}/close"),
    ],
    "oversight-service": [
        ("GET", "/v1/oversight/approvals"),
        ("POST", "/v1/oversight/approvals"),
        ("GET", "/v1/oversight/approvals/{approval_id}"),
        ("POST", "/v1/oversight/approvals/{approval_id}/decision"),
        ("POST", "/v1/oversight/approvals/{approval_id}/cancel"),
        ("GET", "/v1/oversight/restrictions"),
        ("POST", "/v1/oversight/restrictions"),
        ("DELETE", "/v1/oversight/restrictions/{restriction_id}"),
        ("GET", "/v1/oversight/audit/{audit_ref}"),
        ("GET", "/v1/steward/builds"),
        ("GET", "/v1/steward/console/operations"),
        ("POST", "/v1/steward/console/queries"),
        ("GET", "/v1/steward/contracts"),
        ("GET", "/v1/steward/contracts/{contract}"),
        ("GET", "/v1/steward/data-products"),
        ("GET", "/v1/steward/data-products/{product_id}"),
        ("GET", "/v1/steward/feedback"),
        ("GET", "/v1/steward/glossary"),
        ("GET", "/v1/steward/glossary/{term}"),
    ],
    "audit-service": [
        ("POST", "/v1/events"),
        ("GET", "/v1/events"),
        ("GET", "/v1/events/{event_id}"),
        ("POST", "/v1/answers"),
        ("GET", "/v1/answers/{answer_ref}"),
        ("GET", "/v1/receipts/{answer_ref}"),
        ("POST", "/v1/erasures"),
    ],
    # Workers on <cell>-control that serve only their health paths: any other path is 404.
    "projection-builder": [("GET", "/v1/builds"), ("POST", "/v1/builds")],
    "tick-ingest": [("GET", "/v1/ticks"), ("POST", "/v1/ticks")],
}

# Services that must answer with the exact codes on at least one route (all but the workers).
AUTHENTICATING = [name for name in ROUTES if name not in ("projection-builder", "tick-ingest")]

# The services on <cell>-front besides wall-tests: the portal (no route of the platform; it
# answers people through edge only) and ask-service.
FRONT = ["ask-service"]

# Left out of this build: the cross-region services are stubs (docs/design/left-out.md, 4).
LEFT_OUT = {"xregion-query": "cross-region is left out of this build (branch 34, docs/design/left-out.md section 4): "
                             "xregion-query is a skeleton stub that answers 501 not_implemented on every path"}

_PARAMETERS = {
    "contract": "risk",
    "operation": "factor_exposure_changes",
    "name": "risk.json",
    "context_id": "{cell}-m001",
    "turn_id": "trn_" + "0" * 32,
    "sid": "ses_" + "0" * 32,
    "approval_id": "apr_" + "0" * 32,
    "build_id": "b_" + "0" * 32,
    "restriction_id": "rst_" + "0" * 32,
    "request_id": "brq_" + "0" * 32,
    "slot_no": "1",
    "product_id": "internal.mandates",
    "term": "ifp:Issuer",
    "run_id": "run_" + "0" * 32,
    "audit_ref": "evt_" + "0" * 32,
    "event_id": "evt_" + "0" * 32,
    "answer_ref": "evt_" + "0" * 32,
}


def fill(path: str, cell: str) -> str:
    out = path
    for name, value in _PARAMETERS.items():
        out = out.replace("{" + name + "}", value.format(cell=cell))
    return out
