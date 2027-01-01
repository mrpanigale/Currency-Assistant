"""Extract text from one prepared document image for visual review."""

import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import urllib.error
import urllib.request

from src.ingestion.prepare_documents import approved_sources


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = PROJECT_ROOT / "data/processed/ingestion/documents.jsonl"
REGISTER_PATH = PROJECT_ROOT / "reports/docs/SOURCE_REGISTER.csv"
OUTPUT_DIR = PROJECT_ROOT / "data/processed/ingestion/ocr"
API_KEY = "sk-H46F3xlX3pFoYlO8Uac6Bw4YGoQfexqSBOweOOxSWYfjg2QF"
API_URL = "https://api.gapgpt.ir/v1/chat/completions"
MODEL = "gemini-3.7-flash"
PROMPT = (
    "متن تصویر را دقیقاً رونویسی کن. متن را خلاصه یا تفسیر نکن و "
    "بخش ناخوانا را با [ناخوانا] مشخص کن. فقط متن استخراج‌شده را برگردان."
)


def load_document(record_id):
    with INPUT_PATH.open(encoding="utf-8") as input_file:
        for line in input_file:
            document = json.loads(line)
            if document.get("record_id") == record_id:
                return document
    raise ValueError(f"Document not found: {record_id}")


def read_image(document, image_index, register_path=REGISTER_PATH):
    if document.get("source_id") not in approved_sources(register_path):
        raise ValueError("Source is not currently approved for ingestion.")
    images = document.get("images") or []
    if image_index < 1 or image_index > len(images):
        raise ValueError(f"Image index must be between 1 and {len(images)}.")
    image = images[image_index - 1]
    image_path = (PROJECT_ROOT / image["path"]).resolve()
    if not image_path.is_relative_to((PROJECT_ROOT / "data/raw/images").resolve()):
        raise ValueError("Image must be inside data/raw/images.")
    image_bytes = image_path.read_bytes()
    if hashlib.sha256(image_bytes).hexdigest() != image.get("sha256"):
        raise ValueError("Image hash does not match the prepared record.")
    if image.get("content_type") not in {"image/jpeg", "image/png", "image/webp"}:
        raise ValueError("Unsupported image content type.")
    return image, image_bytes


def extract_text(image, image_bytes):
    if not API_KEY or API_KEY == "PUT_YOUR_API_KEY_HERE":
        raise ValueError("Set API_KEY in src/ingestion/ocr_images.py before running.")
    encoded = base64.b64encode(image_bytes).decode("ascii")
    image_url = f"data:{image['content_type']};base64,{encoded}"
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]}],
    }
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        raise ValueError(f"OCR provider returned HTTP {error.code}.") from error
    except urllib.error.URLError as error:
        raise ValueError(f"OCR provider connection failed: {error.reason}") from error
    try:
        text = result["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise ValueError("OCR provider returned an unexpected response.") from error
    if not isinstance(text, str) or not text.strip():
        raise ValueError("OCR provider returned empty text.")
    return text.strip()


def save_ocr(document, image_index, register_path=REGISTER_PATH):
    image, image_bytes = read_image(document, image_index, register_path)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"{image['sha256']}.json"
    if output_path.exists():
        raise FileExistsError(f"OCR output already exists: {output_path}")
    text = extract_text(image, image_bytes)
    result = {
        "record_id": document["record_id"],
        "source_id": document["source_id"],
        "source_uri": document.get("source_uri"),
        "source_title": document.get("source_title"),
        "image_index": image_index,
        "image_path": image["path"],
        "image_sha256": image["sha256"],
        "ocr_method": "vision_language_model",
        "model": MODEL,
        "provider": API_URL,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "text": text,
        "review_status": "pending_visual_review",
        "review_notes": None,
    }
    with output_path.open("x", encoding="utf-8") as output_file:
        json.dump(result, output_file, ensure_ascii=False, indent=2)
        output_file.write("\n")
    print(f"OCR saved for visual review: {output_path.relative_to(PROJECT_ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record_id", help="Record ID from the prepared documents")
    parser.add_argument("--image-index", type=int, default=1, help="Image position, starting at 1")
    args = parser.parse_args()
    document = load_document(args.record_id)
    save_ocr(document, args.image_index)


if __name__ == "__main__":
    main()
