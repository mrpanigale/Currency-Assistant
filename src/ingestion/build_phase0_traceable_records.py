"""Build traceable text records from phase 0 crawl outputs.

This step records provenance only. It does not approve content for the
knowledge base and it does not perform OCR.
"""

import hashlib
import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_DIR = PROJECT_ROOT / "data/raw/crawled"
OUTPUT_PATH = PROJECT_ROOT / "data/processed/phase0-traceable-records.jsonl"


def stable_record_id(record, line_number):
    identity = "|".join(
        [
            str(record.get("source_id", "")),
            str(record.get("canonical_url", "")),
            str(record.get("content_sha256", "")),
            str(line_number),
        ]
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return f"phase0-{digest}"


def normalize_record(record, line_number, input_name):
    text = record.get("text")
    has_text = isinstance(text, str) and bool(text.strip())
    images = []
    for image in record.get("images") or []:
        images.append(
            {
                "url": image.get("url"),
                "path": image.get("path"),
                "content_type": image.get("content_type"),
                "sha256": image.get("sha256"),
                "retrieved_at": image.get("retrieved_at"),
            }
        )

    traceable = {
        "record_id": stable_record_id(record, line_number),
        "source_id": record.get("source_id"),
        "source_uri": record.get("canonical_url") or record.get("source_url"),
        "source_url": record.get("source_url"),
        "source_title": record.get("title"),
        "publisher": record.get("publisher"),
        "content_type": record.get("content_type"),
        "retrieved_at": record.get("retrieved_at"),
        "content_sha256": record.get("content_sha256"),
        "content_hash_basis": record.get("content_hash_basis"),
        "images": images,
        "text": text.strip() if has_text else None,
        "text_status": "available" if has_text else "missing",
        "ocr_required": bool(record.get("ocr_required")) or not has_text,
        "knowledge_base_status": (
            "approved_source_pending_ocr"
            if record.get("source_id") in {"S002", "S007"}
            else "not_approved"
        ),
        "input_file": input_name,
        "input_line": line_number,
    }
    return traceable


def read_records():
    for input_path in sorted(INPUT_DIR.glob("*.jsonl")):
        with input_path.open(encoding="utf-8") as input_file:
            for line_number, line in enumerate(input_file, start=1):
                if not line.strip():
                    continue
                record = json.loads(line)
                yield normalize_record(record, line_number, input_path.name)


def main():
    records = list(read_records())
    if not records:
        raise ValueError("No crawl records found in data/raw/crawled.")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("w", encoding="utf-8") as output_file:
        for record in records:
            output_file.write(json.dumps(record, ensure_ascii=False) + "\n")

    available = sum(record["text_status"] == "available" for record in records)
    missing = len(records) - available
    print(
        f"Wrote {len(records)} traceable records "
        f"({available} with text, {missing} requiring OCR or extraction)."
    )
    print(OUTPUT_PATH.relative_to(PROJECT_ROOT))


if __name__ == "__main__":
    main()
