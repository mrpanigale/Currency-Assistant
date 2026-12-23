import os
import sys
import csv
from datetime import datetime, timezone
from pathlib import Path

from src.knowledge.embeddings import SentenceTransformerEmbeddings
from src.knowledge.qdrant_client import QdrantStore
from src.knowledge.retrieve import retrieve


def main() -> None:
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        raise SystemExit("Pass a Persian question as the command argument.")
    model_name = os.environ.get(
        "EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    )
    embedder = SentenceTransformerEmbeddings(model_name)
    project_root = Path(__file__).resolve().parents[1]
    store = QdrantStore(os.environ.get("QDRANT_PATH", str(project_root / "data/qdrant")))
    try:
        results = retrieve(question, embedder, store, os.environ.get("QDRANT_COLLECTION", "phase0_vector_kb"))
    finally:
        store.close()
    report_path = Path(__file__).resolve().parents[1] / "reports/phase-0-vector-retrieval.csv"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("a", encoding="utf-8", newline="") as report_file:
        writer = csv.writer(report_file)
        for rank, result in enumerate(results, start=1):
            payload = result["payload"]
            writer.writerow(
                [
                    question,
                    rank,
                    result["score"],
                    payload.get("chunk_id"),
                    payload.get("source_id"),
                    payload.get("source_title"),
                    datetime.now(timezone.utc).isoformat(),
                    "phase0 retrieval test",
                ]
            )
    for rank, result in enumerate(results, start=1):
        payload = result["payload"]
        print(f"{rank}. score={result['score']:.4f} chunk={payload['chunk_id']}")
        print(f"   source={payload.get('source_id')} title={payload.get('source_title')}")
        print(f"   {payload['text'][:240]}\n")


if __name__ == "__main__":
    main()
