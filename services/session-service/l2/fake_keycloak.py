"""A stand-in for Keycloak, for the database tests of session-service only: a realm signing
key, its JWKS at Keycloak's address, and a test path that signs claims with it (the test
data of the test plan: "a test key pair acting as Keycloak"). The real realm is used by the
Keycloak image's own L2 run (deploy/images/keycloak/tests/l2.sh), which also asks the session
service.

    GET  /realms/ifp/protocol/openid-connect/certs    the JWKS (503 while "down")
    POST /_test/token    {"claims": {...}}  ->  {"token": "<RS256 JWT>"}
    POST /_test/mode     {"up": true | false}
"""

from __future__ import annotations

import json

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

KID = "l2-realm-key"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
up = {"value": True}
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/realms/ifp/protocol/openid-connect/certs")
async def certs() -> JSONResponse:
    if not up["value"]:
        return JSONResponse({"error": "down"}, status_code=503)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    public.update({"kid": KID, "use": "sig", "alg": "RS256"})
    return JSONResponse({"keys": [public]})


@app.post("/_test/token")
async def token(request: Request) -> dict:
    claims = (await request.json())["claims"]
    return {"token": jwt.encode(claims, KEY, algorithm="RS256", headers={"kid": KID})}


@app.post("/_test/mode")
async def mode(request: Request) -> dict:
    up["value"] = bool((await request.json())["up"])
    return {"up": up["value"]}


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}
