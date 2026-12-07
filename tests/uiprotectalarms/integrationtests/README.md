# UIProtectAlarms Integration Tests

These tests cover the Home Assistant integration and its interaction with Protect. The tests in `test_home_assistant.py` use the real Home Assistant Core test instance and mock the Protect API.

## Test Files

- `test_home_assistant.py` - Config and options flows, entity registry, switch services, and config entry lifecycle
- `integrationtestbase.py` - Base class for tests that mock the Protect API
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

Use the dependencies in the [test setup instructions](../../README.md#test-requirements).

## Adding New Tests

When adding integration tests:
Use the real Home Assistant fixture in `test_home_assistant.py` for tests that exercise Home Assistant entry points. Use `IntegrationTestBase` for focused tests of Protect responses and entity behavior.
