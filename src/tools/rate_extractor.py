import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup


SOURCE_URL = "https://www.tgju.org/profile/ons"
SELECTOR = 'span[data-col="info.last_trade.PDrCotVal"]'
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
ESTJT_URL = "https://www.estjt.ir/price/"
ESTJT_LABELS = {"gold18": "طلای ۱۸ عیار", "ounce": "انس طلا"}
DOLLAR_URL = "https://www.tgju.org/profile/price_dollar_rl"
DOLLAR_SELECTOR = 'h3[data-target="profile-tour-step-2"] span[data-col="info.last_trade.PDrCotVal"]'


def parse_document(html_content):
    document = BeautifulSoup(html_content, "html.parser")
    source_lines = document.select(".source-container td.line-content")
    if source_lines:
        source_html = "\n".join(line.get_text() for line in source_lines)
        return BeautifulSoup(source_html, "html.parser")
    return document


def extract_estjt_rates(html_content, retrieved_at=None):
    """Extract current gold rates from Estjt HTML or a saved source view."""
    document = parse_document(html_content)

    results = {}
    for rate_name, label in ESTJT_LABELS.items():
        result = {
            "value": None,
            "currency": None,
            "unit": None,
            "source_url": ESTJT_URL,
            "retrieved_at": retrieved_at,
            "parse_status": "missing",
            "freshness": "unknown",
            "content_sha256": hashlib.sha256(html_content).hexdigest(),
            "raw_value": None,
        }
        results[rate_name] = result
        rows = []
        for row in document.select("main#price-page table tbody tr"):
            cells = row.find_all("td", recursive=False)
            if cells and cells[0].get_text(" ", strip=True) == label:
                rows.append(cells)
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
            normalized = normalized[1:].strip().replace("٫", ".")
            pattern = r"[0-9]+(?:\.[0-9]+)?"
        else:
            result["currency"] = "IRT"
            normalized = normalized.replace("٫", ",")
            pattern = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)"
        if not re.fullmatch(pattern, normalized):
            result["parse_status"] = "invalid"
            continue
        result["value"] = normalized.replace(",", "")
        result["parse_status"] = "ok"
    return results


def get_estjt_rates():
    response = requests.get(ESTJT_URL, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected HTTP status: {response.status_code}")
    results = extract_estjt_rates(response.content, datetime.now(timezone.utc).isoformat())
    for result in results.values():
        result["access_route"] = "live_html"
    return results


def extract_dollar_rate(html_content, retrieved_at=None):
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
        "freshness": "unknown",
        "content_sha256": hashlib.sha256(html_content).hexdigest(),
        "selector": DOLLAR_SELECTOR,
        "raw_value": None,
    }
    canonical = document.select('link[rel="canonical"]')
    if len(canonical) != 1 or canonical[0].get("href", "").rstrip("/") != DOLLAR_URL:
        result["parse_status"] = "invalid_source"
        return result
    matches = document.select(DOLLAR_SELECTOR)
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


def get_dollar_rate():
    response = requests.get(DOLLAR_URL, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected HTTP status: {response.status_code}")
    result = extract_dollar_rate(response.content, datetime.now(timezone.utc).isoformat())
    result["access_route"] = "live_html"
    return result


def extract_rate(html_content, retrieved_at):
    """Extract the documented TGJU gold-ounce value from a retrieved page."""
    result = {
        "value": None,
        "currency": "USD",
        "unit": "USD per troy ounce",
        "market": "global gold ounce",
        "source_url": SOURCE_URL,
        "retrieved_at": retrieved_at,
        "parse_status": "missing",
        "freshness": "unknown",
        "content_sha256": hashlib.sha256(html_content).hexdigest(),
        "selector": SELECTOR,
        "raw_value": None,
    }
    document = BeautifulSoup(html_content, "html.parser")
    matches = document.select(SELECTOR)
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


def get_gold_ounce_rate():
    """Retrieve the registered page without following unapproved redirects."""
    response = requests.get(SOURCE_URL, timeout=15, allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected HTTP status: {response.status_code}")
    retrieved_at = datetime.now(timezone.utc).isoformat()
    result = extract_rate(response.content, retrieved_at)
    result["access_route"] = "live_html"
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=("tgju", "tgju-dollar", "estjt"), default="tgju")
    parser.add_argument("--html", type=Path, help="Inspect a saved source HTML file")
    args = parser.parse_args()
    if args.html and args.source == "tgju":
        parser.error("--html is supported with --source estjt or tgju-dollar")
    try:
        if args.html and args.source == "estjt":
            results = extract_estjt_rates(args.html.read_bytes())
            for result in results.values():
                result["access_route"] = "saved_html"
        elif args.html:
            results = extract_dollar_rate(args.html.read_bytes())
            results["access_route"] = "saved_html"
        elif args.source == "estjt":
            results = get_estjt_rates()
        elif args.source == "tgju-dollar":
            results = get_dollar_rate()
        else:
            results = get_gold_ounce_rate()
        print(json.dumps(results, ensure_ascii=False))
    except (requests.RequestException, ValueError, OSError) as error:
        source_url = {"estjt": ESTJT_URL, "tgju-dollar": DOLLAR_URL, "tgju": SOURCE_URL}[args.source]
        print(json.dumps({"source_url": source_url, "parse_status": "fetch_error", "error": str(error)}, ensure_ascii=False))
        raise SystemExit(1)
