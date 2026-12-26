"""The reserved fall-back: `translated_sql` in compiled graph templates (generated-layout.md, 7.5;
api/ontop-supervisor.md, 10.2; decision D14).

`python -m compiler build --translate` asks Ontop 5.5.0, in its development mode, for the SQL of
each compiled graph template and stores it in the template:

    "translated_sql": {"sql": "SELECT ... $1 ... $2 ...", "parameters": ["_build_id", ...],
                       "columns": ["holding", "fund", ...], "ontop_version": "5.5.0"}

How:

1. Every slot of the compiled SPARQL is filled with a marker constant: a platform slot or a
   string or enum parameter with the string "ZZIFPP<n>ZZ" / "ZZIFPM<n>ZZ", an entity parameter
   with the address <https://ifp.example/id/<class>/ZZIFPM<n>ZZ>. Other encoders are refused
   (no template uses them; their values cannot be told apart in the SQL).
2. The translator (compiler/translator/, ifp/ontop with a small server, next to an empty
   PostgreSQL) makes an EMPTY build schema named "__BUILD_SCHEMA__" from the builder's plan of
   the contract's projection (the n_ and e_ tables and build_identity, the column types of
   data-model.md 3.3), starts Ontop with `--dev` over the contract's generated mapping and
   ontology, and returns the text of /ontop/reformulate for every template.
3. That text is a CONSTRUCT over one NATIVE query. The stored SQL wraps the native query and
   computes each SPARQL variable from the native columns exactly as the CONSTRUCT does: an
   entity address is rebuilt in SQL (`'https://ifp.example/id/<class>/' || <the IRI-safe
   encoding Ontop applies>`), a number or date written as text. The schema name is removed (the
   reader's search_path picks the build), so the build-identity join of the native query stays.
   Each marker, which must stand alone as an SQL literal, becomes a positional parameter $n in
   the order it appears; `parameters` names the slot of every $n (repeats allowed): the query API
   binds the platform values and the parameters (the bare id of an entity), never pastes them.

The read-back rule (a `build` or `check` without --translate, which has no Ontop): the member of
the committed template is kept when its basis is unchanged, else it is dropped and a note says
to run --translate. The basis is: the template's compiled `sparql`, the contract's generated
`ontop/<contract>/mapping.obda` and `ontology.ttl`, and the DDL of the empty schema made from
`builder/<projection>.plan.json` - each compared with the committed generated/ file.
"""

from __future__ import annotations

import json
import pathlib
import re

ID_BASE = "https://ifp.example/id/"
SCHEMA = "__BUILD_SCHEMA__"
SLOT = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")
MARKER = re.compile(r"ZZIFP[MP][0-9]+ZZ")
TRANSLATOR_URL = "http://translator:8000"
TRANSLATE_SECONDS = 900

# The characters Ontop 5.5.0 percent-encodes in an IRI template value, in its order (the REPLACE
# chain of its SQL), each with its code.
IRI_UNSAFE = ["%", " ", "!", '"', "#", "$", "&", "'", "(", ")", "*", "+", ",", "/", ":", ";", "<", "=", ">",
              "?", "@", "[", "\\", "]", "^", "`", "{", "|", "}"]

TAG_DDL = ("walls text[] NOT NULL, residency text NOT NULL, valid_from date NOT NULL, valid_to date, "
           "known_at timestamptz NOT NULL, source text NOT NULL")
SQL_TYPES = {"text": "text", "numeric": "numeric", "bigint": "bigint", "integer": "integer",
             "boolean": "boolean", "date": "date", "timestamptz": "timestamptz"}


class Untranslatable(Exception):
    """A template whose SQL cannot be stored. The text names the reason, never a value."""


# ------------------------------------------------------------------ step 1: markers


def marked_query(template: dict) -> tuple[str, dict]:
    """The compiled SPARQL with a marker in every slot. Returns (query, {marker: slot name})."""
    declared = {p["name"]: p for p in template.get("parameters", [])}
    markers: dict[str, str] = {}
    names: dict[str, str] = {}

    def replace(match: re.Match) -> str:
        name = match.group(1)
        if name not in names:
            kind = "P" if name.startswith("_") else "M"
            names[name] = f"ZZIFP{kind}{len(names)}ZZ"
            markers[names[name]] = name
        marker = names[name]
        if name.startswith("_"):
            return f'"{marker}"'
        parameter = declared.get(name)
        if parameter is None:
            raise Untranslatable(f"the slot {name} is not declared")
        encoder = parameter.get("encoder")
        if encoder == "entity":
            return f"<{ID_BASE}{parameter['class']}/{marker}>"
        if encoder in ("string", "enum"):
            return f'"{marker}"'
        raise Untranslatable(f"parameter {name}: the encoder {encoder} cannot carry a marker")

    return SLOT.sub(replace, template["sparql"]), markers


# ------------------------------------------------------------------ step 2: the empty schema


def schema_ddl(plan: dict) -> list[str]:
    """The statements that make the empty build schema "__BUILD_SCHEMA__" the mappings read: the
    node and edge tables of the plan and build_identity, with the column types the builder uses
    (data-model.md 3.3). Nothing else of a build is read by a mapping."""
    def columns(items: list) -> str:
        return "".join(f', "{c["name"]}" {SQL_TYPES[c["type"]]}' for c in items)

    s = f'"{SCHEMA}"'
    out = [f"DROP SCHEMA IF EXISTS {s} CASCADE", f"CREATE SCHEMA {s}"]
    for node in plan["nodes"]:
        out.append(f'CREATE TABLE {s}."{node["build_table"]}" (id text PRIMARY KEY{columns(node["columns"])}, '
                   f"{TAG_DDL})")
    for edge in plan["edges"]:
        out.append(f'CREATE TABLE {s}."{edge["build_table"]}" (src_id text NOT NULL, dst_id text NOT NULL'
                   f'{columns(edge.get("attributes", []))}, weight double precision NOT NULL DEFAULT 1, {TAG_DDL}, '
                   "PRIMARY KEY (src_id, dst_id))")
    out.append(f"CREATE TABLE {s}.build_identity (one_row boolean PRIMARY KEY DEFAULT true CHECK (one_row), "
               "build_id text NOT NULL, projection text NOT NULL, wall_scope text NOT NULL, region text NOT NULL, "
               "as_of date NOT NULL, known_at timestamptz NOT NULL, cutoff timestamptz NOT NULL, "
               "synthetic boolean NOT NULL, resident boolean NOT NULL, manifest_sha256 text NOT NULL)")
    return out


# ------------------------------------------------------------------ step 3: the stored SQL


def _split_top(text: str) -> list[str]:
    """Split at commas outside brackets, parentheses and double quotes."""
    parts, depth, quoted, current = [], 0, False, []
    for ch in text:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch in "([<":
            depth += 1
        elif not quoted and ch in ")]>":
            depth -= 1
        if ch == "," and depth == 0 and not quoted:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    if "".join(current).strip():
        parts.append("".join(current).strip())
    return parts


def parse(text: str) -> tuple[list[str], dict, list[str], str]:
    """Ontop's reformulated query: (answer variables, {variable: term}, native columns, native SQL).
    Only the shape `ans1 / CONSTRUCT / NATIVE <one SQL query>` is taken: anything Ontop could not
    push into one SQL query would need Java to finish, so it cannot be stored."""
    lines = text.replace("\r\n", "\n").split("\n")
    if len(lines) < 4:
        raise Untranslatable("the reformulated query is not ans1 / CONSTRUCT / NATIVE")
    head = re.fullmatch(r"ans1\((.*)\)", lines[0].strip())
    construct = re.fullmatch(r"CONSTRUCT \[(.*?)\] \[(.*)\]", lines[1].strip())
    native = re.fullmatch(r"NATIVE \[(.*)\]", lines[2].strip())
    if not (head and construct and native):
        raise Untranslatable("the reformulated query is not one CONSTRUCT over one NATIVE query")
    answer = [v.strip() for v in head.group(1).split(",") if v.strip()]
    substitution = {}
    for entry in _split_top(construct.group(2)):
        variable, _, term = entry.partition("/")
        substitution[variable.strip()] = term.strip()
    columns = [v.strip() for v in native.group(1).split(",") if v.strip()]
    sql = "\n".join(lines[3:]).strip()
    if not sql.upper().startswith(("SELECT", "WITH")):
        raise Untranslatable("the native query is not one SELECT")
    return answer, substitution, columns, sql


def _literal(text: str) -> str:
    """An SQL text literal; a marker inside it stands alone, so it can become a parameter."""
    pieces = [piece for piece in re.split(f"({MARKER.pattern})", text) if piece]
    if not pieces:
        return "''"
    quoted = ["'" + piece.replace("'", "''") + "'" for piece in pieces]
    return quoted[0] if len(quoted) == 1 else "(" + " || ".join(quoted) + ")"


def _encoded(expression: str) -> str:
    """The IRI-safe form Ontop gives a template value (its REPLACE chain)."""
    for ch in IRI_UNSAFE:
        code = "%" + format(ord(ch), "02X")
        expression = f"REPLACE({expression}, {_literal(ch)}, '{code}')"
    return expression


_CAST = {
    "NUMERIC": "CAST({} AS text)", "BIGINT": "CAST({} AS text)", "INTEGER": "CAST({} AS text)",
    "INT4": "CAST({} AS text)", "INT8": "CAST({} AS text)", "DECIMAL": "CAST({} AS text)",
    "DATE": "TO_CHAR({}, 'YYYY-MM-DD')",
    "BOOLEAN": "CASE WHEN {0} THEN 'true' WHEN NOT {0} THEN 'false' END",
}


def _argument(text: str, columns: set) -> str:
    text = text.strip()
    if text in columns:
        return f'q."{text}"'
    constant = re.fullmatch(r'"((?:[^"\\]|\\.)*)"(?:\^\^[A-Za-z0-9:_]+)?', text)
    if constant:
        return _literal(constant.group(1))
    raise Untranslatable("a term the stored SQL cannot compute: " + MARKER.sub("<marker>", text)[:120])


def _lexical(text: str, columns: set) -> str:
    text = text.strip()
    if text in columns:
        return f'q."{text}"'
    cast = re.fullmatch(r"([A-Z0-9]+)ToTEXT\(([^()]+)\)", text)
    if cast:
        if cast.group(1) not in _CAST:
            raise Untranslatable(f"a conversion the stored SQL does not know: {cast.group(1)}ToTEXT")
        return _CAST[cast.group(1)].format(_argument(cast.group(2), columns))
    template = re.fullmatch(r"([^()]*\{\}[^()]*)\((.*)\)", text)
    if template:
        pattern, arguments = template.group(1), _split_top(template.group(2))
        pieces = pattern.split("{}")
        if len(pieces) != len(arguments) + 1:
            raise Untranslatable("an address template with a wrong number of values")
        parts = []
        for index, piece in enumerate(pieces):
            if piece:
                parts.append(_literal(piece))
            if index < len(arguments):
                parts.append(_encoded(_argument(arguments[index], columns)))
        return "(" + " || ".join(parts) + ")"
    return _argument(text, columns)


def term_sql(term: str, columns: set) -> str:
    """The SQL of one CONSTRUCT term over the native columns (as q."<column>")."""
    term = term.strip()
    if term.startswith("<") and term.endswith(">"):
        return _literal(term[1:-1])
    if term.startswith('"'):
        return _argument(term, columns)
    match = re.fullmatch(r"RDF\((.*)\)", term)
    if not match:
        raise Untranslatable("a term the stored SQL cannot compute: " + MARKER.sub("<marker>", term)[:120])
    parts = _split_top(match.group(1))
    if len(parts) != 2:
        raise Untranslatable("an RDF term without a value and a type")
    # The second part is the type (xsd:..., IRI, or IF_ELSE_NULL(IS_NOT_NULL(x), type)): a null value
    # gives a null in SQL as well, so only the value is computed.
    return _lexical(parts[0], columns)


def stored_sql(template: dict, text: str, markers: dict, ontop_version: str) -> dict:
    """The member translated_sql of one template, from Ontop's reformulated text."""
    answer, substitution, columns, native = parse(text)
    names = set(columns)
    result = template.get("result") or {}
    needed = {column["var"] for column in result.get("columns", [])}
    if (result.get("subject") or {}).get("var"):
        needed.add(result["subject"]["var"])
    if not needed <= set(answer):
        raise Untranslatable("the answer variables are not the template's")
    if f'"{SCHEMA}".' not in native and SCHEMA in native:
        raise Untranslatable("the schema name stands where it cannot be removed")
    native = native.replace(f'"{SCHEMA}".', "")
    if SCHEMA in native:
        raise Untranslatable("the schema name stands where it cannot be removed")
    selects = []
    for variable in answer:
        expression = term_sql(substitution[variable], names) if variable in substitution else "NULL"
        selects.append(f'{expression} AS "{variable}"')
    sql = "SELECT " + ", ".join(selects) + "\nFROM (\n" + native + "\n) q"
    if re.search(r"\$[0-9]", sql):
        raise Untranslatable("the SQL holds a dollar sign followed by a digit, which the query API would bind")
    parameters: list[str] = []

    def place(match: re.Match) -> str:
        parameters.append(markers[match.group(1)])
        return f"${len(parameters)}"

    sql = re.sub(f"'({MARKER.pattern})'", place, sql)
    if MARKER.search(sql):
        raise Untranslatable("a slot value is part of a larger SQL text, so it cannot be bound")
    unknown = set(markers.values()) - set(parameters)
    if any(name == "_build_id" for name in unknown):
        raise Untranslatable("the SQL does not check the build id")
    return {"columns": answer, "ontop_version": ontop_version, "parameters": parameters, "sql": sql}


# ------------------------------------------------------------------ the run


def graph_templates(files: dict) -> dict:
    """{path: compiled template} of every graph template among the generated files."""
    out = {}
    for path, data in files.items():
        if path.startswith("templates/") and not path.startswith("templates/_platform/") and path.endswith(".json"):
            template = json.loads(data)
            if template.get("kind") == "graph" and template.get("sparql"):  # a Cypher-only template has none
                out[path] = template
    return out


def projection_of(files: dict, contract: str) -> str:
    return json.loads(files[f"contracts/{contract}.json"])["projection"]


def basis(files: dict, contract: str, template: dict) -> tuple | None:
    """What the stored SQL of a template depends on, from a set of generated files."""
    try:
        plan = json.loads(files[f"builder/{projection_of(files, contract)}.plan.json"])
        return (template.get("sparql"), files[f"ontop/{contract}/mapping.obda"],
                files[f"ontop/{contract}/ontology.ttl"], tuple(schema_ddl(plan)))
    except (KeyError, ValueError):
        return None


def read_back(files: dict, committed: dict) -> tuple[dict, list[str]]:
    """The members of the committed templates whose basis is unchanged: ({path: member}, notes)."""
    kept, notes = {}, []
    for path, template in sorted(graph_templates(files).items()):
        old_data = committed.get(path)
        if old_data is None:
            continue
        try:
            old = json.loads(old_data)
        except ValueError:
            continue
        member = old.get("translated_sql")
        if not isinstance(member, dict):
            continue
        contract = template["contract"]
        new_basis = basis(files, contract, template)
        if new_basis is not None and new_basis == basis(committed, contract, old):
            kept[path] = member
        else:
            notes.append(f"generated/{path}: translated_sql dropped, its template, mapping, ontology or build "
                         "tables changed; write it again with build --translate (compiler/README.md)")
    return kept, notes


def translate(files: dict, url: str = TRANSLATOR_URL, client=None) -> tuple[dict, list[str]]:
    """Ask the translator for every graph template: ({path: member}, problems)."""
    import httpx

    by_contract: dict[str, dict] = {}
    for path, template in sorted(graph_templates(files).items()):
        by_contract.setdefault(template["contract"], {})[path] = template
    members, problems = {}, []
    http = client or httpx.Client(timeout=TRANSLATE_SECONDS, trust_env=False)
    try:
        for contract, templates in sorted(by_contract.items()):
            queries, marks = {}, {}
            for path, template in templates.items():
                try:
                    queries[path], marks[path] = marked_query(template)
                except Untranslatable as reason:
                    problems.append(f"generated/{path}: {reason}")
            plan = json.loads(files[f"builder/{projection_of(files, contract)}.plan.json"])
            request = {"ddl": schema_ddl(plan), "mapping": files[f"ontop/{contract}/mapping.obda"].decode("utf-8"),
                       "ontology": files[f"ontop/{contract}/ontology.ttl"].decode("utf-8"), "queries": queries}
            try:
                response = http.post(url.rstrip("/") + "/v1/translate", json=request)
            except httpx.HTTPError as error:
                raise Untranslatable(f"the translator at {url} cannot be reached ({type(error).__name__}); start it "
                                     "as compiler/README.md says") from None
            if response.status_code != 200:
                raise Untranslatable(f"the translator refused contract {contract}: {response.text[:300]}")
            answer = response.json()
            for path, reason in sorted(answer.get("refused", {}).items()):
                problems.append(f"generated/{path}: Ontop refused the query: {reason}")
            for path, text in sorted(answer.get("reformulated", {}).items()):
                try:
                    members[path] = stored_sql(templates[path], text, marks[path], answer["ontop_version"])
                except Untranslatable as reason:
                    problems.append(f"generated/{path}: {reason}")
    finally:
        if client is None:
            http.close()
    return members, problems


def apply(files: dict, members: dict) -> None:
    """Write each member into its template (sorted keys, as every generated JSON file)."""
    from .common import dump_json

    for path, template in graph_templates(files).items():
        template.pop("translated_sql", None)
        if path in members:
            template["translated_sql"] = members[path]
        files[path] = dump_json(template)


def committed_folder(root: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(root) / "generated"
