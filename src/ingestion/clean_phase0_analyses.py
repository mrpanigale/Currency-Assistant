import json
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = PROJECT_ROOT / "data/processed/phase0-knowledge-texts.jsonl"
OUTPUT_PATH = PROJECT_ROOT / "data/processed/phase0-cleaned-analyses.jsonl"


def clean_text(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cleaned_lines = []
    for line in lines:
        cleaned_line = " ".join(line.split())
        if cleaned_line or (cleaned_lines and cleaned_lines[-1]):
            cleaned_lines.append(cleaned_line)
    return "\n".join(cleaned_lines).strip()


def main():
    records = []
    with INPUT_PATH.open(encoding="utf-8") as input_file:
        for line_number, line in enumerate(input_file, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            text = record.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"Missing text on line {line_number}.")
            record["text"] = clean_text(text)
            records.append(record)

    if not records:
        raise ValueError("The input file contains no records.")
    if OUTPUT_PATH.exists():
        raise FileExistsError(f"Output already exists: {OUTPUT_PATH}")

    with OUTPUT_PATH.open("x", encoding="utf-8") as output_file:
        for record in records:
            output_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Cleaned {len(records)} records: {OUTPUT_PATH}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print(f"Cleaning failed: {error}", file=sys.stderr)
        sys.exit(1)
