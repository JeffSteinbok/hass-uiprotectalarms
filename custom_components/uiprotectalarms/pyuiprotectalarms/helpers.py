"""Helper functions for PyUIProtectAlarms library."""

import json
import logging
import re
from dataclasses import dataclass
from http import HTTPStatus
from typing import Optional

import jwt
import requests
from requests.exceptions import JSONDecodeError
import urllib3

from .exceptions import NvrError
from .constants import GLOBAL_AUTOMATIONS_PATH

# Initialize logger using standard Python logging pattern
_LOGGER = logging.getLogger(__name__)

# UniFi Protect controllers typically use self-signed certificates, so
# certificate verification is intentionally disabled for all API calls.
# Suppress the resulting InsecureRequestWarning to avoid log spam.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Timeout for API calls in seconds
API_TIMEOUT = 30
ERROR_LOG_LIMIT = 500
ERROR_MESSAGE_LIMIT = 160


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 3] + "..."


@dataclass(frozen=True)
class ProtectErrorResponse:
    """Redacted excerpts of a failed Protect API response."""

    body: str
    message: str
    global_alarm_manager_rejection: bool = False

    @staticmethod
    def suffix(response: object) -> str:
        """Add Protect's reason to an existing status error when available."""
        if isinstance(response, ProtectErrorResponse) and response.message:
            hint = (
                " (Check the Alarm Manager mode in UniFi Protect or update the integration.)"
                if response.global_alarm_manager_rejection else ""
            )
            return f": {response.message}{hint}"
        return ""


class Helpers:
    """Helper class providing utility functions for PyUIProtectAlarms library.
    
    Includes methods for making HTTP API calls, redacting sensitive information,
    and decoding authentication tokens.
    """
    
    # Flag to also redact personal details (email, username, ids) in logs.
    # Credentials (cookies, CSRF/auth tokens, passwords) are always redacted,
    # whatever this flag says.
    shouldredact = False

    REDACTED = "##_REDACTED_##"

    # Header names, or field names in a JSON body, that carry credentials.
    # Matched case-insensitively anywhere in the name, so "Cookie",
    # "Set-Cookie", "X-CSRF-Token", "Authorization", "csrfToken" and
    # "accessToken" all match.
    _SECRET_KEY_RE = re.compile(
        r"token|password|passwd|secret|cookie|csrf|authorization|authkey|api[_-]?key|^tk$",
        re.IGNORECASE,
    )

    # Personal details, only redacted when shouldredact is enabled.
    _PERSONAL_KEYS = frozenset(("email", "username", "accountid", "uuid", "cid"))

    # A "key": "string value" pair inside a JSON string.
    _JSON_STRING_FIELD_RE = re.compile(r'"((?:[^"\\]|\\.)*)"(\s*:\s*)"((?:[^"\\]|\\.)*)"')
    _CREDENTIAL_TEXT_RE = re.compile(
        r"\b(?:bearer\s+\S+|(?:[\w-]*(?:cookie|csrf|authorization|password|passwd|"
        r"token|secret|authkey|api[_-]?key)|tk)[\w-]*[\s\"']*[:=]|"
        r"eyJ[\w-]+\.[\w-]+\.[\w-]+)",
        re.IGNORECASE,
    )

    @classmethod
    def _should_redact_key(cls, key) -> bool:
        """Return True if the value stored under this key must not be logged."""
        if not isinstance(key, str):
            return False
        if cls._SECRET_KEY_RE.search(key):
            return True
        return cls.shouldredact and key.lower() in cls._PERSONAL_KEYS

    @classmethod
    def redact_data(cls, data):
        """Return a copy of request headers or a JSON body that is safe to log.

        Values under credential keys are always replaced with '##_REDACTED_##',
        personal details only when shouldredact is enabled. Nested dicts and
        lists are handled; the input is not modified.
        """
        if isinstance(data, dict):
            return {
                key: cls.REDACTED if cls._should_redact_key(key) else cls.redact_data(value)
                for key, value in data.items()
            }
        if isinstance(data, (list, tuple)):
            return [cls.redact_data(item) for item in data]
        return data

    @classmethod
    def _loggable_payload(cls, api: str, data):
        """Hide Global Automation action data, which can contain arbitrary webhook payloads."""
        if api == GLOBAL_AUTOMATIONS_PATH or api.startswith(GLOBAL_AUTOMATIONS_PATH + "/"):
            return cls.REDACTED
        return cls.redact_data(data)

    @classmethod
    def redactor(cls, stringvalue: str) -> str:
        """Redact sensitive information from a JSON string for safe logging.

        String values of credential fields are always replaced with
        '##_REDACTED_##'; personal details (email, username, ids) only when
        shouldredact is enabled. Prefer redact_data() on the object before
        serializing it, which also catches non-string values.

        Args:
            stringvalue: The string containing potentially sensitive information

        Returns:
            The string with sensitive values redacted
        """

        def _replace(match: re.Match) -> str:
            if cls._should_redact_key(match.group(1)):
                return f'"{match.group(1)}"{match.group(2)}"{cls.REDACTED}"'
            return match.group(0)

        return cls._JSON_STRING_FIELD_RE.sub(_replace, stringvalue)

    @staticmethod
    def call_api(
        url: str,
        api: str,
        method: str,
        json_object: Optional[dict] = None,
        headers: Optional[dict] = None,
    ) -> requests.Response:
        """Make HTTP API calls to UniFi Protect.
        
        Supports GET, POST, PUT, and PATCH methods. Logs request details at debug level.
        
        Args:
            url: Base URL of the API server
            api: API endpoint path
            method: HTTP method (get, post, put, patch)
            json_object: Optional JSON data to send with the request
            headers: Optional HTTP headers
            
        Returns:
            requests.Response object from the API call
            
        Raises:
            requests.exceptions.RequestException: If the request fails
        """
        response_object = None
        try:
            _LOGGER.debug("=======call_api=============================")
            _LOGGER.debug("[%s] calling '%s' api", method, api)
            _LOGGER.debug("API call URL: \n  %s%s", url, api)
            _LOGGER.debug(
                "API call headers: \n  %s", json.dumps(Helpers.redact_data(headers))
            )
            _LOGGER.debug(
                "API call json: \n  %s", json.dumps(Helpers._loggable_payload(api, json_object))
            )
            if method.lower() == "get":
                response_object = requests.get(
                    url + api,
                    headers=headers,
                    params={**json_object},
                    timeout=API_TIMEOUT,
                    verify = False
                )
            elif method.lower() == "post":
                response_object = requests.post(
                    url + api,
                    json=json_object,
                    headers=headers,
                    params={},
                    timeout=API_TIMEOUT,
                    verify = False
                )
            elif method.lower() == "put":
                response_object = requests.put(
                    url + api,
                    json=json_object,
                    headers=headers,
                    timeout=API_TIMEOUT,
                    verify=False
                )
            elif method.lower() == "patch":
                response_object = requests.patch(
                    url + api, 
                    json=json_object, 
                    headers=headers, 
                    timeout=API_TIMEOUT,
                    verify=False
                )                
        except requests.exceptions.RequestException as exception:
            _LOGGER.debug(exception)
            raise exception
        else:
            if response_object.status_code != 200:
                _LOGGER.debug("Unable to fetch %s%s", url, api)
        return response_object
    
    @staticmethod
    def decode_json_response(response: requests.Response, method: str, api: str):
        """Parse a JSON response and report failures without exposing the body."""
        try:
            return response.json()
        except requests.exceptions.JSONDecodeError:
            raise NvrError(
                f"{method.upper()} {api} returned invalid JSON (HTTP {response.status_code})"
            ) from None

    @classmethod
    def _error_response(
        cls, response: requests.Response, api: str, headers: dict | None
    ) -> ProtectErrorResponse:
        """Redact an unsuccessful reply before retaining excerpts."""
        try:
            payload = response.json()
        except JSONDecodeError:
            payload = response.text

        # Global rules can contain arbitrary webhook data. Keep diagnostic fields only.
        if api == GLOBAL_AUTOMATIONS_PATH or api.startswith(GLOBAL_AUTOMATIONS_PATH + "/"):
            payload = {
                key: payload[key]
                for key in ("error", "message", "name", "code")
                if isinstance(payload, dict) and isinstance(payload.get(key), (str, int))
            } or cls.REDACTED

        # A proxy may echo a credential in a free-form message instead of a JSON field.
        credentials = set()
        for source in (headers or {}, response.headers):
            for key, value in source.items():
                if value and cls._should_redact_key(key):
                    credentials.add(value)
                    if key.lower() in ("cookie", "set-cookie"):
                        credentials.update(
                            part.partition("=")[2].strip().strip('"')
                            for part in value.split(";") if "=" in part
                        )
                    elif key.lower() == "authorization":
                        credentials.add(value.rpartition(" ")[2])
        credential_values = sorted(credentials - {""}, key=len, reverse=True)

        def redact_text(value):
            if isinstance(value, dict):
                return {key: redact_text(item) for key, item in value.items()}
            if isinstance(value, list):
                return [redact_text(item) for item in value]
            if isinstance(value, str):
                if cls._CREDENTIAL_TEXT_RE.search(value) or (
                    value.lstrip().startswith("<") and cls._SECRET_KEY_RE.search(value)
                ):
                    return cls.REDACTED
                for secret in credential_values:
                    value = value.replace(secret, cls.REDACTED)
                return " ".join(value.split())
            return value

        safe_payload = redact_text(cls.redact_data(payload))
        body = safe_payload if isinstance(safe_payload, str) else json.dumps(safe_payload)
        message = body
        if isinstance(safe_payload, dict):
            for key in ("error", "message"):
                if isinstance(safe_payload.get(key), str) and safe_payload[key]:
                    message = safe_payload[key]
                    break
        return ProtectErrorResponse(
            _truncate(body, ERROR_LOG_LIMIT),
            _truncate(message, ERROR_MESSAGE_LIMIT),
            global_alarm_manager_rejection="global alarm manager" in message.casefold(),
        )

    @staticmethod
    def call_json_api(
        url: str,
        api: str,
        method: str,
        json_object: Optional[dict] = None,
        headers: Optional[dict] = None,
    ) -> tuple[dict | list | ProtectErrorResponse | None, int]:
        """Make HTTP API calls and parse JSON response.
        
        Wrapper around call_api that extracts and parses JSON response data.
        
        Args:
            url: Base URL of the API server
            api: API endpoint path
            method: HTTP method (get, post, put, patch)
            json_object: Optional JSON data to send with the request
            headers: Optional HTTP headers
            
        Returns:
            Tuple of (parsed JSON or redacted error response, HTTP status code).

        Raises:
            NvrError: If a non-empty HTTP 200 response contains invalid JSON.
        """
        response_object = None
        response = None
        status_code = 0
        try:
            response_object = Helpers.call_api(url, api, method, json_object, headers)
        except requests.exceptions.RequestException as exception:
            _LOGGER.debug(exception)
        else:
            if response_object.status_code == 200:
                status_code = 200
                if response_object.content:
                    response = Helpers.decode_json_response(response_object, method, api)
                    _LOGGER.debug(
                        "API response: \n\n  %s \n ",
                        json.dumps(Helpers._loggable_payload(api, response)),
                    )
            else:
                # Return the real status code (e.g. 401) so callers can re-authenticate
                status_code = response_object.status_code
                if response_object.content:
                    try:
                        response = Helpers._error_response(response_object, api, headers)
                    except Exception:  # pylint: disable=broad-exception-caught
                        # Decoder or redactor errors may themselves contain the raw body.
                        _LOGGER.debug("Unable to prepare Protect response body for logging")
                is_write = method.lower() in ("patch", "put", "post")
                expected_status = status_code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN)
                # A 204 confirms a successful Global Automation pause or resume.
                if status_code == HTTPStatus.NO_CONTENT and api.startswith(GLOBAL_AUTOMATIONS_PATH + "/"):
                    expected_status = True
                _LOGGER.log(
                    logging.WARNING if is_write and not expected_status else logging.DEBUG,
                    "Protect %s %s%s (status %s)%s",
                    method.upper(), url, api, status_code,
                    f"; Protect response body: {response.body}" if response else "",
                )
        return response, status_code

    @staticmethod
    def decode_token_cookie(token_cookie: str) -> dict[str, any] | None:
        """Decode and validate a JWT authentication token.
        
        Decodes the token without signature verification but checks expiration.
        
        Args:
            token_cookie: JWT token string to decode
            
        Returns:
            Decoded token payload as dict if valid, None if expired or invalid
        """
        try:
            return jwt.decode(
                token_cookie,
                options={"verify_signature": False, "verify_exp": True},
            )
        except jwt.ExpiredSignatureError:
            _LOGGER.debug("Authentication token has expired.")
            return None
        except Exception as broad_ex:
            _LOGGER.debug("Authentication token decode error: %s", broad_ex)
            return None
