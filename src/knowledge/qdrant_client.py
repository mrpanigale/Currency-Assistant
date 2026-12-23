from typing import Any


class QdrantStore:
    """Minimal Qdrant collection and search operations."""

    def __init__(self, path: str):
        try:
            from qdrant_client import QdrantClient
        except ImportError as error:
            raise RuntimeError("qdrant-client is required for Qdrant access.") from error
        self.client = QdrantClient(path=path)

    def create_collection(self, collection_name: str, vector_size: int) -> None:
        from qdrant_client.models import Distance, VectorParams

        if self.client.collection_exists(collection_name):
            raise ValueError(f"Collection '{collection_name}' already exists; choose a different name.")
        self.client.create_collection(
            collection_name=collection_name,
            vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
        )

    def upsert(self, collection_name: str, vectors: list[list[float]], payloads: list[dict]) -> None:
        from qdrant_client.models import PointStruct

        points = []
        for index, (vector, payload) in enumerate(zip(vectors, payloads)):
            points.append(PointStruct(id=index, vector=vector, payload=payload))
        self.client.upsert(collection_name=collection_name, points=points)

    def search(self, collection_name: str, vector: list[float], limit: int = 5) -> list[dict[str, Any]]:
        results = self.client.query_points(collection_name=collection_name, query=vector, limit=limit, with_payload=True).points
        return [
            {"id": result.id, "score": result.score, "payload": result.payload}
            for result in results
        ]

    def close(self) -> None:
        self.client.close()
