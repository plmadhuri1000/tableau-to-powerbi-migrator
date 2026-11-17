"""Lenient parsing of AI responses that should contain one JSON object.

Models sometimes add a sentence before or after the JSON, or wrap it in a code fence.
This takes the first complete JSON object or array in the text. If none is found, it
raises the same ValueError as before, so retries and error reporting are unchanged.
"""
from __future__ import annotations

import json
from typing import Any


def parse_json_response(cleaned: str, agent_name: str) -> Any:
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as first_error:
        decoder = json.JSONDecoder()
        for index, char in enumerate(cleaned):
            if char not in "{[":
                continue
            try:
                value, _ = decoder.raw_decode(cleaned, index)
            except json.JSONDecodeError:
                continue
            if isinstance(value, (dict, list)):
                return value
        raise ValueError(f"{agent_name} returned invalid JSON: {first_error}") from first_error
