"""Code-protected gate for the actions that change TrueNAS settings.

The code is chosen by the user in the integration options and only its salted
hash is stored. While the gate is closed, settings actions (and reboot or
shutdown) are refused whoever calls them. Entering the code on the lock
entity opens the gate for a few minutes; it closes again on its own and at
every restart. Repeated wrong codes block new attempts for a while.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import hashlib
import hmac
import secrets
from typing import Any

from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from .const import (
    CONF_SETTINGS_CODE_HASH,
    CONF_SETTINGS_CODE_SALT,
    SETTINGS_LOCKOUT_MINUTES,
    SETTINGS_MAX_FAILURES,
    SETTINGS_UNLOCK_MINUTES,
)

_ITERATIONS = 200_000


def hash_code(code: str, salt: str | None = None) -> tuple[str, str]:
    """Return (hash, salt) for a code; a new random salt unless one is given."""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", code.encode(), bytes.fromhex(salt), _ITERATIONS
    ).hex()
    return digest, salt


class SettingsGate:
    """Open/closed state of the settings actions for one TrueNAS entry."""

    def __init__(self, options: dict[str, Any]) -> None:
        self._hash: str | None = options.get(CONF_SETTINGS_CODE_HASH)
        self._salt: str | None = options.get(CONF_SETTINGS_CODE_SALT)
        self.open_until: datetime | None = None
        self._failures = 0
        self._blocked_until: datetime | None = None
        self._listeners: list[Callable[[], None]] = []

    @property
    def configured(self) -> bool:
        return bool(self._hash and self._salt)

    @property
    def is_open(self) -> bool:
        if not self.configured:
            return True  # no code chosen: the gate is not in use
        return self.open_until is not None and dt_util.utcnow() < self.open_until

    @property
    def blocked_until(self) -> datetime | None:
        if self._blocked_until and dt_util.utcnow() >= self._blocked_until:
            self._blocked_until = None
            self._failures = 0
        return self._blocked_until

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def open(self, code: str | None) -> None:
        """Open the gate for a few minutes if the code is right."""
        if not self.configured:
            return
        if self.blocked_until is not None:
            raise ServiceValidationError(
                "Too many wrong codes: try again after "
                f"{dt_util.as_local(self._blocked_until):%H:%M}"
            )
        expected = self._hash or ""
        given, _ = hash_code(code or "", self._salt)
        if not hmac.compare_digest(given, expected):
            self._failures += 1
            if self._failures >= SETTINGS_MAX_FAILURES:
                self._blocked_until = dt_util.utcnow() + timedelta(
                    minutes=SETTINGS_LOCKOUT_MINUTES
                )
            raise ServiceValidationError("Wrong code")
        self._failures = 0
        self.open_until = dt_util.utcnow() + timedelta(minutes=SETTINGS_UNLOCK_MINUTES)
        self._notify()

    def close(self) -> None:
        self.open_until = None
        self._notify()

    def check(self) -> None:
        """Raise unless settings actions are allowed right now."""
        if not self.is_open:
            raise ServiceValidationError(
                "TrueNAS settings are locked: unlock the 'TrueNAS settings lock' "
                "entity with your code first (it locks again after "
                f"{SETTINGS_UNLOCK_MINUTES} minutes)"
            )
