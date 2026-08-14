from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from jarvis.memory.memory import PersistentMemory

if TYPE_CHECKING:
    from jarvis.storage.sqlite import SQLiteStore


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """Compute cosine similarity between two float vectors. Return 0.0 on invalid or zero norm."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2, strict=True))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    val = dot / (norm1 * norm2)
    return max(-1.0, min(1.0, val))


class EmbeddingProvider(ABC):
    """Abstract base class for vector embedding generation."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        ...

    @property
    @abstractmethod
    def name(self) -> str:
        ...

    @abstractmethod
    def embed(self, text: str) -> list[float]:
        """Generate a float vector embedding for the given text."""
        ...


class LocalEmbeddingProvider(EmbeddingProvider):
    """Pure Python deterministic term-frequency & character n-gram hashing vectorizer.

    Operates completely offline with zero external dependencies.
    Produces unit-normalized float vectors suitable for cosine similarity.
    """

    def __init__(self, dim: int = 128) -> None:
        if dim < 8:
            raise ValueError("dim must be at least 8")
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    @property
    def name(self) -> str:
        return "local_hashing"

    def embed(self, text: str) -> list[float]:
        if not text or not text.strip():
            return [0.0] * self._dim

        import zlib

        vector = [0.0] * self._dim
        tokens = re.findall(r"\w+", text.lower())

        # Word-level deterministic feature hashing
        for token in tokens:
            idx = zlib.adler32(token.encode("utf-8")) % self._dim
            vector[idx] += 1.0

        # Character 3-gram feature hashing for subword fuzzy matching
        clean_text = text.lower().strip()
        if len(clean_text) >= 3:
            for i in range(len(clean_text) - 2):
                ngram = clean_text[i : i + 3]
                idx = zlib.adler32(ngram.encode("utf-8")) % self._dim
                vector[idx] += 0.5

        # Normalize to unit length
        norm = math.sqrt(sum(v * v for v in vector))
        if norm == 0.0:
            return [0.0] * self._dim
        return [v / norm for v in vector]


class OpenAIEmbeddingProvider(EmbeddingProvider):
    """Optional OpenAI-compatible remote embedding provider using httpx."""

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "https://api.openai.com/v1",
        model: str = "text-embedding-3-small",
        dimension: int = 1536,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model_name = model
        self._dimension = dimension
        self._fallback = LocalEmbeddingProvider(dim=128)

    @property
    def dimension(self) -> int:
        return self._dimension

    @property
    def name(self) -> str:
        return f"openai:{self.model_name}"

    def embed(self, text: str) -> list[float]:
        if not self.api_key:
            # Fallback cleanly to local embedding if no API key
            return self._fallback.embed(text)

        try:
            import httpx

            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            payload = {"input": text, "model": self.model_name}
            resp = httpx.post(
                f"{self.base_url}/embeddings",
                headers=headers,
                json=payload,
                timeout=10.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                vec = data["data"][0]["embedding"]
                if isinstance(vec, list) and len(vec) == self._dimension:
                    return [float(x) for x in vec]
        except Exception:
            pass

        # Clean fallback on failure
        return self._fallback.embed(text)


class VectorMemoryStore(PersistentMemory):
    """Vector-enhanced semantic persistent memory store."""

    def __init__(self, store: SQLiteStore, provider: EmbeddingProvider | None = None) -> None:
        self.store = store
        self.provider = provider or LocalEmbeddingProvider()

    def remember(self, key: str, value: str) -> None:
        """Store key/value pair in SQLite memory store and generate vector embedding."""
        self.store.remember(key, value)
        text_to_embed = f"{key} {value}"
        try:
            vec = self.provider.embed(text_to_embed)
            self.store.save_embedding(
                key=key,
                embedding=vec,
                provider=self.provider.name,
                model=getattr(self.provider, "model_name", "default"),
                dimension=len(vec),
            )
        except Exception:
            pass

    def recall(self, key: str) -> str | None:
        return self.store.recall(key)

    def forget(self, key: str) -> bool:
        self.store.delete_embedding(key)
        return self.store.forget(key)

    def search(self, query: str, limit: int = 10) -> list[tuple[str, str]]:
        sim_results = self.similarity_search(query, top_k=limit)
        if sim_results:
            return [(k, v) for k, v, _ in sim_results]
        return self.store.search(query, limit)

    def similarity_search(
        self, query: str, top_k: int = 5, min_score: float = 0.0
    ) -> list[tuple[str, str, float]]:
        """Perform semantic vector similarity search against stored memories.

        Returns list of (key, value, score) tuples ranked in descending similarity order.
        """
        if top_k <= 0 or not query or not query.strip():
            return []

        try:
            query_vector = self.provider.embed(query)
        except Exception:
            return []

        if not query_vector:
            return []

        all_embeddings = self.store.get_all_embeddings()
        if not all_embeddings:
            return []

        results: list[tuple[str, str, float]] = []
        for key, value, stored_vec, _provider_name in all_embeddings:
            if not stored_vec or len(stored_vec) != len(query_vector):
                continue
            score = cosine_similarity(query_vector, stored_vec)
            if score >= min_score:
                results.append((key, value, score))

        results.sort(key=lambda x: x[2], reverse=True)
        return results[:top_k]
