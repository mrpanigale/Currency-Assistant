"""Build traceable text records from phase 0 crawl outputs.

This step records provenance only. It does not approve content for the
knowledge base and it does not perform OCR.
"""

import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from src.ingestion.clean_phase0_analyses import clean_text


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_DIR = PROJECT_ROOT / "data/raw/crawled"
COMBINED_OUTPUT_PATH = PROJECT_ROOT / "data/processed/phase0-traceable-records.jsonl"
LOCAL_SOURCES = (
    ("S008", "gold.odt", "https://salehimachines.com/fa/blog/6", "مقاله درباره طلا", "شرکت صالحی ماشین ایرانیان"),
    ("S009", "gold2.odt", "https://zeralton.com/is-it-worth-buying-second-hand-gold/", "خرید طلای دست دوم", "طلافروشی آنلاین طلای زرالتون"),
)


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


def read_local_documents():
    namespace = {"text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0"}
    for source_id, filename, source_url, title, publisher in LOCAL_SOURCES:
        path = PROJECT_ROOT / "data/raw/pdf" / filename
        if not path.is_file():
            raise FileNotFoundError(f"Local source missing: {path}")
        file_bytes = path.read_bytes()
        with ZipFile(path) as document:
            root = ET.fromstring(document.read("content.xml"))
        paragraphs = root.findall(".//text:p", namespace)
        headings = root.findall(".//text:h", namespace)
        text_elements = set(paragraphs + headings)
        text = clean_text("\n".join("".join(element.itertext()) for element in root.iter() if element in text_elements))
        if not text:
            raise ValueError(f"No text found in {path}")
        raw_record = {
            "source_id": source_id,
            "source_url": source_url,
            "canonical_url": source_url,
            "title": title,
            "publisher": publisher,
            "content_type": "application/vnd.oasis.opendocument.text",
            "retrieved_at": None,
            "content_sha256": hashlib.sha256(file_bytes).hexdigest(),
            "content_hash_basis": "local_odt_file_bytes",
            "text": text,
        }
        record = normalize_record(raw_record, 1, str(path.relative_to(PROJECT_ROOT)))
        record["permission_status"] = "unknown"
        record["knowledge_base_status"] = "pending_permission_review"
        yield record


def main():
    records = list(read_records())
    if not records:
        raise ValueError("No crawl records found in data/raw/crawled.")

    available = sum(record["text_status"] == "available" for record in records)
    missing = len(records) - available
    print(
        f"Wrote {len(records)} traceable records "
        f"({available} with text, {missing} requiring OCR or extraction)."
    )
    combined_records = records + list(read_local_documents())
    COMBINED_OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with COMBINED_OUTPUT_PATH.open("w", encoding="utf-8") as output_file:
        for record in combined_records:
            output_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Wrote {len(combined_records)} records: {COMBINED_OUTPUT_PATH.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
