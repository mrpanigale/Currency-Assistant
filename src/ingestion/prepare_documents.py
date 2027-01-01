"""Prepare approved traceable records for document ingestion."""

import argparse
import csv
import hashlib
import json
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = PROJECT_ROOT / "data/processed/tracable/traceable-records.jsonl"
PHASE0_INPUT_PATH = PROJECT_ROOT / "data/processed/phase0-traceable-records.jsonl"
REGISTER_PATH = PROJECT_ROOT / "reports/docs/SOURCE_REGISTER.csv"
OUTPUT_PATH = PROJECT_ROOT / "data/processed/ingestion/documents.jsonl"
OCR_DIR = PROJECT_ROOT / "data/processed/ingestion/ocr"
TEXT_NAMESPACE = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def redact_personal_data(text):
    text = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", "[حذف اطلاعات شخصی]", text)
    text = re.sub(r"(?<![\d۰-۹٠-٩])(?:\+98|0098|0|۰|٠)[\s-]*[9۹٩][\d۰-۹٠-٩\s-]{9,13}(?![\d۰-۹٠-٩])", "[حذف اطلاعات شخصی]", text)
    text = re.sub(
        r"((?:نام\s*کاربری|\[ناخوانا\]\s*کاربری|کد\s*کاربری|کد\s*ملی|شماره\s*ملی|شماره\s*حساب|شماره\s*کارت|کد\s*پستی|نشانی|آدرس)\s*[:：][ \t]*)(.*?)(?=[ \t]*(?:نام\s*کاربری|کد\s*کاربری|کد\s*یکتا|شماره\s*بایگانی|شناسه\s*ملی|کد\s*پستی|تلفن|فکس)\s*[:：]|\n|$)",
        r"\1[حذف اطلاعات شخصی]", text,
    )
    text = re.sub(
        r"((?:تلفن|فکس|شماره\s*تماس|شماره\s*همراه|موبایل)[ \t]*[:：][ \t]*)([\d۰-۹٠-٩+().،,\- \t]+)",
        r"\1[حذف اطلاعات شخصی]", text,
    )
    return text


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


def attach_ocr(document, ocr_dir):
    blocks = document["blocks"]
    images = document["images"]
    remaining = False
    for index, image in enumerate(images, start=1):
        digest = image.get("sha256")
        if not isinstance(digest, str) or len(digest) != 64 or any(
            character not in "0123456789abcdef" for character in digest
        ):
            raise ValueError("Invalid image hash in prepared document.")
        result_path = ocr_dir / f"{digest}.json"
        if not result_path.is_file():
            remaining = True
            continue
        with result_path.open(encoding="utf-8") as result_file:
            result = json.load(result_file)
        if (result.get("source_id") != document["source_id"]
                or result.get("image_sha256") != digest):
            raise ValueError(f"OCR result does not match document image: {result_path}")
        image_path = (PROJECT_ROOT / image["path"]).resolve()
        if not image_path.is_relative_to((PROJECT_ROOT / "data/raw/images").resolve()):
            raise ValueError("Image must be inside data/raw/images.")
        if hashlib.sha256(image_path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Image hash does not match: {image['path']}")
        text = result.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"OCR result has no text: {result_path}")
        status = result.get("review_status")
        if status != "reviewed":
            remaining = True
        blocks.append({
            "kind": "ocr", "text": text, "page": None,
            "image_index": index, "image_path": image["path"],
            "image_sha256": digest, "ocr_method": result.get("ocr_method"),
            "model": result.get("model"), "extracted_at": result.get("extracted_at"),
            "review_status": status, "review_notes": result.get("review_notes"),
            "ocr_record_id": result.get("record_id"),
        })
    empty_page = any(block.get("kind") == "page" and not block.get("text") for block in blocks)
    document["ocr_required"] = remaining or empty_page or bool(document["ocr_required"] and not images)
    return document


def main():
    from src.ingestion import ocr_images

    parser = argparse.ArgumentParser(description=__doc__)
    default_input = INPUT_PATH if INPUT_PATH.exists() else PHASE0_INPUT_PATH
    parser.add_argument("--input", type=Path, default=default_input)
    parser.add_argument("--register", type=Path, default=REGISTER_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        raise ValueError("Input and output must be different files.")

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
            document = prepare_record(record, sources[source_id])
            for index, image in enumerate(document["images"], start=1):
                digest = image.get("sha256")
                if not isinstance(digest, str) or len(digest) != 64 or any(
                    character not in "0123456789abcdef" for character in digest
                ):
                    raise ValueError("Invalid image hash in prepared document.")
                if not (OCR_DIR / f"{digest}.json").is_file():
                    ocr_images.save_ocr(document, index, args.register)
            document = attach_ocr(document, OCR_DIR)
            for block in document["blocks"]:
                block["text"] = redact_personal_data(block["text"])
            records.append(document)

    if not records:
        raise ValueError("No approved records found in input.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent, delete=False) as output_file:
            temporary_path = Path(output_file.name)
            for record in records:
                output_file.write(json.dumps(record, ensure_ascii=False) + "\n")
        os.replace(temporary_path, args.output)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    print(f"Prepared {len(records)} documents: {args.output}")


if __name__ == "__main__":
    main()
