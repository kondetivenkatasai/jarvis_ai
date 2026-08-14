from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from jarvis.memory.vector_memory import (
    LocalEmbeddingProvider,
    OpenAIEmbeddingProvider,
    VectorMemoryStore,
    cosine_similarity,
)
from jarvis.storage.sqlite import SQLiteStore


def test_cosine_similarity() -> None:
    # Identical vectors -> 1.0
    v1 = [1.0, 0.0, 0.0]
    assert abs(cosine_similarity(v1, v1) - 1.0) < 1e-6

    # Orthogonal vectors -> 0.0
    v2 = [0.0, 1.0, 0.0]
    assert abs(cosine_similarity(v1, v2)) < 1e-6

    # Invalid / empty vectors -> 0.0
    assert cosine_similarity([], [1.0]) == 0.0
    assert cosine_similarity([1.0, 2.0], [1.0]) == 0.0
    assert cosine_similarity([0.0, 0.0], [0.0, 0.0]) == 0.0


def test_local_embedding_provider() -> None:
    provider = LocalEmbeddingProvider(dim=128)
    assert provider.dimension == 128
    assert provider.name == "local_hashing"

    vec = provider.embed("hello world")
    assert len(vec) == 128
    assert isinstance(vec[0], float)

    # Empty text returns zero vector
    empty_vec = provider.embed("")
    assert len(empty_vec) == 128
    assert all(v == 0.0 for v in empty_vec)

    # Invalid dimension raises ValueError
    with pytest.raises(ValueError):
        LocalEmbeddingProvider(dim=4)


def test_openai_embedding_provider_fallback() -> None:
    # Without API key, falls back to local provider cleanly
    provider = OpenAIEmbeddingProvider(api_key="")
    vec = provider.embed("test query")
    assert len(vec) == 128  # Fallback dimension


def test_vector_memory_store_persistence() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_memory.sqlite3"

        # Process 1: Remember memory
        store1 = SQLiteStore(db_path)
        try:
            vec_store1 = VectorMemoryStore(store1, LocalEmbeddingProvider(dim=128))
            vec_store1.remember("profile.preference", "prefers dark mode and concise summaries")
            vec_store1.remember("profile.name", "User Ada")
        finally:
            store1.close()

        # Process 2: Re-open DB and retrieve memory via similarity search
        store2 = SQLiteStore(db_path)
        try:
            vec_store2 = VectorMemoryStore(store2, LocalEmbeddingProvider(dim=128))

            # Semantic query
            results = vec_store2.similarity_search("How should you format responses for me?", top_k=5)
            assert len(results) >= 1
            top_key, top_val, score = results[0]
            assert top_key == "profile.preference"
            assert "concise summaries" in top_val
            assert score > 0.0
        finally:
            store2.close()


def test_vector_memory_search_edge_cases() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_edge.sqlite3"
        store = SQLiteStore(db_path)
        try:
            vec_store = VectorMemoryStore(store)

            # Empty database returns empty list
            assert vec_store.similarity_search("test query") == []

            # top_k <= 0 returns empty list
            vec_store.remember("k1", "v1")
            assert vec_store.similarity_search("v1", top_k=0) == []
            assert vec_store.similarity_search("v1", top_k=-1) == []

            # Empty or whitespace query returns empty list
            assert vec_store.similarity_search("") == []
            assert vec_store.similarity_search("   ") == []
        finally:
            store.close()


def test_vector_memory_forget() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_forget.sqlite3"
        store = SQLiteStore(db_path)
        try:
            vec_store = VectorMemoryStore(store)

            vec_store.remember("temp.key", "temporary memory value")
            assert vec_store.recall("temp.key") == "temporary memory value"
            assert len(vec_store.similarity_search("temporary")) == 1

            # Forget key
            assert vec_store.forget("temp.key") is True
            assert vec_store.recall("temp.key") is None
            assert vec_store.similarity_search("temporary") == []
        finally:
            store.close()


def test_semantic_ranking() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_ranking.sqlite3"
        store = SQLiteStore(db_path)
        try:
            vec_store = VectorMemoryStore(store)

            vec_store.remember("pref.summary", "I prefer concise summaries.")
            vec_store.remember("fav.food", "I love authentic Italian pizza.")
            vec_store.remember("fav.color", "My favorite color is deep blue.")

            # Query about response style
            results = vec_store.similarity_search("What response style do I prefer?", top_k=3)
            assert len(results) > 0
            assert results[0][0] == "pref.summary"
        finally:
            store.close()
