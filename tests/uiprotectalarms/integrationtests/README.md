# UIProtectAlarms Integration Tests

This directory contains Home Assistant integration tests that verify the complete integration behavior including entity creation, state management, and service calls.

## Test Files

- `integrationtestbase.py` - Base class for integration tests with mocking setup
- `test_switch_entities.py` - Tests for switch entity creation and attributes
- `test_alarm_discovery.py` - Tests for alarm and notification refresh
- `test_diagnostics.py` - Tests for diagnostics and redaction
- `test_global_automations.py` - Tests for Global rule toggling and Local fallback
- `test_login.py` - Tests for setup, login failures, and credential changes
- `test_notification_switch.py` - Tests for push and email switches
- `imports.py` - Centralized imports
- `defaults.py` - Default test values

## What These Tests Verify

Integration tests verify the full integration behavior:
- Config entry creation and setup
- Entity registration in Home Assistant
- Entity state management
- Service call handling
- Integration lifecycle (setup, reload, unload)

## Running Tests

```bash
# Run all integration tests
pytest tests/uiprotectalarms/integrationtests/ -v

# Run specific test file
pytest tests/uiprotectalarms/integrationtests/test_switch_entities.py -v

# Show debug logs during the run
pytest tests/uiprotectalarms/integrationtests/ -v --log-cli-level=DEBUG
```

## Requirements

Use the dependencies in the [test setup instructions](../../README.md#test-requirements). These tests mock Protect API requests and Home Assistant state.

## Adding New Tests

When adding integration tests:
1. Reuse `IntegrationTestBase` when you need its mocked API setup.
2. Use `asyncio.run()` to exercise async code from a synchronous pytest test.
3. Mock the Home Assistant instance and config entry as needed. See `test_login.py` for examples.
