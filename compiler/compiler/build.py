"""The whole run: read and check the sources, generate every file in memory, write, compare."""

from __future__ import annotations

import pathlib

from . import COMPILER_VERSION, agents, catalog, ontop, policy, products, records, surface
from . import graphmap as gm
from . import translate as trl
from . import sources as src
from . import templates as tpl
from .common import CompileError, Problem, Problems, dump_json, sha256_hex, text_bytes

# The parts of the release fingerprint (7.9): every generated file but release.json and the
# bundle's .manifest lies in exactly one part. "ontology" is taken over the ontology's source files.
PARTS = {
    "checks": ("checks/", "ingest/", "catalog/", "taxonomies/"),
    "contracts": ("contracts/", "openapi/", "mcp/", "instructions/", "questions/", "builder/"),
    "mappings": ("ontop/",),
    "graph": ("graph/",),  # and builder/*.export.json (7.9; from branch 43)
    "policy": ("policy/",),
    "record_migrations": ("db/record/",),
    "templates": ("templates/",),
}
MANIFEST_PATH = "policy/bundle/.manifest"


class Result:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.origins: dict[str, list[str]] = {}
        self.notes: list[str] = []

    def put(self, path: str, content, origins) -> None:
        if isinstance(content, (dict, list)):
            data = dump_json(content)
        elif isinstance(content, str):
            data = text_bytes(content)
        else:
            data = content
        self.files[path] = data
        self.origins[path] = sorted(set(origins))


def validate(root: pathlib.Path) -> src.Sources:
    """Read the sources and apply every rule of section 8. Raises CompileError."""
    problems = Problems(root)
    sources = src.load(root, problems)
    problems.raise_if_any()  # a file that does not parse stops here: the checks below need them all
    docs = sources.policy.documents
    caps = docs["caps.yaml"]
    for file, code, message in policy.check(sources):
        problems.add(f"{sources.policy.folder}/{file}", code, message, line=1)

    for product in sources.products:
        for file, code, message in products.check(sources, product) + products.freshness_problems(product):
            problems.add(f"{product.folder}/{file}", code, message, needle=_needle(message))
    if not problems.items:
        for product, code, message in products.check_lineage(sources.products):
            problems.add(f"{product.folder}/product.yaml", code, message, needle="lineage")

    for name, agent in sources.agents.items():
        base = agent.folder
        contract_problems = agents.check_contract(sources, name, agent)
        for code, message in contract_problems:
            problems.add(f"{base}/contract.yaml", code, message, needle=_needle(message))
        for code, message in agents.check_settings(name, agent):
            problems.add(f"{base}/{'instructions.md' if code == 'instructions_rule' else 'agent.yaml'}", code, message)
        if contract_problems:
            continue
        for code, message in agents.check_projection(sources, name, agent, caps):
            problems.add(f"{base}/projection.yaml", code, message, needle=_needle(message))
        for operation, found in agents.check_templates(sources, name, agent).items():
            template = agent.templates[operation]
            for code, message in found:
                problems.add(_template_file(template, code), code, message, needle=_needle(message))
        for code, message in agents.check_questions(sources, name, agent):
            problems.add(f"{base}/questions.yaml", code, message, needle=message.split(":", 1)[0])
    for name, system in sources.systems.items():
        for code, message in agents.check_system(sources, name, system):
            problems.add(f"{system.folder}/registration.yaml" if code == "unknown_scope" else f"{system.folder}/contract.yaml",
                         code, message, needle=_needle(message))
    for code, message in gm.problems(sources.ontology):
        problems.add(sources.ontology.source_files[0] if sources.ontology.source_files else "ontology", code, message)
    problems.raise_if_any()
    return sources


# Codes that the Cypher checker gives for the text of a .cypher file (drawing 07).
CYPHER_TEXT_CODES = ("cypher_syntax", "clause_not_allowed", "function_not_allowed", "procedure_not_allowed",
                     "compiler_only_function", "unbounded_pattern", "limit_in_template", "label_not_in_contract",
                     "decimal_expression", "deny_unfilterable", "pattern_kind")


def _template_file(template, code: str) -> str:
    """The file a template problem is reported in: the query file for a rule of the query."""
    if code in ("forbidden_sparql", "unknown_term", "term_outside_contract") and template.rq_path:
        return template.rq_path
    if code in CYPHER_TEXT_CODES + ("unknown_term", "term_outside_contract") and template.cypher_path:
        return template.cypher_path
    return template.spec_path


def _needle(message: str) -> str | None:
    """A word of the message to find the line by: the first ifp: term or name before a colon."""
    for word in message.replace(",", " ").split():
        if word.startswith(("ifp:", "?")) and len(word) > 4:
            return word.rstrip(".;:)")
    head = message.split(":", 1)[0].split(".")[-1].split()[-1] if ":" in message else None
    return head


def generate(root: pathlib.Path, translator: str | None = None) -> Result:
    """Every file the compiler owns: {path under generated/: bytes}. Raises CompileError.

    The member translated_sql of the graph templates (translate.py): with `translator` (the
    address of the translator, build --translate) it is made again for every graph template;
    without it the committed member is read back where its basis is unchanged."""
    root = pathlib.Path(root).resolve()
    sources = validate(root)
    onto = sources.ontology
    out = Result()
    onto_files = onto.source_files

    migration_files, problems = records.migrations(onto, root / "generated" / records.FOLDER)
    if problems:
        raise CompileError(problems)
    for path, content in migration_files.items():
        out.put(path, content, onto_files)

    for product in sources.products:
        files = [f"{product.folder}/{n}" for n in ("contract.odcs.yaml", "mapping.yaml", "product.yaml")]
        out.put(f"ingest/{product.id}.plan.json", products.ingest_plan(onto, product), files + onto_files)
        out.put(f"checks/{product.id}.checks.json", products.checks(onto, product), files + onto_files)
    out.put("catalog/products.json", products.catalog_products(sources),
            [f"{p.folder}/{n}" for p in sources.products for n in ("contract.odcs.yaml", "product.yaml")])
    out.put("catalog/glossary.json", catalog.glossary(onto), onto_files)
    for scheme in onto.schemes:
        out.put(f"taxonomies/{scheme.name}.json", catalog.taxonomy(scheme), [scheme.source])

    parity = []
    for name, (document, owner) in sources.contracts.items():
        is_system = isinstance(owner, src.System)
        agent = sources.agents[document["projection"]] if is_system else owner
        own = [f"{owner.folder}/contract.yaml"] + ([f"{owner.folder}/registration.yaml"] if is_system else [])
        agent_files = [f"{agent.folder}/contract.yaml", f"{agent.folder}/projection.yaml"]
        template_files = [p for op in document.get("operations") or [] for p in agent.templates[op].paths]

        compiled = agents.compiled_templates(sources, name, document, agent)
        for operation, item in compiled.items():
            t = agent.templates[operation]
            out.put(f"templates/{name}/{operation}.json", item, own + t.paths + onto_files)
        display = owner.registration.get("display_name") if is_system else agent.settings.get("display_name")
        settings = None if is_system else agent.settings
        out.put(f"contracts/{name}.json", agents.compiled_contract(document, agent, settings, display),
                own + template_files + ([] if is_system else [f"{agent.folder}/agent.yaml"]))

        view = tpl.ContractView(onto, agent.contract.get("terms"))
        out.put(f"graph/deny/{name}.json", gm.deny_expansion(name, agent.contract), agent_files)
        out.put(f"ontop/{name}/mapping.obda", ontop.contract_mapping(view), agent_files + onto_files)
        out.put(f"ontop/{name}/ontology.ttl",
                ontop.ontology_ttl(onto, view.classes, view.relations, view.all_props(), view.attributes(), build=True),
                agent_files + onto_files)

        ops = surface.operations(document, agent.templates, agent.projection, view.classes)
        document_openapi = surface.openapi(document, ops)
        tools = surface.tool_list(document, ops)
        parity += [Problem(f"{owner.folder}/contract.yaml", 1, code, f"contract {name}: {message}")
                   for code, message in surface.parity_problems(document_openapi, tools)]
        out.put(f"openapi/{name}.openapi.json", document_openapi, own + template_files + agent_files)
        out.put(f"mcp/{name}.tools.json", tools, own + template_files + agent_files)
    if parity:
        raise CompileError(parity)

    label_map_bytes = dump_json(gm.label_map(onto))
    out.put("graph/label_map.json", label_map_bytes, onto_files)
    for name, agent in sources.agents.items():
        projection = agent.projection["projection"]
        out.put(f"builder/{projection}.plan.json", agents.builder_plan(sources, agent),
                [f"{agent.folder}/projection.yaml", f"{agent.folder}/contract.yaml"] + onto_files
                + [f"{p.folder}/mapping.yaml" for p in sources.products])
        out.put(f"builder/{projection}.export.json",
                gm.export_plan(onto, tpl.ContractView(onto, agent.contract.get("terms")), agent.projection,
                               label_map_bytes),
                [f"{agent.folder}/projection.yaml", f"{agent.folder}/contract.yaml"] + onto_files)
        routing, tests = agents.question_forms(name, agent.questions)
        out.put(f"questions/{name}.json", routing, [f"{agent.folder}/questions.yaml"])
        out.put(f"questions/{name}.tests.json", tests, [f"{agent.folder}/questions.yaml"])
        out.put(f"instructions/{name}.md", agent.instructions, [f"{agent.folder}/instructions.md"])

    out.put("templates/_platform/identity_probe.json", tpl.IDENTITY_PROBE, ["compiler/compiler/templates.py"])
    for name, template in sorted(tpl.PLATFORM_NEO4J.items()):
        out.put(f"templates/_platform/{name}.json", template, ["compiler/compiler/templates.py"])
    out.put("ontop/steward/mapping.obda", ontop.steward_mapping(onto), onto_files)
    out.put("ontop/steward/lenses.json", ontop.steward_lenses(onto), onto_files)
    out.put("ontop/steward/ontology.ttl",
            ontop.ontology_ttl(onto, list(onto.classes), list(onto.relations), set(onto.properties),
                               set(onto.attribute_names()), build=False), onto_files)

    policy_sources = [f"{sources.policy.folder}/{n}" for n in src.POLICY_FILES]
    contract_sources = sorted(f"{owner.folder}/contract.yaml" for _, owner in sources.contracts.values())
    bundle, problems = policy.bundle_files(root)
    if problems:
        raise CompileError(problems)
    renderer = [policy.RENDERER]
    for path, data in bundle.items():
        if path.endswith((".manifest", "data.json")):
            origin = policy_sources + contract_sources + renderer
        else:
            origin = [f"{sources.policy.folder}/rego/{path.rsplit('/', 1)[1].replace('authz', 'system_authz')}"] + renderer
        out.put(path, data, origin)

    if translator is None:
        members, out.notes = trl.read_back(out.files, committed_files(root / "generated"))
    else:
        try:
            members, problems = trl.translate(out.files, translator)
        except trl.Untranslatable as error:
            raise CompileError([Problem("compiler/compiler/translate.py", 1, "translation_failed", str(error))])
        if problems:
            raise CompileError([Problem(text.split(":", 1)[0], 1, "translation_failed", text.split(": ", 1)[1])
                                for text in problems])
    trl.apply(out.files, members)

    parts = _parts(out.files, onto)
    if policy.revision(out.files) != parts["policy"]:
        raise CompileError([Problem(policy.RENDERER, 1, "syntax", "the bundle's revision is not the policy part of "
                                                                  "release.json (generated-layout.md, 7.9)")])
    digests = {path: sha256_hex(data) for path, data in out.files.items()}
    release = "sha256:" + sha256_hex("".join(f"{k} {parts[k]}\n" for k in sorted(parts)).encode("utf-8"))
    out.put("release.json", {
        "compiler_version": COMPILER_VERSION,
        "contract_versions": {name: str(document["version"]) for name, (document, _) in sources.contracts.items()},
        "files": {path: "sha256:" + digest for path, digest in sorted(digests.items())},
        "instructions": {name: "sha256:" + sha256_hex(agent.instructions) for name, agent in sources.agents.items()},
        "ontology_version": onto.version,
        "parts": parts,
        "release": release,
    }, sorted({o for origins in out.origins.values() for o in origins}))
    return out


def _part(lines) -> str:
    return "sha256:" + sha256_hex("".join(f"{path} {digest}\n" for path, digest in sorted(lines)).encode("utf-8"))


def _part_of(path: str) -> str | None:
    if path.startswith("builder/") and path.endswith(".export.json"):
        return "graph"
    return next((name for name, prefixes in PARTS.items() if path.startswith(prefixes)), None)


def _parts(files: dict, onto) -> dict:
    parts = {"ontology": _part(onto.source_digests.items())}
    for name in PARTS:
        parts[name] = _part((p, sha256_hex(d)) for p, d in files.items()
                            if _part_of(p) == name and p != MANIFEST_PATH)
    return parts


# --- Writing and comparing ---------------------------------------------------------------------


def committed_files(folder: pathlib.Path) -> dict:
    """Every file under a generated/ folder but the README pages."""
    found = {}
    if not folder.is_dir():
        return found
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.name != "README.md":
            found[path.relative_to(folder).as_posix()] = path.read_bytes()
    return found


def write(files: dict, out: pathlib.Path) -> list[str]:
    """Write the files; remove generated files that are no longer generated. Returns the removed."""
    removed = []
    for path in sorted(set(committed_files(out)) - set(files)):
        (out / path).unlink()
        removed.append(path)
    for path, data in sorted(files.items()):
        target = out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_bytes() != data:
            target.write_bytes(data)
    return removed


def compare(files: dict, folder: pathlib.Path) -> list[str]:
    committed = committed_files(folder)
    return sorted(path for path in set(files) | set(committed) if files.get(path) != committed.get(path))
