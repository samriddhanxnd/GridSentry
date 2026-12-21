"""DynamoDB stores numbers as Decimal and rejects float. These convert plain JSON-style data both ways."""
import json
from decimal import Decimal
from typing import Any


def to_item(value: Any) -> Any:
    return json.loads(json.dumps(value), parse_float=Decimal)


def from_item(value: Any) -> Any:
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: from_item(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_item(v) for v in value]
    return value
