"""Embedding providers (ADR-0002) — mock-first, real providers behind config.

An embedding turns text into a fixed-length vector so semantically similar texts
sit close together. Three providers, selected by the ``VOICEOPS_EMBED_PROVIDER``
environment variable:

  mock (default)   — deterministic hashed bag-of-words; no dependencies; used
                     in tests and local dev without credentials.

  gemini (recommended) — Google Gemini ``text-embedding-004``. Free at 1M tokens/
                     day; supports Hindi, Telugu, Indian English, and 100+ other
                     languages out of the box. Best quality for VoiceOps. Requires
                     a ``GEMINI_API_KEY`` from https://ai.google.dev (free, no
                     card required). 768-dimension output.

  local            — ``paraphrase-multilingual-MiniLM-L12-v2`` via
                     sentence-transformers. Fully offline, no API key, ~400 MB
                     download on first use. Good Hindi/Telugu support. Requires
                     ``sentence-transformers`` to be installed.

Both real providers are loaded lazily so the package always imports (no hard
dependency on torch or httpx unless the provider is actually used).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import urllib.request
from typing import Protocol

_EMBED_DIM_MOCK = 96
_EMBED_DIM_GEMINI = 768
_EMBED_DIM_LOCAL = 384  # MiniLM-L12-v2 output dimension

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _stable_bucket(token: str, dim: int) -> int:
    """Stable hash bucket across processes (Python's hash() is salted per run)."""
    return int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim  # noqa: S324  # nosec B324


def _l2_normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    return vec if norm == 0.0 else [v / norm for v in vec]


class EmbeddingProvider(Protocol):
    name: str
    dim: int

    def embed(self, text: str) -> list[float]: ...


class EmbeddingDimensionMismatch(ValueError):
    """Raised when a stored chunk's vector length differs from the query vector length.

    Stored chunks and the query must be embedded by the same provider so their vectors
    share a dimension. When they don't (provider drift between ingest time and retrieval
    time), scoring is meaningless. Retrieval raises this instead of letting
    ``cosine_similarity`` silently return ``0.0`` — turning a silent misconfiguration into
    a clear, logged, diagnosable failure. See task 3.4 in the bugfix spec.
    """


# ---------------------------------------------------------------------------
# Mock (tests + local dev without credentials)
# ---------------------------------------------------------------------------

class MockEmbedding:
    """Deterministic hashed bag-of-words embedding (L2-normalised).

    Cosine similarity reflects word overlap — sufficient for tenant-scoped
    retrieval tests without any credentials or network access.
    """

    name = "mock"

    def __init__(self, dim: int = _EMBED_DIM_MOCK) -> None:
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for token in _TOKEN_RE.findall(text.lower()):
            vec[_stable_bucket(token, self.dim)] += 1.0
        return _l2_normalize(vec)


# ---------------------------------------------------------------------------
# Google Gemini embeddings (free tier, multilingual, recommended)
# ---------------------------------------------------------------------------

class GeminiEmbedding:
    """Google Gemini ``text-embedding-004`` — 768 dimensions, 100+ languages.

    Free tier: 1 M tokens / day (well above any clinic FAQ workload).
    Sign up for a free key at https://ai.google.dev — no credit card required.

    Set ``GEMINI_API_KEY=your_key`` in the API's ``.env`` file to activate.
    """

    name = "gemini"

    _BASE = "https://generativelanguage.googleapis.com/v1beta"
    _MODEL = "models/text-embedding-004"

    def __init__(self, *, api_key: str, task_type: str = "RETRIEVAL_DOCUMENT") -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not set. Get a free key at https://ai.google.dev")
        self._api_key = api_key
        self._task_type = task_type
        self.dim = _EMBED_DIM_GEMINI

    def embed(self, text: str, *, task_type: str | None = None) -> list[float]:
        """Return a 768-dim embedding for ``text``."""
        payload = json.dumps({
            "model": self._MODEL,
            "content": {"parts": [{"text": text}]},
            "taskType": task_type or self._task_type,
        }).encode()
        url = f"{self._BASE}/{self._MODEL}:embedContent?key={self._api_key}"
        req = urllib.request.Request(  # noqa: S310
            url, data=payload, method="POST",
            headers={"Content-Type": "application/json"},
        )
        # URL is hardcoded to Google's API; body is our own JSON (no user input in URL).
        with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
            body = json.loads(resp.read().decode())
        return body["embedding"]["values"]


def make_gemini_query_embedder(api_key: str) -> GeminiEmbedding:
    """Return a Gemini embedder tuned for query-side retrieval (RETRIEVAL_QUERY)."""
    return GeminiEmbedding(api_key=api_key, task_type="RETRIEVAL_QUERY")


# ---------------------------------------------------------------------------
# Local sentence-transformers (offline, no API key, good multilingual support)
# ---------------------------------------------------------------------------

class LocalEmbedding:
    """``paraphrase-multilingual-MiniLM-L12-v2`` via sentence-transformers.

    Fully offline — no API key, no network after first download. ~400 MB model
    download on first use. Supports Hindi, Telugu, Indian English, and 50+
    other languages.

    Install once: ``pip install sentence-transformers``
    """

    name = "local"

    _MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(self) -> None:
        self.dim = _EMBED_DIM_LOCAL
        self._model = None  # lazy-loaded, once per instance (instances are cached per process)
        self._load_lock = threading.Lock()

    def _get_model(self):
        if self._model is None:
            with self._load_lock:  # concurrent first calls must not load the model twice
                if self._model is None:
                    try:
                        from sentence_transformers import SentenceTransformer  # type: ignore
                    except ImportError as e:
                        raise ImportError(
                            "sentence-transformers is required for the local embedding provider. "
                            "Install it with: pip install sentence-transformers"
                        ) from e
                    self._model = SentenceTransformer(self._MODEL_NAME)
        return self._model

    def embed(self, text: str) -> list[float]:
        model = self._get_model()
        vec = model.encode(text, normalize_embeddings=True).tolist()
        return vec


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two equal-length L2-normalised vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


# Providers are built once per process and reused: the local SentenceTransformer is a
# ~400 MB model and the Gemini client should not be re-created per query. Keyed by
# (provider, credential) so a changed GEMINI_API_KEY yields a fresh client and a
# missing key still fails loudly (a failed construction is never cached).
_PROVIDER_CACHE: dict[tuple[str, str], EmbeddingProvider] = {}
_PROVIDER_LOCK = threading.Lock()


def _build_provider(provider: str, credential: str) -> EmbeddingProvider:
    if provider == "gemini":
        return GeminiEmbedding(api_key=credential)
    if provider == "local":
        return LocalEmbedding()
    return MockEmbedding()


def provider_from_name(name: str) -> EmbeddingProvider:
    """Reconstruct the embedding provider recorded under ``name`` (cached per process).

    Retrieval uses this to rebuild the *exact* provider that embedded a knowledge
    base's stored chunks (the name is persisted on the KB at ingest time), so the
    query vector always matches the stored vectors regardless of the ambient
    ``VOICEOPS_EMBED_PROVIDER``.

    Mirrors :func:`default_embedding_provider`'s construction, including the Gemini
    API-key requirement: requesting ``"gemini"`` without ``GEMINI_API_KEY`` raises the
    same clear ``ValueError``. Unknown / empty names fall back to the mock provider.
    Repeated calls return the same instance, so heavy models load only once.
    """
    provider = (name or "mock").lower()
    if provider not in ("gemini", "local"):
        provider = "mock"
    credential = os.environ.get("GEMINI_API_KEY", "") if provider == "gemini" else ""
    cache_key = (provider, credential)
    with _PROVIDER_LOCK:
        instance = _PROVIDER_CACHE.get(cache_key)
        if instance is None:
            instance = _build_provider(provider, credential)  # raises for gemini without a key
            _PROVIDER_CACHE[cache_key] = instance
        return instance


def clear_provider_cache() -> None:
    """Forget cached provider instances (tests, or after credentials rotate)."""
    with _PROVIDER_LOCK:
        _PROVIDER_CACHE.clear()


def default_embedding_provider() -> EmbeddingProvider:
    """Return the configured embedding provider.

    Priority (first match wins):
      1. VOICEOPS_EMBED_PROVIDER=gemini  → GeminiEmbedding (needs GEMINI_API_KEY)
      2. VOICEOPS_EMBED_PROVIDER=local   → LocalEmbedding (needs sentence-transformers)
      3. Anything else / unset           → MockEmbedding (tests + no-credential dev)
    """
    provider = os.environ.get("VOICEOPS_EMBED_PROVIDER", "mock").lower()
    return provider_from_name(provider)
