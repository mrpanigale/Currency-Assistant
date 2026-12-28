import time

import requests


MODEL = 'typesafe/jev-1.14'
API_URL = 'https://api.gapgpt.ir/v1/systemone'
API_KEY = 'sk-H46F3xlX3pFoYlO8Uac6Bw4YGoQfexqSBOweOOxSWYfjg2QF'
ROUTES = {
    'rag': 'Answer a knowledge question from authorized documents.',
    'quote': 'Look up an authorized current gold or currency rate, not a Divar listing.',
    'calculate': 'Calculate a value deterministically from the user inputs.',
    'divar_search': 'Search Divar listings when explicitly requested, even if filters need clarification.',
    'clarification': 'The intended route is ambiguous and requires clarification.',
    'out_of_scope_or_insufficient_evidence': 'The request is outside the allowed scope or cannot be answered with sufficient evidence.',
}


def classify_route(query, api_key=None, session=requests):
    """Select a route without answering the request or executing tools."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError('Query must be a non-empty string.')
    if api_key is None:
        api_key = API_KEY
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError('API key must be a non-empty string.')

    payload = {
        'model': MODEL,
        'state': {'user_request': query},
        'questions': {'route': {
            'type': 'choice',
            'instructions': 'Choose the appropriate system route for the user request. Do not answer the request.',
            'criteria': ROUTES,
        }},
    }
    started = time.perf_counter()
    response = session.post(
        API_URL,
        headers={'Authorization': f'Bearer {api_key.strip()}'},
        json=payload,
        timeout=30,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000
    response.raise_for_status()
    try:
        body = response.json()
        answer = body['answers']['route']
        route = answer['choice']
        model = body['model']
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError('Jev response is missing a valid route or model.') from error
    if not isinstance(route, str) or route not in ROUTES:
        raise ValueError('Jev returned an unexpected route.')
    if not isinstance(model, str) or not model.strip():
        raise ValueError('Jev response is missing a valid model.')
    return {
        'predicted_route': route,
        'confidence': answer.get('confidence'),
        'model': model,
        'latency_ms': elapsed_ms,
        'usage': body.get('usage'),
    }
