"""Load sample Protect API responses."""

import json
from pathlib import Path

API_RESPONSES = Path(__file__).resolve().parent / "api_responses"


def get_response_from_file(filename: str):
    """Read a response fixture independently of the working directory."""
    return json.loads((API_RESPONSES / filename).read_text(encoding="utf-8"))
