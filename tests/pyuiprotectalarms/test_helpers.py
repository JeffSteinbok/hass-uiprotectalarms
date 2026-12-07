"""Test helpers for PyUIProtectAlarms."""
from unittest.mock import patch

import pytest
import requests

from custom_components.uiprotectalarms.pyuiprotectalarms.exceptions import NvrError

from  .imports import Helpers

class TestHelpers:
    """Test helpers for PyUIProtectAlarms."""

    def test_non_json_local_response_reports_endpoint(self):
        """Identify a broken JSON contract on the Local Automations endpoint."""
        response = requests.Response()
        response.status_code = 200
        response._content = b'{"incomplete":'
        with (
            patch.object(Helpers, "call_api", return_value=response),
            pytest.raises(
                NvrError,
                match=r"GET /proxy/protect/api/automations returned invalid JSON \(HTTP 200\)",
            ),
        ):
            Helpers.call_json_api("https://console.example", "/proxy/protect/api/automations", "get")

    def test_redactor(self, monkeypatch):
        """Test redactor function."""
        monkeypatch.setattr(Helpers, "shouldredact", True)
        test_string = '{"username": "user1", "password": "mypassword", "token": "abcd1234", "data": "value"}'
        redacted_string = Helpers.redactor(test_string)
        assert 'mypassword' not in redacted_string
        assert 'abcd1234' not in redacted_string
        assert 'user1' not in redacted_string
        assert '##_REDACTED_##' in redacted_string

    def test_decode_token_cookie(self):
        """Test decode_token_cookie function."""
        import jwt
        import time

        # Create a valid token
        payload = {
            "sub": "1234567890",
            "name": "John Doe",
            "iat": int(time.time()),
            "exp": int(time.time()) + 60  # Expires in 60 seconds
        }
        secret = 'secret'
        valid_token = jwt.encode(payload, secret, algorithm='HS256')

        decoded = Helpers.decode_token_cookie(valid_token)
        assert decoded is not None
        assert decoded['sub'] == "1234567890"

        # Create an expired token
        expired_payload = {
            "sub": "1234567890",
            "name": "John Doe",
            "iat": int(time.time()) - 120,
            "exp": int(time.time()) - 60  # Expired 60 seconds ago
        }
        expired_token = jwt.encode(expired_payload, secret, algorithm='HS256')

        decoded_expired = Helpers.decode_token_cookie(expired_token)
        assert decoded_expired is None
