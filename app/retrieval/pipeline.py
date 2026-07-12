import logging
import socket
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.errors import AppError
from app.services.cache import cache_service

logger = logging.getLogger(__name__)


@dataclass
class KnowledgeResult:
    data: dict
    cached: bool = False


class KnowledgeRetrievalPipeline:
    """Consumer-only wrapper around ChromaDB for HobbyFi documentation search."""

    async def search(self, query: str, vendor_id: str, limit: int = 5) -> KnowledgeResult:
        normalized = " ".join(query.strip().split())
        if not normalized:
            raise AppError(400, "invalid_input", "Knowledge base query cannot be empty.", "Ask a documentation or FAQ question.")
        cache_key = f"knowledge:{vendor_id}:{normalized.lower()}"
        cached = await cache_service.get_json(cache_key)
        if cached:
            return KnowledgeResult(cached, cached=True)
        try:
            import chromadb

            settings = get_settings()
            with socket.create_connection((settings.chroma_host, settings.chroma_port), timeout=0.2):
                pass
            client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
            collection = client.get_collection(settings.chroma_collection)
            raw = collection.query(query_texts=[normalized], n_results=limit)
            documents = raw.get("documents", [[]])[0]
            metadatas = raw.get("metadatas", [[]])[0]
            distances = raw.get("distances", [[]])[0]
            chunks = [
                {
                    "content": documents[index],
                    "metadata": metadatas[index] if index < len(metadatas) else {},
                    "score": 1 - distances[index] if index < len(distances) else None,
                }
                for index in range(len(documents))
            ]
            ranked = sorted(chunks, key=lambda item: item["score"] or 0, reverse=True)
            context = "\n\n".join(item["content"] for item in ranked[:limit])
            data = {"query": normalized, "documents": ranked[:limit], "context": context}
            await cache_service.set_json(cache_key, data, ttl_seconds=7 * 24 * 60 * 60)
            return KnowledgeResult(data, cached=False)
        except Exception as exc:
            logger.info("Knowledge retrieval unavailable: %s", exc)
            data = {
                "query": normalized,
                "documents": [],
                "context": "",
                "message": "Knowledge base search is temporarily unavailable.",
            }
            return KnowledgeResult(data, cached=False)


knowledge_pipeline = KnowledgeRetrievalPipeline()
