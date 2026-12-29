import json
from pathlib import Path

from .chunker import make_chunk_id, split_text
from .embeddings import SentenceTransformerEmbeddings
from .qdrant_client import QdrantStore


def load_records(input_path: Path) -> list[dict]:
    records = []
    with input_path.open(encoding="utf-8") as input_file:
        for line_number, line in enumerate(input_file, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            text = record.get("text")
            if (record.get("knowledge_base_status") != "approved"
                    or record.get("ocr_required") is not False
                    or not isinstance(text, str) or not text.strip()):
                continue
            record["line_number"] = line_number
            records.append(record)
    if not records:
        raise ValueError(f"No approved, OCR-complete text records found in {input_path}")
    return records


def build_chunks(records: list[dict], max_chars: int = 1200, overlap_chars: int = 150) -> list[dict]:
    chunks = []
    for record in records:
        texts = split_text(record["text"], max_chars=max_chars, overlap_chars=overlap_chars)
        for chunk_index, chunk_text in enumerate(texts):
            chunks.append(
                {
                    "chunk_id": make_chunk_id(record, chunk_index, chunk_text),
                    "record_id": record.get("record_id"),
                    "text": chunk_text,
                    "source_id": record.get("source_id"),
                    "source_url": record.get("source_url") or record.get("source_uri"),
                    "source_title": record.get("title") or record.get("source_title"),
                    "retrieved_at": record.get("retrieved_at"),
                    "content_sha256": record.get("content_sha256"),
                    "knowledge_base_status": record.get("knowledge_base_status", "temporary"),
                    "chunk_index": chunk_index,
                }
            )
    return chunks


def write_chunks(chunks: list[dict], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as output_file:
        for chunk in chunks:
            output_file.write(json.dumps(chunk, ensure_ascii=False) + "\n")


def build_vector_collection(
    input_path: Path,
    sample_output_path: Path,
    qdrant_path: str,
    collection_name: str,
    embedding_model: str,
) -> list[dict]:
    records = load_records(input_path)
    chunks = build_chunks(records)
    write_chunks(chunks, sample_output_path)

    embedder = SentenceTransformerEmbeddings(embedding_model)
    vectors = embedder.encode([chunk["text"] for chunk in chunks])
    store = QdrantStore(qdrant_path)
    try:
        store.create_collection(collection_name, len(vectors[0]))
        store.upsert(collection_name, vectors, chunks)
    finally:
        store.close()
    return chunks
