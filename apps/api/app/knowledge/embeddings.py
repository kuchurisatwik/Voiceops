"""Embedding providers (ADR-0002) — mock-first, Sarvam seam.

An embedding turns text into a fixed-length vector so semantically similar texts
sit close together. Providers sit behind an abstraction so the vendor is a config
choice. The mock is deterministic and dependency-free (a hashed bag-of-words),
which is enough for tenant-scoped retrieval tests without any credentials.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

_EMBED_DIM = 96
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _stable_bucket(token: str, dim: int) -> int:
    # Stable across processes (Python's builtin hash() is salted per run, which
    # would make stored vectors incomparable between ingestion and retrieval).
    return int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim  # noqa: S324  # nosec B324


class EmbeddingProvider(Protocol):
    dim: int

    def embed(self, text: str) -> list[float]: ...


class MockEmbedding:
    """Deterministic hashed bag-of-words embedding (L2-normalized).

    Each token is hashed into one of ``dim`` buckets and counted; the vector is
    then normalized. Cosine similarity reflects word overlap — enough to retrieve
    the right chunk in tests without a real model.
    """

    def __init__(self, dim: int = _EMBED_DIM) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in _TOKEN_RE.findall(text.lower()):
            vec[_stable_bucket(token, self.dim)] += 1.0
        norm = math.sqrt(sum(v * v for v in vec))
        return vec if norm == 0.0 else [v / norm for v in vec]


class SarvamEmbedding:
    """Real Sarvam embeddings (seam). Wired when a live key + endpoint are set;
    implements the same interface so retrieval logic is unchanged."""

    def __init__(self, *, api_key: str | None, dim: int = _EMBED_DIM) -> None:
        self._api_key = api_key
        self.dim = dim

    def embed(self, text: str) -> list[float]:  # pragma: no cover - needs live key
        raise NotImplementedError(
            "Sarvam embeddings are wired when a live SARVAM_API_KEY and the "
            "embeddings endpoint are confirmed. Use MockEmbedding until then."
        )


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def default_embedding_provider() -> EmbeddingProvider:
    return MockEmbedding()
