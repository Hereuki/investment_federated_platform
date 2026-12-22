"""A stand-in for the embedding server (api/embedding.md, 4), for the L2 project of the builder.

POST /embed answers one vector of 384 numbers per input text, made from the text (the same text
always gives the same vector), normalised. GET /health and GET /info as the real server.

It can be told to misbehave, through paths under /_test/ the real server does not have (no
credential: this container exists only inside the throw-away project):

    POST /_test/mode   {"mode": "ok" | "dimension" | "caller_error" | "down" | "slow"}
                       dimension: vectors of 383 numbers; caller_error: 422 (a caller error);
                       down: 503 (the model is not loaded); slow: 8 seconds per call
    GET  /_test/calls  how many /embed calls were answered, and their sizes
"""

from __future__ import annotations

import asyncio
import hashlib
import math

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from ifp_common.app import create_app
from ifp_common.settings import BaseSettings, load

DIMENSIONS = 384
state = {"mode": "ok", "calls": []}
app = create_app(load(BaseSettings))


def vector(text: str, dimensions: int) -> list[float]:
    numbers, counter = [], 0
    while len(numbers) < dimensions:
        digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
        numbers.extend((b - 127.5) / 127.5 for b in digest)
        counter += 1
    numbers = numbers[:dimensions]
    norm = math.sqrt(sum(n * n for n in numbers)) or 1.0
    return [round(n / norm, 6) for n in numbers]


@app.post("/embed")
async def embed(request: Request):
    try:
        body = await request.json()
        inputs = body["inputs"]
    except Exception:
        return Response("Failed to deserialize the JSON body", status_code=422)
    if isinstance(inputs, str):
        inputs = [inputs]
    if not inputs or any(not isinstance(t, str) or not t for t in inputs):
        return JSONResponse({"error": "inputs cannot be empty", "error_type": "Empty"}, status_code=400)
    if len(inputs) > 32:
        return JSONResponse({"error": "batch size too large", "error_type": "Validation"}, status_code=422)
    state["calls"].append(len(inputs))
    if state["mode"] == "caller_error":
        return JSONResponse({"error": "refused", "error_type": "Validation"}, status_code=422)
    if state["mode"] == "slow":
        await asyncio.sleep(8)
    if state["mode"] == "down":
        return JSONResponse({"error": "not loaded", "error_type": "Unhealthy"}, status_code=503)
    size = DIMENSIONS - 1 if state["mode"] == "dimension" else DIMENSIONS
    return [vector(t, size) for t in inputs]


@app.get("/health")
async def health():
    return Response(status_code=200)


@app.get("/info")
async def info():
    return {"model_id": "/models/embedding/bge-small-en-v1.5", "max_input_length": 512, "max_client_batch_size": 32}


@app.post("/_test/mode")
async def mode(request: Request):
    state["mode"] = (await request.json())["mode"]
    state["calls"].clear()
    return {"mode": state["mode"]}


@app.get("/_test/calls")
async def calls():
    return {"calls": list(state["calls"])}
