import hashlib
import re


def split_text(text: str, max_chars: int = 1200, overlap_chars: int = 150) -> list[str]:
    """Split Persian text into readable, overlapping character-based chunks."""
    if max_chars <= 0 or overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("max_chars must be positive and overlap_chars must be smaller than max_chars")

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if len(current) + len(paragraph) + 2 <= max_chars:
            current = f"{current}\n\n{paragraph}".strip()
            continue

        if current:
            chunks.append(current)
        if len(paragraph) <= max_chars:
            current = paragraph
            continue

        start = 0
        while start < len(paragraph):
            end = min(start + max_chars, len(paragraph))
            chunks.append(paragraph[start:end])
            if end == len(paragraph):
                current = ""
                break
            start = end - overlap_chars

    if current:
        chunks.append(current)
    return chunks


def make_chunk_id(record: dict, chunk_index: int, chunk_text: str) -> str:
    """Create a stable ID for a chunk of a specific source record."""
    source_key = record.get("content_sha256") or record.get("record_id") or record.get("source_url")
    value = f"{source_key}:{chunk_index}:{chunk_text}".encode("utf-8")
    return f"chunk-{hashlib.sha256(value).hexdigest()[:20]}"
