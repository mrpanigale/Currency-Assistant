import csv
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


BENCHMARK_PATH = Path('data/benchmark/benchmark_v1.jsonl')
RESULTS_PATH = Path('reports/docs/phase-1-routes.csv')
METRICS_PATH = Path('reports/docs/phase-1-metrics.csv')
REPORT_PATH = Path('reports/docs/phase-1.md')
ROUTERS = ('jev', 'llm', 'rules')
ROUTES = ('rag', 'quote', 'calculate', 'divar_search', 'clarification',
          'out_of_scope_or_insufficient_evidence')
TOKEN_RATES = {'jev': (0.042, 0.0), 'llm': (0.15, 0.075)}


def load_results():
    benchmark_bytes = BENCHMARK_PATH.read_bytes()
    benchmark_hash = hashlib.sha256(benchmark_bytes).hexdigest()
    cases = {}
    for line in benchmark_bytes.decode('utf-8').splitlines():
        case = json.loads(line)
        if case.get('task') != 'route':
            continue
        if case['id'] in cases or case['expected_route'] not in ROUTES:
            raise ValueError('Invalid or duplicate benchmark case.')
        cases[case['id']] = case
    if not cases:
        raise ValueError('No route cases in the benchmark.')

    with RESULTS_PATH.open(encoding='utf-8', newline='') as result_file:
        rows = list(csv.DictReader(result_file))

    seen = set()
    for row in rows:
        key = (row['router'], row['case_id'])
        case = cases.get(row['case_id'])
        if (key in seen or row['router'] not in ROUTERS or case is None
                or row['benchmark_sha256'] != benchmark_hash
                or row['expected_route'] != case['expected_route']
                or row['query'] != case['query']
                or row['case_type'] != case.get('case_type', '')):
            raise ValueError(f'Inconsistent or duplicate result: {key}')
        if row['status'] != 'ok' or row['predicted_route'] not in ROUTES:
            raise ValueError(f'Failed or invalid result: {key}')
        latency = float(row['latency_ms'])
        if not math.isfinite(latency) or latency < 0:
            raise ValueError(f'Invalid latency: {key}')
        seen.add(key)
    if len(seen) != len(cases) * len(ROUTERS):
        raise ValueError('Results do not cover every case for every router.')
    return rows, benchmark_hash


def calculate_metrics(rows, router):
    selected = [row for row in rows if row['router'] == router]
    matrix = Counter((row['expected_route'], row['predicted_route']) for row in selected)
    correct = sum(matrix[(route, route)] for route in ROUTES)
    class_scores = []
    for route in ROUTES:
        true_positive = matrix[(route, route)]
        false_positive = sum(matrix[(other, route)] for other in ROUTES if other != route)
        false_negative = sum(matrix[(route, other)] for other in ROUTES if other != route)
        denominator = 2 * true_positive + false_positive + false_negative
        class_scores.append(2 * true_positive / denominator if denominator else 0.0)

    costs = []
    estimated_costs = []
    for row in selected:
        usage = json.loads(row['usage_json'] or 'null')
        if isinstance(usage, dict) and usage.get('cost') is not None:
            cost = float(usage['cost'])
            if not math.isfinite(cost) or cost < 0:
                raise ValueError(f'Invalid cost for {router}.')
            costs.append(cost)
        if router in TOKEN_RATES and isinstance(usage, dict):
            input_name = 'input_tokens' if router == 'jev' else 'prompt_tokens'
            output_name = 'output_tokens' if router == 'jev' else 'completion_tokens'
            input_tokens = usage.get(input_name)
            output_tokens = usage.get(output_name)
            if (isinstance(input_tokens, int) and not isinstance(input_tokens, bool)
                    and isinstance(output_tokens, int) and not isinstance(output_tokens, bool)
                    and input_tokens >= 0 and output_tokens >= 0):
                input_rate, output_rate = TOKEN_RATES[router]
                estimated_costs.append((input_tokens * input_rate + output_tokens * output_rate) / 1_000_000)
    models = sorted({row['model'] for row in selected})
    if '' in models:
        raise ValueError(f'Missing model for {router}.')
    return {
        'router': router,
        'model': ', '.join(models),
        'cases': len(selected),
        'correct': correct,
        'accuracy': correct / len(selected),
        'macro_f1': sum(class_scores) / len(ROUTES),
        'mean_latency_ms': sum(float(row['latency_ms']) for row in selected) / len(selected),
        'cost_records': len(costs),
        'total_reported_cost': sum(costs) if len(costs) == len(selected) else None,
        'estimated_cost_usd': sum(estimated_costs) if len(estimated_costs) == len(selected) else None,
        'matrix': matrix,
        'errors': [row for row in selected if row['expected_route'] != row['predicted_route']],
    }


def write_metrics(metrics):
    fields = ('router', 'model', 'cases', 'correct', 'accuracy', 'macro_f1',
              'mean_latency_ms', 'cost_records', 'total_reported_cost', 'estimated_cost_usd')
    with METRICS_PATH.open('w', encoding='utf-8', newline='') as output_file:
        writer = csv.DictWriter(output_file, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(metrics)


def write_report(rows, benchmark_hash, metrics):
    dates = sorted(row['run_at_utc'] for row in rows)
    lines = [
        '<div dir="rtl">', '', '# ارزیابی مسیریاب‌ها — فاز ۱', '',
        f'تاریخ تحلیل: {datetime.now(timezone.utc).date().isoformat()} (UTC)  ',
        f'زمان اجرای ثبت‌شده: {dates[0]} تا {dates[-1]}  ',
        f'بنچمارک: `data/benchmark/benchmark_v1.jsonl`، نسخه محلی `v1-draft`، SHA-256: `{benchmark_hash}`', '',
        '## روش و شرایط', '',
        'ورودی تحلیل `reports/docs/phase-1-routes.csv` است. هر سه روش روی همان موارد مسیریابی اجرا شده‌اند؛ '
        'شناسه، متن، برچسب، نوع مورد و هش بنچمارک با دادهٔ فعلی تطبیق داده شدند. '
        'پاسخ ناموفق یا مجموعه ناقص باعث توقف تحلیل می‌شود. مدل‌های ثبت‌شده و معیارها در جدول آمده‌اند. '
        'تنظیمات اجرا در `src/scripts/compare_routes.py`، `src/tools/jev_router.py` و '
        '`src/tools/comparison_routers.py` ثبت شده‌اند؛ LLM با temperature صفر اجرا شده است.', '',
        'دقت برابر تعداد برچسب‌های درست تقسیم بر تعداد نمونه‌هاست. macro-F1 میانگین F1 شش مسیر است؛ '
        'برای مخرج صفر، F1 آن مسیر صفر در نظر گرفته می‌شود. تأخیر میانگین زمان ثبت‌شده برای هر درخواست است.', '',
        '| روش | مدل ثبت‌شده | درست/کل | دقت | macro-F1 | میانگین تأخیر (ms) | هزینه تخمینی (دلار) |',
        '|---|---|---:|---:|---:|---:|---|',
    ]
    for item in metrics:
        cost = 'نامشخص'
        if item['estimated_cost_usd'] is not None:
            cost = f"{item['estimated_cost_usd']:.8f}"
        lines.append(f"| {item['router']} | {item['model']} | {item['correct']}/{item['cases']} | "
                     f"{item['accuracy']:.4f} | {item['macro_f1']:.4f} | {item['mean_latency_ms']:.2f} | {cost} |")
    lines.extend(['', 'تخمین هزینه بر اساس تعرفه‌های اعلام‌شده توسط کاربر برای هر یک میلیون توکن است: '
                  'Jev ورودی ۰٫۰۴۲ دلار و خروجی رایگان؛ GPT-4o mini ورودی ۰٫۱۵ و خروجی ۰٫۰۷۵ دلار. '
                  'تعداد توکن ورودی و خروجی از `usage_json` هر پاسخ گرفته شده است. این تخمین لزوماً '
                  'صورتحساب واقعی ارائه‌دهنده نیست و تخفیف توکن کش‌شده را لحاظ نمی‌کند. '
                  'جمع `usage.cost` گزارش‌شده برای LLM جداگانه در CSV نگهداری می‌شود؛ واحد آن در داده '
                  'تأیید نشده است. روش قواعد تماس API ندارد، '
                  'اما هزینهٔ اجرایی آن اندازه‌گیری نشده است. تأخیر شبکه و سرویس در نتایج روش‌های API '
                  'وجود دارد؛ زمان‌ها به شرایط اجرا وابسته‌اند.', '', '## ماتریس‌های درهم‌ریختگی', '',
                  'ردیف مسیر مورد انتظار و ستون مسیر پیش‌بینی‌شده است.', ''])
    for item in metrics:
        lines.extend([f"### {item['router']}", '', '| انتظار / پیش‌بینی | ' + ' | '.join(ROUTES) + ' |',
                      '|---|' + '---:|' * len(ROUTES)])
        for expected in ROUTES:
            counts = [str(item['matrix'][(expected, predicted)]) for predicted in ROUTES]
            lines.append('| ' + expected + ' | ' + ' | '.join(counts) + ' |')
        lines.append('')
    lines.extend(['## موارد خطا و ابهام', '', '| روش | شناسه | نوع مورد | مسیر مورد انتظار | مسیر انتخاب‌شده |',
                  '|---|---|---|---|---|'])
    for item in metrics:
        for row in item['errors']:
            lines.append(f"| {item['router']} | {row['case_id']} | {row['case_type']} | "
                         f"{row['expected_route']} | {row['predicted_route']} |")
    lines.extend(['', 'برای متن هر مورد و سایر موارد مبهم به فایل نتایج و بنچمارک مراجعه کنید. '
                  'درخواست‌های تماس یا افشای شمارهٔ فروشنده خارج از محدوده‌اند؛ پیش‌بینی جست‌وجوی دیوار '
                  'برای چنین مواردی خطای مسیر است. قیمت پیشنهادی آگهی نیز نرخ رسمی نیست.', '',
                  '## محدودیت‌ها و بازتولید', '',
                  'این نمونه‌ها از بنچمارک محلی `v1-draft` هستند، نه بنچمارک مشترک مدرس؛ '
                  'برچسب‌ها بازبینی مستقل نشده‌اند و نمونه کوچک است. نتایج این مجموعه '
                  'تعمیم به درخواست‌های جدید را اثبات نمی‌کنند. '
                  'اطمینان خام Jev احتمال کالیبره‌شده نیست. این گزارش فقط اجرای ثبت‌شده را تحلیل می‌کند '
                  'و هزینه یا اجرای جدیدی ایجاد نمی‌کند.', '',
                  'برای بازتولید، از ریشهٔ پروژه `python -m src.scripts.evaluate_routes` را اجرا کنید؛ '
                  'فایل‌های ورودی و خروجی‌ها باید در مسیرهای ذکرشده موجود یا قابل نوشتن باشند. '
                  'اجرای مجدد تحلیل، دو خروجی گزارش را بازنویسی می‌کند.', '', '</div>', ''])
    REPORT_PATH.write_text('\n'.join(lines), encoding='utf-8')


def main():
    rows, benchmark_hash = load_results()
    metrics = [calculate_metrics(rows, router) for router in ROUTERS]
    write_metrics(metrics)
    write_report(rows, benchmark_hash, metrics)
    print(f'Metrics: {METRICS_PATH}; report: {REPORT_PATH}')


if __name__ == '__main__':
    main()
