"""The generated files baked into the image (api/query-api.md, section 2; generated-layout.md, 7).

    /app/generated/contracts/<contract>.json          compiled contracts (7.10)
    /app/generated/templates/<contract>/<op>.json      compiled templates (7.5)
    /app/generated/templates/_platform/identity_probe.json
    /app/generated/openapi/<contract>.openapi.json     served unchanged (5.3)
    /app/generated/mcp/<contract>.tools.json           the MCP tool lists (5.2)
    /app/generated/policy/data.json                    caps; the registered wall scopes
    /app/generated/release.json                        the release fingerprint (7.9)
    /app/generated/catalog/glossary.json               which classes describe a person (audit
                                                       payload subjects, api/audit-service.md 4.3)
    /app/generated/graph/deny/<contract>.json          the deny expansion per contract (from branch
                                                       45; generated-layout.md 7.13); absent until
                                                       the compiler writes it (branch 43)

Everything is read once at start. A missing or unreadable file, or files that do not fit
together, stop the start (GeneratedProblem): no request could be answered safely without them.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from ifp_common.release import load_release

GENERATED_DIR = "/app/generated"
PLATFORM_OPERATIONS = ("semantic_search", "series_at", "latest_value", "request_build", "catalog_lookup",
                       "query_plan")  # query_plan: branch 56b, docs/contracts/query-plans.md
OTHER_REGION_SUFFIX = "__other_region"

# The caller kind of a contract decides which instance serves it (api/query-api.md, 2).
CALLER_KIND_OF_MODE = {"agents": "agent", "systems": "system"}


class GeneratedProblem(Exception):
    """The generated files cannot be used. The text names the file, never a value."""


def _read(path: str) -> dict:
    try:
        with open(path, "rb") as handle:
            document = json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise GeneratedProblem(f"{path} is missing") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise GeneratedProblem(f"{path} cannot be read as JSON") from None
    if not isinstance(document, dict):
        raise GeneratedProblem(f"{path} is not a JSON object")
    return document


def snake(term: str) -> str:
    """ifp:ClientContact -> client_contact (the class segment of an entity address)."""
    name = term.split(":", 1)[-1]
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


@dataclass
class Generated:
    contracts: dict[str, dict]
    templates: dict[tuple[str, str], dict]
    probe: dict
    openapi: dict[str, bytes]
    request_schemas: dict[tuple[str, str], dict]
    components: dict[str, dict]
    tools: dict[str, dict]
    policy: dict
    release: dict
    person_classes: frozenset[str]
    served: frozenset[str] = field(default_factory=frozenset)
    deny: dict[str, dict] = field(default_factory=dict)   # graph/deny/<contract>.json by contract
    plans: dict[str, dict] = field(default_factory=dict)  # plans/<contract>.json by contract (branch 56b)

    # ------------------------------------------------------------------ reading

    @classmethod
    def load(cls, folder: str = GENERATED_DIR, *, mode: str = "agents") -> "Generated":
        contracts: dict[str, dict] = {}
        contract_dir = os.path.join(folder, "contracts")
        try:
            names = sorted(os.listdir(contract_dir))
        except OSError:
            raise GeneratedProblem(f"{contract_dir} is missing") from None
        for name in names:
            if name.endswith(".json"):
                contract = _read(os.path.join(contract_dir, name))
                if contract.get("contract") != name[: -len(".json")]:
                    raise GeneratedProblem(f"{contract_dir}/{name} names another contract")
                contracts[contract["contract"]] = contract
        if not contracts:
            raise GeneratedProblem(f"{contract_dir} holds no contract")

        templates: dict[tuple[str, str], dict] = {}
        openapi: dict[str, bytes] = {}
        schemas: dict[tuple[str, str], dict] = {}
        components: dict[str, dict] = {}
        tools: dict[str, dict] = {}
        for contract in contracts:
            folder_t = os.path.join(folder, "templates", contract)
            for name in sorted(os.listdir(folder_t)) if os.path.isdir(folder_t) else []:
                if name.endswith(".json"):
                    template = _read(os.path.join(folder_t, name))
                    if template.get("contract") != contract or template.get("operation") != name[: -len(".json")]:
                        raise GeneratedProblem(f"{folder_t}/{name} names another operation")
                    templates[(contract, template["operation"])] = template
            path = os.path.join(folder, "openapi", f"{contract}.openapi.json")
            try:
                with open(path, "rb") as handle:
                    openapi[contract] = handle.read()
            except OSError:
                raise GeneratedProblem(f"{path} is missing") from None
            document = _read(path)
            components[contract] = document.get("components", {}).get("schemas", {})
            for route, item in (document.get("paths") or {}).items():
                post = (item or {}).get("post") or {}
                operation_id = post.get("operationId")
                schema = (post.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema"))
                if not isinstance(operation_id, str) or not isinstance(schema, dict):
                    raise GeneratedProblem(f"{path}: the path {route} has no operation id or no request schema")
                schemas[(contract, operation_id)] = schema
            tools[contract] = _read(os.path.join(folder, "mcp", f"{contract}.tools.json"))

        probe = _read(os.path.join(folder, "templates", "_platform", "identity_probe.json"))
        policy = _read(os.path.join(folder, "policy", "data.json"))
        try:
            release = load_release(os.path.join(folder, "release.json"))
        except FileNotFoundError:
            raise GeneratedProblem(f"{folder}/release.json is missing") from None
        except (OSError, ValueError) as exc:
            raise GeneratedProblem(str(exc)) from None
        glossary = _read(os.path.join(folder, "catalog", "glossary.json"))
        person_classes = frozenset(
            snake(term["term"]) for term in glossary.get("terms", [])
            if isinstance(term, dict) and term.get("describes_person") is True and term.get("kind") == "class"
        )
        kind = CALLER_KIND_OF_MODE.get(mode)
        served = frozenset(name for name, contract in contracts.items()
                           if kind is not None and (contract.get("caller") or {}).get("kind") == kind)
        deny: dict[str, dict] = {}
        deny_dir = os.path.join(folder, "graph", "deny")
        for name in sorted(os.listdir(deny_dir)) if os.path.isdir(deny_dir) else []:
            if name.endswith(".json"):
                deny[name[: -len(".json")]] = _read(os.path.join(deny_dir, name))
        # The vocabularies of query plans (docs/contracts/query-plans.md, 2): one per contract that
        # lists query_plan, checked against the label map; a missing or disagreeing file stops the start.
        plans: dict[str, dict] = {}
        label_map = None
        for name, contract in contracts.items():
            if "query_plan" not in (contract.get("platform_operations") or []):
                continue
            from ifp_common import query_plan

            if label_map is None:
                label_map = _read(os.path.join(folder, "graph", "label_map.json"))
            vocab = _read(os.path.join(folder, "plans", f"{name}.json"))
            try:
                query_plan.check_vocabulary(vocab, label_map)
            except ValueError as exc:
                raise GeneratedProblem(f"plans/{name}.json: {exc}") from None
            if vocab.get("contract") != name:
                raise GeneratedProblem(f"plans/{name}.json names another contract")
            plans[name] = vocab
        generated = cls(contracts, templates, probe, openapi, schemas, components, tools, policy, release,
                        person_classes, served, deny, plans)
        generated.check()
        return generated

    # ------------------------------------------------------------------ consistency

    def check(self) -> None:
        """Every operation of every served contract has a compiled template with the identity
        check, an input schema in the OpenAPI document and a tool of the same name; the probe
        has both forms; the caps the query API reads are there."""
        if not isinstance(self.probe.get("sql"), str):
            raise GeneratedProblem("templates/_platform/identity_probe.json lacks its SQL form")
        caps = (self.policy.get("ifp") or {}).get("caps") or {}
        for name in ("xregion_min_group_size", "xregion_queries_per_session"):
            if not isinstance(caps.get(name), int):
                raise GeneratedProblem(f"policy/data.json has no cap {name}")
        for contract in sorted(self.served):
            document = self.contracts[contract]
            tool_names = {tool.get("name") for tool in self.tools[contract].get("tools", [])}
            for entry in document.get("operations", []):
                operation = entry.get("name")
                template = self.templates.get((contract, operation))
                if template is None:
                    raise GeneratedProblem(f"templates/{contract}/{operation}.json is missing")
                if template.get("identity_check") is not True or "_build_id" not in template.get("platform_slots", []):
                    raise GeneratedProblem(f"templates/{contract}/{operation}.json has no build-identity check")
                if bool(template.get("aggregate")) != bool(entry.get("aggregate")):
                    raise GeneratedProblem(f"templates/{contract}/{operation}.json and the contract differ on aggregate")
                if (contract, operation) not in self.request_schemas or operation not in tool_names:
                    raise GeneratedProblem(f"openapi or mcp of {contract} lacks the operation {operation}")
            for operation in document.get("platform_operations", []):
                if operation not in PLATFORM_OPERATIONS:
                    raise GeneratedProblem(f"contracts/{contract}.json names an unknown platform operation")
                if (contract, operation) not in self.request_schemas or operation not in tool_names:
                    raise GeneratedProblem(f"openapi or mcp of {contract} lacks the operation {operation}")

    # ------------------------------------------------------------------ look-ups

    def operation_kind(self, contract: str, operation: str) -> str | None:
        """'template' or 'platform' when `operation` is one of the contract's; None otherwise."""
        document = self.contracts.get(contract)
        if document is None:
            return None
        if operation in {entry.get("name") for entry in document.get("operations", [])}:
            return "template"
        if operation in document.get("platform_operations", []):
            return "platform"
        return None

    def caps(self) -> dict:
        return self.policy["ifp"]["caps"]

    def template_id(self, contract: str, operation: str) -> str:
        """The id a Neo4j slot supervisor knows the compiled Cypher of a template by (drawing 07:
        POST /v1/run by template id only): `template_id` of the compiled template, by default
        <contract>/<operation>."""
        template = self.templates[(contract, operation)]
        return str(template.get("template_id") or f"{contract}/{operation}")

    def deny_expansion(self, contract: str) -> dict:
        """graph/deny/<contract>.json (generated-layout.md 7.13): {"contract", "rounds", "steps":
        [{"relation", "deny": "subject" | "object", "sql": "... = ANY($1::text[])"}]}. A contract
        with a traversal or algorithm template must have it (its steps may be []); a step without
        its one parameter is refused at start."""
        document = self.deny.get(contract)
        steps = document.get("steps") if isinstance(document, dict) else None
        rounds = document.get("rounds") if isinstance(document, dict) else None
        if (document is None or document.get("contract") != contract or not isinstance(steps, list)
                or isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 0
                or not all(isinstance(step, dict) and isinstance(step.get("sql"), str) and "$1" in step["sql"]
                           and step.get("deny") in ("subject", "object") for step in steps)):
            raise GeneratedProblem(f"graph/deny/{contract}.json is missing or cannot be used")
        return document

    def release_fields(self) -> dict:
        """The fields of release.loaded (api/query-api.md, 10)."""
        return {name: self.release[name] for name in
                ("release", "ontology_version", "compiler_version", "parts", "contract_versions")}

    def versions(self, contract: str) -> dict:
        """The envelope's `versions` (tokens.md, 4.3): the contract's and the ontology's
        version, and the mapping, policy and release fingerprints of release.json. `mapping`
        quotes the part `graph` (the label map, the deny expansions and the export plans;
        generated-layout.md 7.9)."""
        document = self.contracts[contract]
        parts = self.release.get("parts") or {}
        return {
            "contract": document["version"],
            "ontology": self.release["ontology_version"],
            "mapping": parts.get("graph"),
            "policy": parts.get("policy"),
            "release": self.release["release"],
        }
