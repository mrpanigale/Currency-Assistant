import csv
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from src.tools.rate_extractor import extract_dollar_rate, extract_estjt_rates, extract_rate


REPORT = PROJECT_ROOT / "reports/docs/phase-0-rate-extraction.csv"
RETRIEVED_AT = "2020-01-01T00:00:00+00:00"
TGJU_VALUE = '<span data-col="info.last_trade.PDrCotVal">{}</span>'
DOLLAR_PAGE = '<link rel="canonical" href="https://www.tgju.org/profile/price_dollar_rl"><h3 data-target="profile-tour-step-2">{}</h3><h3 data-target="profile-tour-step-3"><span class="value">ریال</span></h3>'
ESTJT_PAGE = '<main id="price-page"><table><thead><tr><th>نوع طلا</th><th>نرخ فعلی</th></tr></thead><tbody>{}</tbody></table></main>'


def main():
    gold_row = '<tr><td>طلای ۱۸ عیار</td><td>۱۲۳,۴۵۶</td></tr>'
    ounce_row = '<tr><td>انس طلا</td><td>$1234.56</td></tr>'
    valid_value = TGJU_VALUE.format("۱,۲۳۴.۵۶")
    ounce_value = '<h3 data-target="profile-tour-step-2">{}</h3>'.format(valid_value)
    cases = [
        ("tgju-ounce-valid", "ounce", ounce_value, {"value": "1234.56", "currency": "USD", "unit": "USD per troy ounce", "parse_status": "ok"}),
        ("tgju-ounce-missing", "ounce", "<html></html>", {"value": None, "parse_status": "missing"}),
        ("tgju-ounce-ambiguous", "ounce", ounce_value * 2, {"value": None, "parse_status": "ambiguous"}),
        ("tgju-ounce-invalid", "ounce", ounce_value.replace("۱,۲۳۴.۵۶", "12,34"), {"value": None, "parse_status": "invalid"}),
        ("tgju-ounce-other-displays", "ounce", valid_value + ounce_value + valid_value, {"value": "1234.56", "parse_status": "ok"}),
        ("tgju-dollar-valid", "dollar", DOLLAR_PAGE.format(TGJU_VALUE.format("۱,۲۳۴")), {"value": "1234", "currency": "IRR", "unit": "IRR per USD", "parse_status": "ok"}),
        ("tgju-dollar-source", "dollar", DOLLAR_PAGE.format(valid_value).replace("price_dollar_rl", "other"), {"value": None, "parse_status": "invalid_source"}),
        ("tgju-dollar-unit", "dollar", DOLLAR_PAGE.format(valid_value).replace("ریال", "تومان"), {"value": None, "parse_status": "ambiguous_unit"}),
        ("estjt-gold-valid", "gold", ESTJT_PAGE.format(gold_row + ounce_row), {"value": "123456", "currency": "IRT", "unit": "IRT", "parse_status": "ok"}),
        ("estjt-ounce-valid", "estjt-ounce", ESTJT_PAGE.format(gold_row + ounce_row), {"value": "1234.56", "currency": "USD", "unit": "USD per ounce", "parse_status": "ok"}),
        ("estjt-gold-missing", "gold", ESTJT_PAGE.format(ounce_row), {"value": None, "parse_status": "missing"}),
        ("estjt-gold-ambiguous", "gold", ESTJT_PAGE.format(gold_row * 2), {"value": None, "parse_status": "ambiguous"}),
        ("estjt-gold-invalid", "gold", ESTJT_PAGE.format(gold_row.replace("۱۲۳,۴۵۶", "12,34")), {"value": None, "parse_status": "invalid"}),
    ]
    rows = []
    for case_id, source, html, expected in cases:
        content = html.encode("utf-8")
        if source == "ounce":
            result = extract_rate(content, RETRIEVED_AT, 60)
        elif source == "dollar":
            result = extract_dollar_rate(content, RETRIEVED_AT, 60)
        else:
            result = extract_estjt_rates(content, RETRIEVED_AT, 60)["gold18" if source == "gold" else "ounce"]
        expected.update({"freshness": "stale", "retrieved_at": RETRIEVED_AT})
        actual = {key: result[key] for key in expected}
        passed = actual == expected and bool(result["source_url"]) and len(result["content_sha256"]) == 64
        rows.append({
            "case_id": case_id,
            "input_type": "synthetic_html",
            "source_url": result["source_url"],
            "retrieved_at": result["retrieved_at"],
            "content_sha256": result["content_sha256"],
            "expected": repr(expected),
            "actual": repr(actual),
            "result": "pass" if passed else "fail",
            "checked_at": datetime.now(timezone.utc).isoformat(),
        })
    with REPORT.open("w", encoding="utf-8", newline="") as report_file:
        writer = csv.DictWriter(report_file, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    failures = sum(row["result"] == "fail" for row in rows)
    print(f"{len(rows) - failures}/{len(rows)} checks passed; report: {REPORT}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
