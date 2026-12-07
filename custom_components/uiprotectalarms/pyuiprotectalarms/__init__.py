"""UniFi Protect Server Wrapper."""
from collections.abc import Callable
from http import HTTPStatus
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Optional, Any, cast
from urllib.parse import SplitResult

import threading
import hashlib
import logging
import re
import time
import requests

import aiohttp
from yarl import URL
from .constants import (
    LOGGER_NAME,
    UIProtectApi,
    UIPROTECT_APIS,
    UIPROTECT_API_PATH,
    UIPROTECT_API_METHOD
)

from .helpers import Helpers
from .exceptions import (NvrError, NotAuthorized, BadRequest)
from .pyuiprotectautomation import PyUIProtectAutomation
from .pyuiprotectnotification import PyUIProtectNotification

TOKEN_COOKIE_MAX_EXP_SECONDS = 60

# retry timeout for thumbnails/heatmaps
RETRY_TIMEOUT = 10
PROTECT_APT_URLS = [
    "https://apt.artifacts.ui.com/dists/stretch/release/binary-arm64/Packages",
    "https://apt.artifacts.ui.com/dists/bullseye/release/binary-arm64/Packages",
]

_LOGGER = logging.getLogger(LOGGER_NAME)
_COOKIE_RE = re.compile(r"^set-cookie: ", re.IGNORECASE)

def get_user_hash(host: str, username: str) -> str:
    session = hashlib.sha256()
    session.update(host.encode("utf8"))
    session.update(username.encode("utf8"))
    return session.hexdigest()

def get_response_reason(response: aiohttp.ClientResponse) -> str:
    """Get the reason from the response."""
    return response.reason or "Unknown"

class PyUIProtectAlarms:
    """Class to communicate with the Unifi Protect server."""
    _host: str
    _port: int
    _username: str
    _password: str
    _verify_ssl: bool

    _is_authenticated: bool = False
    _last_token_cookie: str = None
    _last_token_cookie_decode: dict[str, Any] | None = None
    _last_csrf_token: str = None
    _cookiename = "TOKEN"

    def __init__(
        self,
        host: str,
        username: str,
        password: str,
    ) -> None:
        self._auth_lock = threading.Lock()
        # The periodic sync and the refresh action can load in parallel
        self._automations_lock = threading.Lock()
        self._host = host
        self._port = 443

        self._username = username
        self._password = password
        
        self._automation_rule_prefix = None
        self._automations : dict[str, PyUIProtectAutomation] = {}
        self._notifications : dict[str, PyUIProtectNotification] = {}
        self._notification_source = None
        self._users : list[dict] = []

        self._last_sync_succeeded = True
        self._sync_listeners: set[Callable[[], None]] = set()

        self._update_url()

    @property
    def last_sync_succeeded(self) -> bool:
        """Return whether the latest sync succeeded."""
        return self._last_sync_succeeded

    def set_sync_result(self, succeeded: bool) -> bool:
        """Record the HA sync result and notify listeners if it changed."""
        if self._last_sync_succeeded == succeeded:
            return False
        self._last_sync_succeeded = succeeded
        for listener in tuple(self._sync_listeners):
            listener()
        return True

    def add_sync_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Subscribe to sync result changes and return an unsubscribe callback."""
        self._sync_listeners.add(listener)
        return lambda: self._sync_listeners.discard(listener)

    @property
    def automation_rule_prefix(self):
        """For filtering automations by name."""
        return self._automation_rule_prefix
    
    @automation_rule_prefix.setter
    def automation_rule_prefix(self, value: str):
        """For filtering automations by name."""
        self._automation_rule_prefix = value

    @property
    def automations(self) -> dict[PyUIProtectAutomation]:
        """Return the automations."""
        return self._automations

    @property
    def notifications(self) -> dict[PyUIProtectNotification]:
        """Return the notifications."""
        return self._notifications

    @property
    def users(self) -> list[dict]:
        """Return the users."""
        return self._users

    def _update_cookiename(self, cookie: SimpleCookie) -> None:
        if "UOS_TOKEN" in cookie:
            self._cookiename = "UOS_TOKEN"

    def _update_url(self) -> None:
        """Updates the url after changing _host or _port."""
        if self._port != 443:
            self._url = URL(f"https://{self._host}:{self._port}")
        else:
            self._url = URL(f"https://{self._host}")

        self.base_url = str(self._url)

    def _raise_for_status(
        self, response: aiohttp.ClientResponse, raise_exception: bool = True
    ) -> None:
        """Raise an exception based on the response status."""
        url = response.url
        reason = get_response_reason(response)
        msg = "Request failed: %s - Status: %s - Reason: %s"
        status = response.status

        if raise_exception:
            if status in {
                HTTPStatus.UNAUTHORIZED.value,
                HTTPStatus.FORBIDDEN.value,
            }:
                raise NotAuthorized(msg % (url, status, reason))
            elif status == HTTPStatus.TOO_MANY_REQUESTS.value:
                _LOGGER.debug("Too many requests - Login is rate limited: %s", response)
                raise NvrError(msg % (url, status, reason))
            elif (
                status >= HTTPStatus.BAD_REQUEST.value
                and status < HTTPStatus.INTERNAL_SERVER_ERROR.value
            ):
                raise BadRequest(msg % (url, status, reason))
            raise NvrError(msg % (url, status, reason))

        _LOGGER.debug(msg, url, status, reason)

    def ensure_authenticated(self) -> None:
        """Ensure we are authenticated."""
        if self.is_authenticated() is False:
            self.authenticate()
    
    def call_uiprotect_api(self, api: str, path:str = None, json_object: Optional[dict] = None) -> tuple[dict, int]:
        """Call the UIProtect API.

        For all calls except LOGIN this makes sure a valid session exists first
        and re-authenticates once (and retries) if the console answers 401/403.
        Without this the session expires after some time and every later call
        fails silently.
        """
        _LOGGER.debug("Calling UIProtect API: {%s}", api)
        _LOGGER.debug("Calling UIProtect API - path={%s}", path)

        if json_object is None:
            json_object = {}

        if (api == UIProtectApi.LOGIN):
            login_path = UIPROTECT_APIS[api][UIPROTECT_API_PATH]
            login_method = UIPROTECT_APIS[api][UIPROTECT_API_METHOD]
            response_obj = Helpers.call_api(
                self.base_url,
                login_path,
                login_method,
                json_object,
                None,
            )
            if (response_obj.status_code == 200):
                response = Helpers.decode_json_response(response_obj, login_method, login_path)
                self._update_last_token_cookie(response_obj)
                self._is_authenticated = True
                return response, response_obj.status_code
            return None, response_obj.status_code

        full_path = UIPROTECT_APIS[api][UIPROTECT_API_PATH]
        if (path is not None):
            full_path = f"{full_path}/{path}"
            _LOGGER.debug("call_uiprotect_api: full_path={%s}", full_path)

        for attempt in range(2):
            if attempt == 1 or not self.is_authenticated():
                if attempt == 1:
                    _LOGGER.info("UIProtect session rejected, re-authenticating")
                self._is_authenticated = False
                self.authenticate()

            response, status_code = Helpers.call_json_api(
                self.base_url,
                full_path,
                UIPROTECT_APIS[api][UIPROTECT_API_METHOD],
                json_object,
                {"Cookie": f"{self._cookiename}={self._last_token_cookie}",
                 "X-CSRF-Token": self._last_csrf_token},
            )
            if status_code not in (HTTPStatus.UNAUTHORIZED.value, HTTPStatus.FORBIDDEN.value):
                return response, status_code

        return response, status_code


    def authenticate(self) -> bool:
        """Authenticate and get a token."""
        if self._auth_lock.locked():
            # If an auth is already in progress
            # wait for it instead of starting another one
            with self._auth_lock:
                return self._is_authenticated

        with self._auth_lock:
            auth = {
                "username": self._username,
                "password": self._password,
                "rememberMe": True,
            }

            try:
                _response, status_code = self.call_uiprotect_api(UIProtectApi.LOGIN, json_object=auth)
            except requests.exceptions.RequestException as err:
                self._is_authenticated = False
                raise NvrError(f"Unable to connect to {self.base_url} for login") from err
            if status_code == 200:
                self._is_authenticated = True
                _LOGGER.debug("Authenticated successfully!")
            elif status_code in (HTTPStatus.UNAUTHORIZED.value, HTTPStatus.FORBIDDEN.value):
                self._is_authenticated = False
                raise NotAuthorized(f"Login to {self.base_url} rejected (status {status_code})")
            else:
                self._is_authenticated = False
                raise NvrError(f"Login to {self.base_url} failed (status {status_code})")

        return self._is_authenticated
            
    def load_automations(self) -> bool:
        """Load automations from the Unifi Protect API."""
        _LOGGER.debug("PyUIProtectAlarms: load_automations")

        with self._automations_lock:
            response, status = self.call_uiprotect_api(UIProtectApi.GET_GLOBAL_AUTOMATIONS)
            if status == 200 and isinstance(response, list) and response:
                if not all(
                    isinstance(rule, dict) and isinstance(rule.get("id"), str)
                    and isinstance(rule.get("title"), str)
                    for rule in response
                ):
                    raise NvrError("Invalid Global Automations rule list")
                self._update_automations(response, global_automation=True)
                return True
            if status not in (400, 401, 403, 404, 405, 501) and (status != 200 or response != []):
                raise NvrError(f"Unable to load Global Automations (status {status})")
            if status in (401, 403) and any(alarm.is_global for alarm in self._automations.values()):
                raise NvrError(f"Access to Global Automations was denied (status {status})")

            response, legacy_status = self.call_uiprotect_api(UIProtectApi.GET_AUTOMATIONS)
            if legacy_status != 200 or not isinstance(response, list):
                raise NvrError(
                    f"Unable to load automations (Global status {status}, Local status {legacy_status})"
                )
            self._update_automations(response)

        return True

    def _update_automations(self, response: list, *, global_automation: bool = False) -> None:
        """Apply a complete alarm list. Call with _automations_lock held."""
        if not response and self._automations:
            # Far more likely a Protect glitch than every alarm being deleted:
            # don't drop the alarms (and with them their switches)
            _LOGGER.warning(
                "UniFi Protect returned no alarms, keeping the %d known alarm(s)",
                len(self._automations),
            )
            return

        seen_ids : set[str] = set()
        for automation_details in response:
            automation_id : str = automation_details.get("id")
            seen_ids.add(automation_id)
            automation_obj : PyUIProtectAutomation = self._automations.get(automation_id) or None
            _LOGGER.debug("PyUIProtectAlarms: load_automations: automation_id=%s, automation_obj=%s", automation_id, automation_obj)
            if (automation_obj is None):
                automation_obj = PyUIProtectAutomation(
                    automation_details, self, global_automation=global_automation
                )

                if (self.automation_rule_prefix is None or automation_obj.name.startswith(self.automation_rule_prefix)):
                    self._automations[automation_obj.id] = automation_obj

            else:
                automation_obj.handle_server_update_base(automation_details)

        # The list is complete here: forget alarms that were deleted in Protect
        for automation_id in [a for a in list(self._automations) if a not in seen_ids]:
            _LOGGER.debug("PyUIProtectAlarms: load_automations: %s was removed", automation_id)
            del self._automations[automation_id]


    def load_users(self) -> bool:
        """Load list of users from the Unifi Protect API."""
        _LOGGER.debug("PyUIProtectAlarms: load_users")

        response, status_code = self.call_uiprotect_api(UIProtectApi.GET_USERS)
        if status_code != 200:  
            _LOGGER.warning("Unable to load users, status code: %s", status_code)
            return False

        if not isinstance(response, list):
            _LOGGER.warning("Users response is not a list: %s", type(response))
            return False

        self._users = response
        _LOGGER.info("Loaded %d users from UniFi Protect", len(self._users))
        return True

    def load_notifications(self, reuse_source: bool = False) -> bool:
        """Load notification settings, reusing alarm data when available."""
        with self._automations_lock:
            if reuse_source and self._notification_source == "automations":
                return self._update_notifications(self._extract_notifications_from_automations())

            if not self._users:
                self.load_users()

            response, status = self.call_uiprotect_api(UIProtectApi.GET_NOTIFICATIONS)
            if status == 200 and isinstance(response, list) and response:
                if not self._update_notifications(response):
                    return False
                self._notification_source = "dedicated"
                return True

            # A failed request cannot establish that the dedicated IDs are gone.
            if self._notification_source == "dedicated":
                return False

            _LOGGER.info("Notifications endpoint unavailable (status %s), using alarms", status)
            notifications = self._extract_notifications_from_automations()
            if not notifications or not self._update_notifications(notifications):
                return False

            self._notification_source = "automations"
            return True

    def _extract_notifications_from_automations(self) -> list[dict]:
        """Build notification data for each Local alarm with a notification action."""
        notifications = []
        for automation in self._automations.values():
            if automation.is_global or not automation.raw_details:
                continue

            actions = [
                action for action in automation.raw_details.get("actions", [])
                if action.get("type") == "SEND_NOTIFICATION"
            ]
            if not actions:
                continue

            channels = set()
            for action in actions:
                for receiver in action.get("metadata", {}).get("receivers", []):
                    receiver_channels = receiver.get("channels", [])
                    if isinstance(receiver_channels, list):
                        channels.update(channel for channel in receiver_channels if isinstance(channel, str))
            notifications.append({
                "id": automation.id,
                "name": automation.name,
                "type": automation.name,
                "channels": sorted(channels),
                "automation_id": automation.id,
            })
        return notifications

    def _update_notifications(self, details: list[dict]) -> bool:
        """Reconcile by the same ID used by notification objects and switches."""
        # Validate the whole snapshot before mutating objects held by live switches.
        details_by_id = {}
        for data in details:
            notification_id = data.get("id") if isinstance(data, dict) else None
            if not isinstance(notification_id, str) or not notification_id.strip():
                _LOGGER.warning("Ignoring notification snapshot with a missing or invalid ID")
                return False
            if notification_id in details_by_id:
                _LOGGER.warning("Ignoring notification snapshot with duplicate IDs")
                return False
            details_by_id[notification_id] = data

        notifications = {}
        for notification_id, data in details_by_id.items():
            notification = self._notifications.get(notification_id)
            if notification is None:
                notification = PyUIProtectNotification(data, self)
            else:
                notification.handle_server_update_base(data)
            notifications[notification_id] = notification
        self._notifications = notifications
        return True

    def _update_last_token_cookie(self, response: requests.Response) -> None:
        """Update the last token cookie."""

        csrf_token = response.headers.get("x-csrf-token")
        if (csrf_token is not None):
            self._last_csrf_token = csrf_token

        if token_cookie := response.cookies.get(self._cookiename):
            self._last_token_cookie = token_cookie
        # Always re-decode after a login so a stale expiry is never reused
        self._last_token_cookie_decode = None


    def is_authenticated(self) -> bool:
        """Check to see if we are already authenticated."""
        if self._is_authenticated is False:
            return False

        if self._last_token_cookie is None:
            return False

        # Lazy decode the token cookie
        if self._last_token_cookie and self._last_token_cookie_decode is None:
            self._last_token_cookie_decode = Helpers.decode_token_cookie(self._last_token_cookie)

        if ( self._last_token_cookie_decode is None
             or "exp" not in self._last_token_cookie_decode):
            return False

        token_expires_at = cast(int, self._last_token_cookie_decode["exp"])
        max_expire_time = time.time() + TOKEN_COOKIE_MAX_EXP_SECONDS

        # Format max_expire_time as a string for logging.  
        # Is there a better lazy way to do this?
        token_expires_at_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(token_expires_at))
        max_expire_time_str = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(max_expire_time))
        
        _LOGGER.debug("PyUIProtectAlarms:is_authenticated: Token valid until (%s)", token_expires_at_str)
        _LOGGER.debug("PyUIProtectAlarms:is_authenticated: Max expire time (%s)", max_expire_time_str)

        return token_expires_at >= max_expire_time
