import os
from pathlib import Path

from src.knowledge.vector_kb import build_vector_collection


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    chunks = build_vector_collection(
        input_path=PROJECT_ROOT / "data/processed/phase0-traceable-records.jsonl",
        sample_output_path=PROJECT_ROOT / "data/processed/phase0-vector-kb.sample.jsonl",
        qdrant_path=os.environ.get("QDRANT_PATH", str(PROJECT_ROOT / "data/qdrant")),
        collection_name=os.environ.get("QDRANT_COLLECTION", "phase0_vector_kb"),
        embedding_model=os.environ.get(
            "EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
        ),
    )
    print(f"Stored {len(chunks)} chunks in Qdrant.")


if __name__ == "__main__":
    main()
