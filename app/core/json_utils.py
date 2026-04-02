import json
from typing import Any


def json_dumps(data: Any, default: Any | None = None) -> str:
    return json.dumps(data, ensure_ascii=False, default=default)


def json_loads(data: str | None, fallback: Any) -> Any:
    if not data:
        return fallback
    try:
        return json.loads(data)
    except json.JSONDecodeError:
        return fallback
