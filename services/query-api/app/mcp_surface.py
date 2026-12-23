"""The MCP surface of the agents instance (api/query-api.md 5.2): stateless Streamable HTTP,
MCP revision 2026-07-28, served by the official MCP Python SDK mounted in the same
application. There is no MCP session: every POST is one JSON-RPC request with the two platform
credentials, and goes through section 4 on its own.

What this module does and what app/api.py does:

    app/api.py      POST /mcp/<contract>: steps 1 to 4 (the assertion, the session token, its
                    kind, the session open) and the contract of the path, refused at the HTTP
                    level with the platform's error body, as on REST; the Mcp-Method header
                    against the body's method (HTTP 400 validation_failed); then `handle` here
    this module     the SDK's server: `server/discover`, `tools/list` (the generated tool list
                    of the contract, unchanged), `tools/call` (the same `perform` as REST, with
                    surface "mcp"); any other method is the SDK's JSON-RPC error -32601. A
                    refusal inside `tools/call` is a tool result with isError true and
                    structuredContent {"status": <the REST status>, "error": {...}}

The SDK answers in plain JSON (json_response), never a stream. The request's context (caller,
session, token, contract, the body parsed with decimals) travels in the ASGI scope, which the SDK
hands to the handlers as `ctx.request.scope`.
"""

from __future__ import annotations

import asyncio
import decimal
import json
from collections.abc import Awaitable, Callable

import mcp_types as types
from fastapi import Request
from fastapi.responses import Response
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings

from ifp_common.errors import IfpError
from ifp_common.logging import log_event

PROTOCOL = "2026-07-28"
SERVER_NAME = "ifp-query-api"
SCOPE_KEY = "ifp.mcp"
MAX_POST_BYTES = 1024 * 1024  # the SDK's own limit is 4 MiB; an operation's parameters are at most 16 KiB


def _no_constant(name: str):
    raise ValueError("NaN and Infinity are not JSON")


def parse_message(raw: bytes):
    """The JSON-RPC message with its numbers as decimals (no value passes through binary
    floating point, as on REST); None when it is not one JSON object."""
    try:
        message = json.loads(raw.decode("utf-8"), parse_float=decimal.Decimal, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return message if isinstance(message, dict) else None


def tool_result(*, envelope: dict | None = None, error: IfpError | None = None) -> types.CallToolResult:
    """An envelope, or a refusal after the credential checks (5.2, "How refusals appear")."""
    if error is None:
        return types.CallToolResult(content=[types.TextContent(text=json.dumps(envelope, separators=(",", ":")))],
                                    structured_content=envelope, is_error=False)
    refusal = {"status": error.status, "error": error.body()["error"]}
    return types.CallToolResult(content=[types.TextContent(text=json.dumps(refusal, separators=(",", ":")))],
                                structured_content=refusal, is_error=True)


class McpSurface:
    """The SDK's lowlevel server and its stateless session manager, one per application.

    `tools_of(contract)` gives the generated tool list of a contract; `call(context, name,
    arguments, raw)` runs one operation and returns its envelope or raises IfpError."""

    def __init__(self, *, version: str, tools_of: Callable[[str], list[dict]],
                 call: Callable[[dict, str, object, bytes], Awaitable[dict]], allowed_hosts: str = "*"):
        self.tools_of = tools_of
        self.call = call
        self.server = Server(SERVER_NAME, version=version, on_list_tools=self._list_tools,
                             on_call_tool=self._call_tool)
        hosts = [host.strip() for host in allowed_hosts.split(",") if host.strip()]
        if not hosts or "*" in hosts:
            # No browser can reach the service (api/query-api.md, "Choices made here").
            security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
        else:
            security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                                 validate_origin=False)
        self.manager = StreamableHTTPSessionManager(self.server, json_response=True, stateless=True,
                                                    security_settings=security)

    def run(self):
        """The manager's lifetime; entered by the application's lifespan."""
        return self.manager.run()

    @staticmethod
    def _context(ctx) -> dict:
        request = getattr(ctx, "request", None)
        context = getattr(request, "scope", {}).get(SCOPE_KEY) if request is not None else None
        if not isinstance(context, dict):
            raise RuntimeError("an MCP request without its platform context")
        return context

    async def _list_tools(self, ctx, params) -> types.ListToolsResult:
        context = self._context(ctx)
        return types.ListToolsResult(tools=[types.Tool.model_validate(tool) for tool in self.tools_of(context["contract"])])

    async def _call_tool(self, ctx, params) -> types.CallToolResult:
        context = self._context(ctx)
        name = params.name
        # The arguments as the body holds them, parsed with decimals; the SDK's own parse has floats.
        sent = ((context.get("message") or {}).get("params") or {})
        if sent.get("name") == name and "arguments" in sent:
            arguments = sent["arguments"]
        else:
            arguments = params.arguments if params.arguments is not None else {}
        try:
            raw = json.dumps(arguments, default=str, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError):
            raw = b""
        try:
            envelope = await self.call(context, name, arguments, raw)
        except IfpError as error:
            return tool_result(error=error)
        except (asyncio.CancelledError, KeyboardInterrupt, SystemExit):
            raise
        except Exception as exc:  # noqa: BLE001 - a defect here; nothing of it is passed on
            log_event("internal_error", "error", exception=type(exc).__name__, surface="mcp")
            return tool_result(error=IfpError(500, "internal_error", "An internal error occurred."))
        return tool_result(envelope=envelope)

    async def handle(self, request: Request, raw: bytes, context: dict) -> Response:
        """Hand one POST to the SDK and return its answer (plain JSON)."""
        scope = dict(request.scope)
        scope[SCOPE_KEY] = context
        delivered = False

        async def receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": raw, "more_body": False}
            return await request.receive()

        answer = {"status": 500, "headers": [], "body": bytearray()}

        async def send(message):
            if message["type"] == "http.response.start":
                answer["status"] = message["status"]
                answer["headers"] = list(message.get("headers") or [])
            elif message["type"] == "http.response.body":
                answer["body"] += message.get("body", b"")

        await self.manager.handle_request(scope, receive, send)
        headers = {}
        for key, value in answer["headers"]:
            name = key.decode("latin-1")
            if name.lower() not in ("content-length", "transfer-encoding"):
                headers[name] = value.decode("latin-1")
        return Response(content=bytes(answer["body"]), status_code=answer["status"], headers=headers)
