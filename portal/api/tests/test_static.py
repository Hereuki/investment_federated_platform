"""Static checks of the code and the committed OpenAPI document.

PRT-15 (B6): imports and outgoing addresses. No model client library; no database driver used
directly (Django's ORM on portal-db only); only platform_client imports an HTTP client library;
the only addresses called are ASK_URL and Keycloak's, from the settings.
PRT-18 (P11): the committed copy portal/api-contract/portal.openapi.json equals the document the
code generates.
"""

import ast
import json
import pathlib
import re

APP = pathlib.Path("/app")
PACKAGES = ["portal", "core", "platform_client", "accounts", "contexts", "ask", "conversations", "feedback",
            "library", "stewardship", "oversight"]
HTTP_CLIENTS = ("httpx", "requests", "urllib3", "aiohttp", "http.client", "urllib.request", "socket", "pycurl",
                "websockets", "authlib")
MODEL_LIBRARIES = {"openai", "anthropic", "llama_cpp", "transformers", "torch", "langchain", "langchain_core",
                   "litellm", "ollama", "google", "cohere", "mistralai", "sentence_transformers", "tiktoken"}
DB_DRIVERS = {"psycopg", "psycopg2", "asyncpg", "sqlite3", "pymysql", "sqlalchemy"}


def sources():
    for package in PACKAGES:
        for path in sorted((APP / package).rglob("*.py")):
            yield path


def imported_modules(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names |= {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def imported_roots(path: pathlib.Path) -> set[str]:
    return {name.split(".")[0] for name in imported_modules(path)}


def http_clients(path: pathlib.Path) -> set[str]:
    return {name for name in imported_modules(path) for client in HTTP_CLIENTS
            if name == client or name.startswith(client + ".")}


def test_prt15_only_platform_client_imports_an_http_client_library():
    offenders = {}
    for path in sources():
        package = path.relative_to(APP).parts[0]
        found = http_clients(path)
        if found and package != "platform_client":
            offenders[str(path)] = sorted(found)
    assert offenders == {}
    assert "httpx" in http_clients(APP / "platform_client" / "ask.py")
    assert {"httpx", "authlib.common.security"} <= http_clients(APP / "platform_client" / "keycloak.py")


def test_prt15_no_model_client_library_is_imported_or_installed():
    for path in sources():
        assert not imported_roots(path) & MODEL_LIBRARIES, path
    import importlib.util

    for name in MODEL_LIBRARIES - {"google"}:
        assert importlib.util.find_spec(name) is None, f"{name} is installed in the portal image"


def test_prt15_no_database_driver_is_used_directly():
    for path in sources():
        assert not imported_roots(path) & DB_DRIVERS, path


def test_prt15_the_only_addresses_are_from_the_settings():
    """No address is written in the code: the outgoing calls are built from ASK_URL and the two
    Keycloak settings. (Examples in comments and docstrings do not count.)"""
    address = re.compile(r"https?://")
    for path in sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {id(node.body[0].value) for node in ast.walk(tree)
                      if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and node.body and isinstance(node.body[0], ast.Expr)
                      and isinstance(node.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                if address.search(node.value):
                    # the settings module's built-in default of PORTAL_CELL_LINKS (links shown, never called)
                    # and the throw-away settings of the OpenAPI export
                    assert path.name in ("config.py", "export_document.py"), (path, node.value)


def test_prt15_the_portal_installs_no_django_auth_admin_or_sessions():
    from django.conf import settings

    for app in ("django.contrib.auth", "django.contrib.admin", "django.contrib.sessions", "django.contrib.messages"):
        assert app not in settings.INSTALLED_APPS


def test_prt18_the_committed_openapi_document_equals_the_code():
    from core.management.commands.export_openapi_schema import document_text

    committed = (APP / "api-contract" / "portal.openapi.json").read_text(encoding="utf-8")
    generated = document_text()
    assert committed == generated, (
        "portal/api-contract/portal.openapi.json is not current. Write it again with "
        "docker build -f portal/api/Dockerfile --target openapi -o portal/api-contract .")


def test_prt18_the_document_describes_the_api_of_the_contract():
    from core.management.commands.export_openapi_schema import document_text

    document = json.loads(document_text())
    assert document["openapi"].startswith("3.1")
    paths = document["paths"]
    for path, methods in {
        "/api/v1/auth/login": {"get"}, "/api/v1/auth/callback": {"get"}, "/api/v1/auth/logout": {"post"},
        "/api/v1/me": {"get"}, "/api/v1/contexts": {"get"}, "/api/v1/contexts/last": {"put"},
        "/api/v1/contexts/{context_id}/suggestions": {"get"}, "/api/v1/turns": {"post"},
        "/api/v1/turns/{turn_id}": {"get"}, "/api/v1/turns/{turn_id}/events": {"get"},
        "/api/v1/turns/{turn_id}/cancel": {"post"}, "/api/v1/turns/{turn_id}/feedback": {"put"},
        "/api/v1/conversations": {"get"}, "/api/v1/conversations/{conversation_id}": {"get", "patch"},
        "/api/v1/library/pins": {"get"}, "/api/v1/library/pins/{turn_id}": {"put", "delete"},
        "/api/v1/steward/{rest}": {"get", "post", "delete"}, "/api/v1/oversight/{rest}": {"get", "post", "delete"},
    }.items():
        assert path in paths, path
        assert methods <= set(paths[path]), (path, set(paths[path]))
    assert "text/event-stream" in json.dumps(paths["/api/v1/turns/{turn_id}/events"])
    body = document["components"]["schemas"]["TurnRequest"]
    assert body["additionalProperties"] is False
    assert set(body["required"]) == {"question", "context_id", "conversation_id", "agent", "time",
                                     "shown_model_routes", "build_if_missing", "cross_region"}
    assert "/api/healthz" not in paths and "/api/readyz" not in paths
