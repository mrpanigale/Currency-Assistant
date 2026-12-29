from src.tools.comparison_routers import route_with_llm
from src.tools.jev_router import API_KEY


MODEL = 'gpt-4o-mini'
API_URL = 'https://api.gapgpt.ir/v1/chat/completions'


if __name__ == '__main__':
    result = route_with_llm('در دیوار تهران دنبال دستبند طلا بگرد.', API_KEY, MODEL, API_URL)
    print(result)
