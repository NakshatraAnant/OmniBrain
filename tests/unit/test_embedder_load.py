"""The embedder is loaded once per process, even when the API's startup warm-up and a request ask for it at the same
time (regression: a lazy load inside a request stalled the API event loop for ~80 s after sign-in)."""

from __future__ import annotations

import asyncio
import threading
import time

from omnibrain.retrieval import embeddings


def test_concurrent_first_calls_build_one_instance(monkeypatch):
    builds: list[int] = []

    class Slow:
        name = "slow-test"

        def __init__(self) -> None:
            time.sleep(0.2)  # long enough for every thread to arrive while the first build is in progress
            builds.append(1)

        def embed(self, texts, *, query=False):  # noqa: ANN001, ANN201
            return [[0.0] * embeddings.DIM for _ in texts]

    embeddings._build_embedder.cache_clear()
    monkeypatch.setattr(embeddings, "FastEmbedEmbedder", lambda model: Slow())
    monkeypatch.setattr(embeddings, "HashEmbedder", Slow)
    try:
        got: list[object] = []
        threads = [threading.Thread(target=lambda: got.append(embeddings.get_embedder())) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert len(builds) == 1 and len({id(g) for g in got}) == 1
    finally:
        embeddings._build_embedder.cache_clear()


def test_loading_off_thread_keeps_event_loop_responsive(monkeypatch):
    class Slow:
        name = "slow-test"

        def __init__(self) -> None:
            time.sleep(0.5)

    embeddings._build_embedder.cache_clear()
    monkeypatch.setattr(embeddings, "FastEmbedEmbedder", lambda model: Slow())
    monkeypatch.setattr(embeddings, "HashEmbedder", Slow)

    async def main() -> float:
        load = asyncio.create_task(asyncio.to_thread(embeddings.get_embedder))
        t0 = time.monotonic()
        await asyncio.sleep(0.05)  # another "request" on the same loop
        lag = time.monotonic() - t0
        await load
        return lag

    try:
        assert asyncio.run(main()) < 0.3
    finally:
        embeddings._build_embedder.cache_clear()
