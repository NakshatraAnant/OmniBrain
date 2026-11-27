"""Embedding providers. Dimension is fixed at 384 (schema vector(384)); ADR-013 records the choice.

- fastembed: local ONNX BAAI/bge-small-en-v1.5 (real semantic embeddings, no API key, CPU).
- hash: deterministic feature-hashing embedder (word uni/bi-grams + char trigrams) for tests / offline fallback.
  It is lexical, not semantic; the mode is recorded on every chunk (embedding_model column).
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from functools import lru_cache
from typing import Protocol

from omnibrain.core.config import get_settings

DIM = 384
_TOKEN = re.compile(r"[a-z0-9₹%]+(?:[.'][a-z0-9]+)*")


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]: ...


class HashEmbedder:
    name = "hash-384-v1"

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * DIM
        toks = _TOKEN.findall(text.lower())
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        for t in toks:
            p = f"#{t}#"
            feats += [p[i:i + 3] for i in range(len(p) - 2)]
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
            v[h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        return [self._vec(t) for t in texts]


class FastEmbedEmbedder:
    def __init__(self, model: str) -> None:
        from fastembed import TextEmbedding

        s = get_settings()
        s.fastembed_cache.mkdir(parents=True, exist_ok=True)
        self.name = f"fastembed:{model}"
        self._m = TextEmbedding(model_name=model, cache_dir=str(s.fastembed_cache))
        self._lock = threading.Lock()

    def embed(self, texts: list[str], *, query: bool = False) -> list[list[float]]:
        with self._lock:
            if query:
                vecs = list(self._m.query_embed(texts))
            else:
                vecs = list(self._m.embed(texts, batch_size=32))
        return [list(map(float, v)) for v in vecs]


_load_lock = threading.Lock()


def get_embedder() -> Embedder:
    """Process-wide embedder. Thread-safe: concurrent first calls (startup warm-up + a request) load the model once."""
    with _load_lock:
        return _build_embedder()


@lru_cache
def _build_embedder() -> Embedder:
    s = get_settings()
    if s.embedding_provider == "fastembed":
        try:
            return FastEmbedEmbedder(s.embedding_model)
        except Exception as e:  # noqa: BLE001 - fall back but make it visible
            import logging

            logging.getLogger("omnibrain.retrieval").error("fastembed unavailable (%s); using hash embedder", e)
            return HashEmbedder()
    return HashEmbedder()


def to_pgvector(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"
