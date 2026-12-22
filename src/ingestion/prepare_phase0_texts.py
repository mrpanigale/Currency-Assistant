import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = PROJECT_ROOT / "data/raw/crawled/S001.jsonl"
OUTPUT_PATH = PROJECT_ROOT / "data/processed/phase0-knowledge-texts.jsonl"


def main():
    records = []
    with INPUT_PATH.open(encoding="utf-8") as input_file:
        for line_number, line in enumerate(input_file, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("source_id") != "S001":
                raise ValueError(f"Unexpected source on line {line_number}.")
            text = record.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"Missing text on line {line_number}.")
            record["text"] = text.replace("\r\n", "\n").replace("\r", "\n").strip()
            records.append(record)

    if not records:
        raise ValueError("No knowledge texts found.")

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("w", encoding="utf-8") as output_file:
        for record in records:
            output_file.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"Prepared {len(records)} texts in {OUTPUT_PATH.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
