from typing import Any


class SentenceTransformerEmbeddings:
    """Small adapter around sentence-transformers."""

    def __init__(self, model_name: str):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise RuntimeError(
                "sentence-transformers is required for embedding generation."
            ) from error
        self.model_name = model_name
        self.model = SentenceTransformer(model_name)

    def encode(self, texts: list[str]) -> list[list[float]]:
        vectors: Any = self.model.encode(texts, normalize_embeddings=True)
        return vectors.tolist()
