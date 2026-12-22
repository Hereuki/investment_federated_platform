"""The outgoing HTTP client for calls between services (tokens.md, section 8.6).

    client = service_client("session-service", "http://session-service-eu:8000")
    response = await client.request("GET", "/v1/sessions/" + sid + "/state")

Every request carries a fresh service assertion (X-IFP-Assertion), the request id of the
request being handled (X-IFP-Request-Id), and, when given, the session or Keycloak token
(Authorization: Bearer) and an approval token (X-IFP-Approval).

A callee that cannot be reached, or does not answer in time, raises
IfpError(503, "<callee>_unavailable") (README.md, section 4.4). A callee that answers is
returned as it answered, whatever the status: the caller decides. pass_on() turns an error
answer into an IfpError with the same status and body, for the rule "a service passes on an
error from a service it called unchanged". A redirect is never followed, and pass_on()
counts it as "cannot be reached".

The cell of the called service is this service's own cell. The two exceptions name it
(api/xregion-broker.md, 5.1):

    service_client("xregion-broker", url, cell="global")      a cell service calls the broker
    service_client("session-service", url_us, cell="us")      the broker calls a cell

Not built yet: stream() for Server-Sent Events.
"""

from __future__ import annotations

import httpx

from ifp_common import request_id as request_id_module
from ifp_common.assertion import CLAIM_CELLS
from ifp_common.assertion import HEADER as ASSERTION_HEADER
from ifp_common.assertion import AssertionSigner
from ifp_common.keys import CELLS as KEY_CELLS
from ifp_common.errors import IfpError

APPROVAL_HEADER = "X-IFP-Approval"
DEFAULT_TIMEOUT_SECONDS = 10.0
UNAVAILABLE_MESSAGE = "A service this request needs cannot be reached."

# The fixed short names of README.md, section 4.4; every other callee uses its own name.
_SHORT_NAMES = {"opa": "policy", "audit-service": "audit"}


def unavailable_code(audience: str) -> str:
    """The error code for a callee that cannot be reached: "audit_unavailable",
    "policy_unavailable", otherwise "<name with underscores>_unavailable"."""
    return _SHORT_NAMES.get(audience, audience.replace("-", "_")) + "_unavailable"


class ServiceClient:
    """Calls one other service. Make it once (service_client) and keep it; close it with
    aclose() when the service stops."""

    def __init__(
        self,
        audience: str,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        cell: str | None = None,
        signer: AssertionSigner | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        if not isinstance(audience, str) or not audience:
            raise ValueError("the audience is the identity of the called service")
        if cell is not None and cell not in CLAIM_CELLS:
            raise ValueError("the cell of the called service is eu, us or global")
        self.audience = audience
        self.cell = cell
        self._signer = signer
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            timeout=httpx.Timeout(timeout),
            transport=transport,
            follow_redirects=False,
            trust_env=False,  # no proxy from the environment: calls stay on their own network
        )

    def unavailable(self) -> IfpError:
        """The error for "this callee cannot be reached": 503 <callee>_unavailable."""
        return IfpError(503, unavailable_code(self.audience), UNAVAILABLE_MESSAGE)

    def _assertion(self, method: str, path: str) -> str:
        if self._signer is None:
            # A cell service signs with its one key. The broker (IFP_CELL=global) signs with
            # the key of the cell it calls, so it must have named that cell.
            self._signer = AssertionSigner.from_env(cell=self.cell if self.cell in KEY_CELLS else None)
        return self._signer.make(self.audience, method, path, cell=self.cell)

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: dict | list | None = None,
        bearer: str | None = None,
        approval: str | None = None,
        params: dict | None = None,
    ) -> httpx.Response:
        """One request. `path` starts with "/" and has no query string; give that as `params`.

        Returns the answer whatever its status. Raises IfpError(503, "<callee>_unavailable")
        when the callee cannot be reached or does not answer in time.
        """
        if not isinstance(path, str) or not path.startswith("/") or "?" in path or "#" in path:
            raise ValueError('a path starts with "/" and has no query string; use params')
        request = self._client.build_request(method.upper(), path, json=json, params=params)
        # The assertion names the path exactly as it goes on the wire.
        wire_path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
        request.headers[ASSERTION_HEADER] = self._assertion(method, wire_path)
        request.headers[request_id_module.HEADER] = request_id_module.accept_or_new(
            request_id_module.current_request_id()
        )
        if bearer is not None:
            request.headers["Authorization"] = "Bearer " + bearer
        if approval is not None:
            request.headers[APPROVAL_HEADER] = approval
        try:
            return await self._client.send(request)
        except (httpx.TransportError, httpx.InvalidURL):
            raise self.unavailable() from None

    def pass_on(self, response: httpx.Response) -> httpx.Response:
        """Return a successful answer (2xx). Raise an error answer as IfpError with the same
        status, code, message and audit_ref (README.md, 4.4, rule 4). An error answer that
        does not have the standard body counts as "cannot be reached"; so does every other
        answer that is not a success (a redirect: no service of the platform sends one)."""
        if 200 <= response.status_code < 300:
            return response
        if response.status_code < 400:
            raise self.unavailable()
        try:
            error = response.json()["error"]
            code, message, audit_ref = error["code"], error["message"], error.get("audit_ref")
            if not isinstance(message, str) or not (audit_ref is None or isinstance(audit_ref, str)):
                raise ValueError("not the standard error body")
            passed_on = IfpError(response.status_code, code, message, audit_ref)
        except Exception:
            raise self.unavailable() from None
        raise passed_on

    async def aclose(self) -> None:
        await self._client.aclose()


def service_client(audience: str, base_url: str, *, timeout: float = DEFAULT_TIMEOUT_SECONDS,
                   cell: str | None = None) -> ServiceClient:
    """A client for one other service. `audience` is its identity without the cell suffix
    ("session-service"); `base_url` its address ("http://session-service-eu:8000").

    `cell` is the cell of the called service, when it is not this service's own:
    "global" for xregion-broker; "eu" or "us" when xregion-broker calls a cell."""
    return ServiceClient(audience, base_url, timeout=timeout, cell=cell)
