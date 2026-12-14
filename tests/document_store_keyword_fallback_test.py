import asyncio
import json
from pathlib import Path
import sys
import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class EmbeddingServiceError(RuntimeError):
    pass


embedding_service = types.ModuleType("embedding_service")
embedding_service.EmbeddingServiceError = EmbeddingServiceError
embedding_service.EmbeddingService = object
sys.modules["embedding_service"] = embedding_service

prisma = types.ModuleType("prisma")
prisma.Prisma = object
sys.modules["prisma"] = prisma

config_service = types.ModuleType("config_service")
config_service.config_service = object()
sys.modules["config_service"] = config_service

config = types.ModuleType("config")
sys.modules["config"] = config

import document_store


class FakeEmbedding:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail

    def get_embedding(self, text):
        if self.should_fail:
            raise EmbeddingServiceError("embedding down")
        return [0.1, 0.2, 0.3]


class FakeDb:
    def __init__(self):
        self.calls = []

    async def query_raw(self, sql, *params):
        self.calls.append((sql, params))
        if "ILIKE" in sql and "COUNT" in sql:
            return [{"count": 1}]
        if "ILIKE" in sql:
            return [
                {
                    "id": 7,
                    "content": "Invoice 123 from uploaded file",
                    "metadata": json.dumps({"filename": "invoice-123.txt"}),
                    "distance": 0.0,
                }
            ]
        if "<=>" in sql and "COUNT" in sql:
            return [{"count": 0}]
        if "<=>" in sql:
            return []
        raise AssertionError(f"Unexpected SQL: {sql}")


def make_store(embedding):
    store = object.__new__(document_store.DocumentStore)
    store.db = FakeDb()
    store.embedding_service = embedding
    return store


async def test_keyword_fallback_when_vector_search_has_no_matches():
    store = make_store(FakeEmbedding())
    results, total = await store.search(
        user_id=42,
        query="invoice 123",
        threshold=0.2,
        limit=10,
        offset=0,
    )

    assert total == 1
    assert results[0]["id"] == 7
    assert results[0]["distance"] == 0.0
    assert any("ILIKE" in sql for sql, _ in store.db.calls)


async def test_keyword_fallback_when_embedding_provider_fails():
    store = make_store(FakeEmbedding(should_fail=True))
    results, total = await store.search(
        user_id=42,
        query="invoice 123",
        threshold=0.2,
        limit=10,
        offset=0,
    )

    assert total == 1
    assert results[0]["metadata"]["filename"] == "invoice-123.txt"
    assert any("ILIKE" in sql for sql, _ in store.db.calls)


async def main():
    await test_keyword_fallback_when_vector_search_has_no_matches()
    await test_keyword_fallback_when_embedding_provider_fails()
    print("document store keyword fallback tests passed")


if __name__ == "__main__":
    asyncio.run(main())
