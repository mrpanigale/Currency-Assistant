"""Prepare approved traceable records for document ingestion."""

import argparse
import csv
import hashlib
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = PROJECT_ROOT / "data/processed/tracable/traceable-records.jsonl"
PHASE0_INPUT_PATH = PROJECT_ROOT / "data/processed/phase0-traceable-records.jsonl"
REGISTER_PATH = PROJECT_ROOT / "reports/docs/SOURCE_REGISTER.csv"
OUTPUT_PATH = PROJECT_ROOT / "data/processed/ingestion/documents.jsonl"
TEXT_NAMESPACE = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def approved_sources(register_path):
    with register_path.open(encoding="utf-8", newline="") as register_file:
        rows = csv.DictReader(register_file)
        return {
            row["source_id"]: row["permission_status"]
            for row in rows
            if row["include_in_rag"].lower() == "true"
            and row["permission_status"] == "مجاز طبق اعلام کاربر"
            and row["source_id"] not in {"S001", "S007"}
        }


def extract_local_file(path):
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return [{"kind": "text", "text": path.read_text(encoding="utf-8"), "page": None}]
    if suffix == ".odt":
        with ZipFile(path) as document:
            root = ET.fromstring(document.read("content.xml"))
        blocks = []
        for element in root.iter():
            if element.tag in {TEXT_NAMESPACE + "h", TEXT_NAMESPACE + "p"}:
                text = "".join(element.itertext()).strip()
                if text:
                    kind = "heading" if element.tag == TEXT_NAMESPACE + "h" else "paragraph"
                    blocks.append({"kind": kind, "text": text, "page": None})
        return blocks
    if suffix == ".pdf":
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        pages = result.stdout.split("\f")
        if pages and not pages[-1].strip():
            pages.pop()
        return [
            {"kind": "page", "text": text.strip(), "page": index}
            for index, text in enumerate(pages, start=1)
        ]
    raise ValueError(f"Unsupported local document format: {path}")


def prepare_record(record, permission_status):
    blocks = []
    input_file = record.get("input_file", "")
    if Path(input_file).suffix.lower() in {".txt", ".md", ".odt", ".pdf"}:
        path = (PROJECT_ROOT / input_file).resolve()
        if not path.is_relative_to(PROJECT_ROOT / "data/raw"):
            raise ValueError(f"Document is outside data/raw: {input_file}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if record.get("content_sha256") != digest:
            raise ValueError(f"Document hash does not match record: {input_file}")
        blocks = extract_local_file(path)
    elif record.get("text"):
        blocks = [{"kind": "text", "text": record["text"], "page": None}]

    images = record.get("images") or []
    return {
        "record_id": record["record_id"],
        "source_id": record["source_id"],
        "source_uri": record.get("source_uri"),
        "source_title": record.get("source_title"),
        "publisher": record.get("publisher"),
        "content_type": record.get("content_type"),
        "retrieved_at": record.get("retrieved_at"),
        "content_sha256": record.get("content_sha256"),
        "content_hash_basis": record.get("content_hash_basis"),
        "permission_status": permission_status,
        "input_file": input_file,
        "blocks": blocks,
        "images": images,
        "ocr_required": bool(record.get("ocr_required")) or not blocks or any(
            block["kind"] == "page" and not block["text"] for block in blocks
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    default_input = INPUT_PATH if INPUT_PATH.exists() else PHASE0_INPUT_PATH
    parser.add_argument("--input", type=Path, default=default_input)
    parser.add_argument("--register", type=Path, default=REGISTER_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()

    sources = approved_sources(args.register)
    records = []
    seen = set()
    with args.input.open(encoding="utf-8") as input_file:
        for line in input_file:
            if not line.strip():
                continue
            record = json.loads(line)
            source_id = record.get("source_id")
            if source_id not in sources:
                continue
            identity = (source_id, record.get("source_uri"), record.get("content_sha256"))
            if not identity[1] or not identity[2]:
                raise ValueError(f"Missing source URI or content hash for {source_id}")
            if identity in seen:
                continue
            seen.add(identity)
            records.append(prepare_record(record, sources[source_id]))

    if not records:
        raise ValueError("No approved records found in input.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output_file:
        for record in records:
            output_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Prepared {len(records)} documents: {args.output}")


if __name__ == "__main__":
    main()
