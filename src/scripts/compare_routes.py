import csv
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from src.scripts.check_llm_router import API_URL, MODEL
from src.tools.comparison_routers import route_with_llm, route_with_rules
from src.tools.jev_router import API_KEY, ROUTES, classify_route


BENCHMARK_PATH = Path('data/benchmark/benchmark_v1.jsonl')
OUTPUT_PATH = Path('reports/docs/phase-1-routes.csv')
FIELDS = [
    'benchmark_sha256', 'run_at_utc', 'case_id', 'case_type', 'query',
    'expected_route', 'router', 'predicted_route', 'status', 'error_type',
    'model', 'latency_ms', 'confidence', 'usage_json',
]


def load_cases(path):
    data = path.read_bytes()
    cases = []
    seen_ids = set()
    for line in data.decode('utf-8').splitlines():
        record = json.loads(line)
        if record.get('task') != 'route':
            continue
        case_id = record.get('id')
        query = record.get('query')
        if not isinstance(case_id, str) or not case_id.strip() or case_id in seen_ids:
            raise ValueError('Route cases must have unique, non-empty IDs.')
        if not isinstance(query, str) or not query.strip() or record.get('expected_route') not in ROUTES:
            raise ValueError(f'Invalid route case: {case_id}')
        seen_ids.add(case_id)
        cases.append(record)
    if not cases:
        raise ValueError('Benchmark contains no route cases.')
    return cases, hashlib.sha256(data).hexdigest()


def run_router(router, query):
    if router == 'jev':
        return classify_route(query, API_KEY)
    if router == 'llm':
        return route_with_llm(query, API_KEY, MODEL, API_URL)
    if router == 'rules':
        started = time.perf_counter()
        route = route_with_rules(query)
        return {'predicted_route': route, 'model': 'rules', 'latency_ms': (time.perf_counter() - started) * 1000}
    raise ValueError(f'Unknown router: {router}')


def compare(cases, benchmark_hash, output_path):
    failures = 0
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open('w', encoding='utf-8', newline='') as output_file:
        writer = csv.DictWriter(output_file, fieldnames=FIELDS)
        writer.writeheader()
        for case in cases:
            for router in ('jev', 'llm', 'rules'):
                row = {
                    'benchmark_sha256': benchmark_hash,
                    'run_at_utc': datetime.now(timezone.utc).isoformat(),
                    'case_id': case['id'],
                    'case_type': case.get('case_type', ''),
                    'query': case['query'],
                    'expected_route': case['expected_route'],
                    'router': router,
                }
                try:
                    result = run_router(router, case['query'])
                    row.update({
                        'predicted_route': result['predicted_route'],
                        'status': 'ok',
                        'model': result.get('model', ''),
                        'latency_ms': result.get('latency_ms', ''),
                        'confidence': result.get('confidence', ''),
                        'usage_json': json.dumps(result.get('usage'), ensure_ascii=False),
                    })
                except (requests.RequestException, ValueError, KeyError, TypeError) as error:
                    failures += 1
                    row.update({'status': 'error', 'error_type': type(error).__name__})
                writer.writerow(row)
                output_file.flush()
                print(f"{case['id']} {router}: {row['status']}", flush=True)
    return failures


if __name__ == '__main__':
    benchmark_cases, digest = load_cases(BENCHMARK_PATH)
    failure_count = compare(benchmark_cases, digest, OUTPUT_PATH)
    print(f'Results: {OUTPUT_PATH}; failures: {failure_count}')
    if failure_count:
        raise SystemExit(1)
