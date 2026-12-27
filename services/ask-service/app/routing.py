"""Which agent answers (api/ask-service.md, 5.3, "Routing"). No language model is called.

    decision = await choose(release, cell, scope, question, candidates, embed, min_similarity)

`candidates` are the context's agents in the order session-service lists them (the order of
the person's roles): those with a live view, or all of them for a fixed time pair.

- no candidate: None (the caller refuses with 409 no_agent_for_context);
- one candidate: that one, reason `rule`;
- several: the question is embedded and compared with each candidate's test questions marked
  `routing` (only the entries of this scope and this cell); the best agent wins if its
  similarity is at least ROUTING_MIN_SIMILARITY (`similarity`); otherwise, or when the
  embedding server cannot be reached, the first candidate (`role_default`).

The example questions are embedded once and kept; the person's question is never kept.

Branch 56b (docs/contracts/query-plans.md; api/ask-service.md 5.6): `candidates(agent, scope,
question)` ranks the chosen agent's routing questions by the same similarity and gives the
operations of the three closest (distinct, never semantic_search or query_plan). The gateway
offers them to the model in the fallback of a guided run. Names only; [] when the embedding
server cannot be reached.
"""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.generated import Release

Embed = Callable[[list[str]], Awaitable[list[list[float]] | None]]
# The fallback offers these itself (api/llm-gateway.md 5.4): never a candidate.
EXCLUDED_CANDIDATES = frozenset({"semantic_search", "query_plan"})


@dataclass(frozen=True)
class Choice:
    agent: str
    reason_code: str  # rule, similarity, role_default


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class Router:
    def __init__(self, release: Release, cell: str, embed: Embed, min_similarity: float):
        self.release = release
        self.cell = cell
        self.embed = embed
        self.min_similarity = min_similarity
        self._examples: dict[tuple[str, str], list[list[float]]] = {}
        self._operations: dict[tuple[str, str], list[str]] = {}

    async def _example_vectors(self, agent: str, scope_slug: str) -> list[list[float]] | None:
        key = (agent, scope_slug)
        if key in self._examples:
            return self._examples[key]
        contract = self.release.agent(agent)
        entries = contract.entries("routing", self.cell, scope_slug) if contract else []
        entries = [entry for entry in entries
                   if isinstance(entry.get("question"), str) and entry["question"].strip()][:32]
        texts = [entry["question"] for entry in entries]
        if not texts:
            self._examples[key] = []
            self._operations[key] = []
            return []
        vectors = await self.embed(texts)
        if vectors is None:
            return None  # not kept: asked again next time
        self._examples[key] = vectors
        self._operations[key] = [str((entry.get("expect") or {}).get("operation") or "") for entry in entries]
        return vectors

    async def candidates(self, agent: str, scope_slug: str, question: str, k: int = 3) -> list[str]:
        """The operations of the k routing questions closest to the question (distinct)."""
        examples = await self._example_vectors(agent, scope_slug)
        if not examples:
            return []
        asked = await self.embed([question])
        if not asked:
            return []
        operations = self._operations.get((agent, scope_slug), [])
        ranked = sorted(range(len(examples)), key=lambda i: -cosine(asked[0], examples[i]))
        out: list[str] = []
        for index in ranked:
            name = operations[index] if index < len(operations) else ""
            if name and name not in out and name not in EXCLUDED_CANDIDATES:
                out.append(name)
            if len(out) == k:
                break
        return out

    async def choose(self, scope_slug: str, question: str, candidates: list[str]) -> Choice | None:
        if not candidates:
            return None
        if len(candidates) == 1:
            return Choice(candidates[0], "rule")
        asked = await self.embed([question])
        if not asked:
            return Choice(candidates[0], "role_default")
        best_agent, best = None, -1.0
        for agent in candidates:
            examples = await self._example_vectors(agent, scope_slug)
            if examples is None:
                return Choice(candidates[0], "role_default")
            for vector in examples:
                score = cosine(asked[0], vector)
                if score > best:
                    best_agent, best = agent, score
        if best_agent is not None and best >= self.min_similarity:
            return Choice(best_agent, "similarity")
        return Choice(candidates[0], "role_default")
