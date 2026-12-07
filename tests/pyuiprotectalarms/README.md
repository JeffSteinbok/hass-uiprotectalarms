# PyUIProtectAlarms Library Tests

This directory contains unit tests for the PyUIProtectAlarms library - the core Python library that interfaces with the UniFi Protect API.

## Test Files

- `test_general_api.py` - Tests for authentication and alarm API behavior
- `test_helpers.py` - Tests for helper utility functions (redaction, token decoding, etc.)
- `test_log_redaction.py` - Tests for debug logging configuration and credential redaction
- `testbase.py` - Base test class with fixtures and mocking setup
- `call_json.py` - Loader for sample API responses
- `imports.py` - Centralized imports for tests
- `api_responses/` - Mock API response JSON files

## Running Tests

From the project root:

```bash
# Run all pyuiprotectalarms tests
pytest tests/pyuiprotectalarms/

# Run specific test file
pytest tests/pyuiprotectalarms/test_helpers.py

# Run with verbose output
pytest tests/pyuiprotectalarms/ -v
```
