import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


SOURCE_URL = "https://www.tgju.org/profile/ons"
SELECTOR = 'h3[data-target="profile-tour-step-2"] span[data-col="info.last_trade.PDrCotVal"]'
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
ESTJT_URL = "https://www.estjt.ir/price/"
ESTJT_LABELS = {"gold18": "طلای ۱۸ عیار", "ounce": "انس طلا"}
DOLLAR_URL = "https://www.tgju.org/profile/price_dollar_rl"
DOLLAR_SELECTOR = 'h3[data-target="profile-tour-step-2"] span[data-col="info.last_trade.PDrCotVal"]'


def rate_freshness(retrieved_at, max_age_seconds):
    if not retrieved_at or max_age_seconds is None:
        return "unknown"
    try:
        retrieved_time = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
        if retrieved_time.utcoffset() is None:
            return "unknown"
        age = (datetime.now(timezone.utc) - retrieved_time).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return "unknown"
    if age > max_age_seconds:
        return "stale"
    return "unknown"


def parse_document(html_content):
    document = BeautifulSoup(html_content, "html.parser")
    source_lines = document.select(".source-container td.line-content")
    if source_lines:
        source_html = "\n".join(line.get_text() for line in source_lines)
        return BeautifulSoup(source_html, "html.parser")
    return document


def extract_estjt_rates(html_content, retrieved_at=None, max_age_seconds=None):
    """Extract current gold rates from Estjt HTML or a saved source view."""
    document = parse_document(html_content)

    results = {}
    for rate_name, label in ESTJT_LABELS.items():
        result = {
            "value": None,
            "currency": None,
            "unit": None,
            "market": label,
            "source_url": ESTJT_URL,
            "retrieved_at": retrieved_at,
            "parse_status": "missing",
            "freshness": rate_freshness(retrieved_at, max_age_seconds),
            "content_sha256": hashlib.sha256(html_content).hexdigest(),
            "raw_value": None,
            "source_label": label,
            "matched_values": [],
        }
        results[rate_name] = result
        rows = []
        for row in document.select("main#price-page table tbody tr"):
            cells = row.find_all("td", recursive=False)
            if cells and cells[0].get_text(" ", strip=True) == label:
                rows.append(cells)
        result["matched_values"] = [
            cells[1].get_text(" ", strip=True) if len(cells) > 1 else None
            for cells in rows
        ]
        if len(rows) > 1:
            result["parse_status"] = "ambiguous"
            continue
        if not rows:
            continue
        if len(rows[0]) < 2:
            result["parse_status"] = "invalid"
            continue
        table = rows[0][0].find_parent("table")
        headers = [header.get_text(" ", strip=True) for header in table.select("thead th")]
        if len(headers) < 2 or headers[:2] != ["نوع طلا", "نرخ فعلی"]:
            result["parse_status"] = "invalid"
            continue
        raw_value = rows[0][1].get_text(" ", strip=True)
        result["raw_value"] = raw_value
        normalized = raw_value.translate(DIGITS).strip()
        if rate_name == "ounce":
            if not normalized.startswith("$"):
                result["parse_status"] = "invalid"
                continue
            result["currency"] = "USD"
            result["unit"] = "USD per ounce"
            normalized = normalized[1:].strip().replace("٫", ".")
            pattern = r"[0-9]+(?:\.[0-9]+)?"
        else:
            result["currency"] = "IRT"
            result["unit"] = "IRT"
            normalized = normalized.replace("٫", ",")
            pattern = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)"
        if not re.fullmatch(pattern, normalized):
            result["parse_status"] = "invalid"
            continue
        result["value"] = normalized.replace(",", "")
        result["parse_status"] = "ok"
    return results


def get_estjt_rates(max_age_seconds=None):
    response = requests.get(ESTJT_URL, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected HTTP status: {response.status_code}")
    results = extract_estjt_rates(response.content, datetime.now(timezone.utc).isoformat(), max_age_seconds)
    for result in results.values():
        result["access_route"] = "live_html"
    return results


def extract_dollar_rate(html_content, retrieved_at=None, max_age_seconds=None):
    """Extract the current free-market dollar rate from the TGJU profile."""
    document = parse_document(html_content)
    result = {
        "value": None,
        "currency": None,
        "unit": None,
        "market": "free-market USD",
        "source_url": DOLLAR_URL,
        "retrieved_at": retrieved_at,
        "parse_status": "missing",
        "freshness": rate_freshness(retrieved_at, max_age_seconds),
        "content_sha256": hashlib.sha256(html_content).hexdigest(),
        "selector": DOLLAR_SELECTOR,
        "raw_value": None,
        "matched_values": [],
    }
    canonical = document.select('link[rel="canonical"]')
    if len(canonical) != 1 or canonical[0].get("href", "").rstrip("/") != DOLLAR_URL:
        result["parse_status"] = "invalid_source"
        return result
    matches = document.select(DOLLAR_SELECTOR)
    result["matched_values"] = [match.get_text(" ", strip=True) for match in matches]
    if len(matches) > 1:
        result["parse_status"] = "ambiguous"
        return result
    if not matches:
        return result
    unit_elements = document.select('h3[data-target="profile-tour-step-3"] span.value')
    if len(unit_elements) != 1 or unit_elements[0].get_text(" ", strip=True) != "ریال":
        result["parse_status"] = "ambiguous_unit"
        return result
    result["currency"] = "IRR"
    result["unit"] = "IRR per USD"
    raw_value = matches[0].get_text(" ", strip=True)
    result["raw_value"] = raw_value
    normalized = raw_value.translate(DIGITS).replace("٬", ",")
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", normalized):
        result["parse_status"] = "invalid"
        return result
    result["value"] = normalized.replace(",", "")
    result["parse_status"] = "ok"
    return result


def get_dollar_rate(max_age_seconds=None):
    response = requests.get(DOLLAR_URL, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected HTTP status: {response.status_code}")
    result = extract_dollar_rate(response.content, datetime.now(timezone.utc).isoformat(), max_age_seconds)
    result["access_route"] = "live_html"
    return result


def extract_rate(html_content, retrieved_at, max_age_seconds=None):
    """Extract the documented TGJU gold-ounce value from a retrieved page."""
    result = {
        "value": None,
        "currency": "USD",
        "unit": "USD per troy ounce",
        "market": "global gold ounce",
        "source_url": SOURCE_URL,
        "retrieved_at": retrieved_at,
        "parse_status": "missing",
        "freshness": rate_freshness(retrieved_at, max_age_seconds),
        "content_sha256": hashlib.sha256(html_content).hexdigest(),
        "selector": SELECTOR,
        "raw_value": None,
        "matched_values": [],
    }
    document = parse_document(html_content)
    matches = document.select(SELECTOR)
    result["matched_values"] = [match.get_text(" ", strip=True) for match in matches]
    if len(matches) > 1:
        result["parse_status"] = "ambiguous"
        return result
    if not matches:
        return result

    raw_value = matches[0].get_text(" ", strip=True)
    result["raw_value"] = raw_value
    normalized = raw_value.translate(DIGITS).replace("٬", ",").replace("٫", ".")
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", normalized):
        result["parse_status"] = "invalid"
        return result

    result["value"] = normalized.replace(",", "")
    result["parse_status"] = "ok"
    return result


def get_gold_ounce_rate(max_age_seconds=None):
    """Retrieve the registered page without following unapproved redirects."""
    response = requests.get(SOURCE_URL, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected HTTP status: {response.status_code}")
    retrieved_at = datetime.now(timezone.utc).isoformat()
    result = extract_rate(response.content, retrieved_at, max_age_seconds)
    result["access_route"] = "live_html"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=("tgju", "tgju-dollar", "estjt"), default="tgju")
    parser.add_argument("--html", type=Path, help="Inspect a saved source HTML file")
    parser.add_argument("--retrieved-at", help="Original retrieval time of saved HTML (ISO 8601 with timezone)")
    parser.add_argument("--max-age-seconds", type=float, help="Maximum age of the retrieved page in seconds")
    args = parser.parse_args()
    if args.max_age_seconds is not None and (not 0 < args.max_age_seconds < float("inf")):
        parser.error("--max-age-seconds must be a positive finite number")
    if args.retrieved_at:
        if not args.html:
            parser.error("--retrieved-at requires --html")
        try:
            parsed_time = datetime.fromisoformat(args.retrieved_at.replace("Z", "+00:00"))
            if parsed_time.utcoffset() is None:
                raise ValueError("timezone is required")
        except ValueError:
            parser.error("--retrieved-at must be ISO 8601 with a timezone")
    try:
        if args.html and args.source == "estjt":
            results = extract_estjt_rates(args.html.read_bytes(), args.retrieved_at, args.max_age_seconds)
            for result in results.values():
                result["access_route"] = "saved_html"
        elif args.html and args.source == "tgju-dollar":
            results = extract_dollar_rate(args.html.read_bytes(), args.retrieved_at, args.max_age_seconds)
            results["access_route"] = "saved_html"
        elif args.html:
            results = extract_rate(args.html.read_bytes(), args.retrieved_at, args.max_age_seconds)
            results["access_route"] = "saved_html"
        elif args.source == "estjt":
            results = get_estjt_rates(args.max_age_seconds)
        elif args.source == "tgju-dollar":
            results = get_dollar_rate(args.max_age_seconds)
        else:
            results = get_gold_ounce_rate(args.max_age_seconds)
        print(json.dumps(results, ensure_ascii=False))
    except (requests.RequestException, ValueError, OSError) as error:
        source_url = {"estjt": ESTJT_URL, "tgju-dollar": DOLLAR_URL, "tgju": SOURCE_URL}[args.source]
        print(json.dumps({"source_url": source_url, "parse_status": "fetch_error", "error": str(error)}, ensure_ascii=False))
        raise SystemExit(1)
