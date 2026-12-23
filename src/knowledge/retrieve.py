from .embeddings import SentenceTransformerEmbeddings
from .qdrant_client import QdrantStore


def retrieve(
    question: str,
    embedder: SentenceTransformerEmbeddings,
    store: QdrantStore,
    collection_name: str,
    limit: int = 5,
) -> list[dict]:
    """Retrieve source-traceable chunks for a Persian question."""
    vector = embedder.encode([question])[0]
    return store.search(collection_name, vector, limit=limit)
