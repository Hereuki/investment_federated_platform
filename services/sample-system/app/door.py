"""One round of the sample system through the systems door (api/sample-system.md, section 4).

Every call goes to DOOR_URL and nowhere else:

    1  POST /realms/ifp/protocol/openid-connect/token       client credentials (Basic), form body
                                                             grant_type=client_credentials&scope=openid
    2  POST /session/v1/system-sessions, body {}            assertion aud session-service,
                                                             pth /v1/system-sessions; the Keycloak token
    3  POST /v1/sys-sample-dashboard/funds_by_domicile      assertion aud systems-query, pth the path;
                                                             the session token
    4  POST /v1/sys-sample-dashboard/fund_regulation        as step 3
    5  each envelope verified with the key of GET /v1/keys/envelope (through the door, fetched once
       and kept), its build.wall_scope = <cell>-public

Each assertion is new for each call (60 seconds, one use). The session token is used for one
round and then left to expire. A failed step ends the round with StepFailed(step, code); the
code is the platform's error code when the answer carries one, never a value of the answer.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass, field

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from ifp_common.assertion import AssertionSigner
from ifp_common.envelope import canonical_json

CONTRACT = "sys-sample-dashboard"
TOKEN_PATH = "/realms/ifp/protocol/openid-connect/token"
SESSION_PATH_AT_DOOR = "/session/v1/system-sessions"
SESSION_PATH = "/v1/system-sessions"  # the path session-service sees (pth of the assertion)
KEY_PATH = "/v1/keys/envelope"
SIGNER = "systems-query"
TIMEOUT_SECONDS = 30.0

# The parameters of the test questions ops-q1 and ops-q2 (demo-world.md, section 8).
PARAMETERS = {
    "eu": (("funds_by_domicile", {"jurisdiction": "JUR-LU"}), ("fund_regulation", {"fund": "FND-EU-0001"})),
    "us": (("funds_by_domicile", {"jurisdiction": "JUR-US"}), ("fund_regulation", {"fund": "FND-US-0001"})),
}


class StepFailed(Exception):
    """A step of the round failed. `code` is a short snake_case code, never a value."""

    def __init__(self, step: int, code: str):
        super().__init__(f"step {step}: {code}")
        self.step = step
        self.code = code


@dataclass
class RoundResult:
    facts: int
    envelopes: list = field(default_factory=list)  # the verified envelope bodies (kept in memory only)
    session_id: str | None = None


def error_code(response: httpx.Response, fallback: str) -> str:
    """The code of the platform's error body, or of Keycloak's ({"error": "..."}); otherwise
    fallback_<status>. Only codes made of safe characters are taken."""
    try:
        body = response.json()
    except ValueError:
        body = None
    code = None
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            code = error.get("code")
        elif isinstance(error, str):
            code = "keycloak_" + error
    if isinstance(code, str) and 0 < len(code) <= 64 and all(ch.isalnum() or ch == "_" for ch in code):
        return code.lower()
    return f"{fallback}_{response.status_code}"


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Door:
    """The sample system's view of the platform: one door, its own key, its client credentials."""

    def __init__(self, *, door_url: str, cell: str, client_id: str, client_secret: str, signer: AssertionSigner,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.door_url = door_url.rstrip("/")
        self.cell = cell
        self.client_id = client_id
        self._client_secret = client_secret
        self.signer = signer
        self._transport = transport
        self._envelope_key: tuple[str, Ed25519PublicKey] | None = None  # fetched once and kept

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.door_url, timeout=TIMEOUT_SECONDS, follow_redirects=False,
                                 trust_env=False, transport=self._transport)

    async def _send(self, client: httpx.AsyncClient, step: int, method: str, path: str, **kw) -> httpx.Response:
        try:
            return await client.request(method, path, **kw)
        except httpx.HTTPError:
            raise StepFailed(step, "door_unreachable") from None

    def assertion(self, audience: str, method: str, path: str) -> dict:
        return {"X-IFP-Assertion": self.signer.make(audience, method, path)}

    # ---------------------------------------------------------------- the steps

    async def keycloak_token(self, client: httpx.AsyncClient) -> str:
        """Step 1: the client-credentials sign-in, through the door's token path."""
        basic = base64.b64encode(f"{self.client_id}:{self._client_secret}".encode()).decode("ascii")
        response = await self._send(client, 1, "POST", TOKEN_PATH,
                                    data={"grant_type": "client_credentials", "scope": "openid"},
                                    headers={"Authorization": f"Basic {basic}"})
        if response.status_code != 200:
            raise StepFailed(1, error_code(response, "token_refused"))
        token = response.json().get("access_token") if _is_json_object(response) else None
        if not isinstance(token, str) or not token:
            raise StepFailed(1, "token_missing")
        return token

    async def system_session(self, client: httpx.AsyncClient, keycloak_token: str) -> tuple[str, dict]:
        """Step 2: a system session; the scope must be the cell's "no wall" scope."""
        headers = self.assertion("session-service", "POST", SESSION_PATH)
        headers["Authorization"] = f"Bearer {keycloak_token}"
        response = await self._send(client, 2, "POST", SESSION_PATH_AT_DOOR, json={}, headers=headers)
        if response.status_code != 201:
            raise StepFailed(2, error_code(response, "session_refused"))
        body = response.json() if _is_json_object(response) else {}
        token, session = body.get("session_token"), body.get("session")
        if not isinstance(token, str) or not isinstance(session, dict):
            raise StepFailed(2, "session_missing")
        if session.get("wall_scope") != f"{self.cell}-public" or session.get("walls") != []:
            raise StepFailed(2, "session_not_public")
        return token, session

    async def envelope_key(self, client: httpx.AsyncClient, step: int) -> tuple[str, Ed25519PublicKey]:
        """The public envelope key of systems-query, fetched once through the door and kept."""
        if self._envelope_key is not None:
            return self._envelope_key
        response = await self._send(client, step, "GET", KEY_PATH, headers=self.assertion(SIGNER, "GET", KEY_PATH))
        if response.status_code != 200 or not _is_json_object(response):
            raise StepFailed(step, error_code(response, "envelope_key_refused"))
        document = response.json()
        try:
            key = serialization.load_pem_public_key(str(document["public_key_pem"]).encode("ascii"))
        except (KeyError, ValueError, TypeError):
            raise StepFailed(step, "envelope_key_unusable") from None
        if not isinstance(key, Ed25519PublicKey) or document.get("kid") != f"{self.cell}.{SIGNER}.envelope":
            raise StepFailed(step, "envelope_key_unusable")
        self._envelope_key = (document["kid"], key)
        return self._envelope_key

    async def operation(self, client: httpx.AsyncClient, step: int, session_token: str, name: str,
                        parameters: dict) -> dict:
        """Steps 3 and 4: one operation of the system's own contract; returns the envelope."""
        path = f"/v1/{CONTRACT}/{name}"
        headers = self.assertion(SIGNER, "POST", path)
        headers["Authorization"] = f"Bearer {session_token}"
        response = await self._send(client, step, "POST", path, json=parameters, headers=headers)
        if response.status_code != 200 or not _is_json_object(response):
            raise StepFailed(step, error_code(response, "operation_refused"))
        return response.json()

    def verify(self, envelope: dict, kid_and_key: tuple[str, Ed25519PublicKey], session_id: str) -> dict:
        """Step 5: the signature with the kept key, the signer, the cell, the session and the scope."""
        kid, key = kid_and_key
        try:
            body, sig = envelope["body"], envelope["sig"]
            if set(envelope) != {"body", "sig"} or sig.get("alg") != "EdDSA" or sig.get("kid") != kid:
                raise StepFailed(5, "envelope_invalid")
            key.verify(_b64decode(sig["value"]), canonical_json(body))
        except StepFailed:
            raise
        except (InvalidSignature, KeyError, TypeError, ValueError, AttributeError):
            raise StepFailed(5, "envelope_invalid") from None
        if body.get("signer") != SIGNER or body.get("cell") != self.cell or body.get("session_id") != session_id:
            raise StepFailed(5, "envelope_invalid")
        build = body.get("build")
        if not isinstance(build, dict) or build.get("wall_scope") != f"{self.cell}-public":
            raise StepFailed(5, "envelope_not_public")
        if body.get("operation", {}).get("contract") != CONTRACT or not isinstance(body.get("facts"), list):
            raise StepFailed(5, "envelope_invalid")
        return body

    async def round(self) -> RoundResult:
        """Steps 1 to 5. Raises StepFailed for the first step that fails."""
        async with self._client() as client:
            keycloak_token = await self.keycloak_token(client)
            session_token, session = await self.system_session(client, keycloak_token)
            result = RoundResult(facts=0, session_id=session.get("sid"))
            envelopes = []
            for step, (name, parameters) in enumerate(PARAMETERS[self.cell], start=3):
                envelopes.append(await self.operation(client, step, session_token, name, parameters))
            kid_and_key = await self.envelope_key(client, 5)
            for envelope in envelopes:
                body = self.verify(envelope, kid_and_key, session.get("sid"))
                result.envelopes.append(body)
                result.facts += len(body["facts"])
            return result


def _is_json_object(response: httpx.Response) -> bool:
    try:
        return isinstance(response.json(), dict)
    except (ValueError, json.JSONDecodeError):
        return False
