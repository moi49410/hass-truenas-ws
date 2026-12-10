"""Lock entity guarding the actions that change TrueNAS settings."""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time

from .const import DEV_SYSTEM
from .coordinator import TrueNASConfigEntry, TrueNASCoordinator
from .entity import TrueNASEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrueNASConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the settings lock when a code is configured."""
    coordinator = entry.runtime_data
    if coordinator.settings_gate.configured:
        async_add_entities([TrueNASSettingsLock(coordinator)])


class TrueNASSettingsLock(TrueNASEntity, LockEntity):
    """Locked: settings actions, reboot and shutdown are refused."""

    _attr_icon = "mdi:shield-lock"
    _attr_code_format = r"^.+$"

    def __init__(self, coordinator: TrueNASCoordinator) -> None:
        super().__init__(
            coordinator, "lock", DEV_SYSTEM, "settings lock", "settings_lock"
        )
        self._gate = coordinator.settings_gate
        self._unsub_timer = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._gate.add_listener(self._gate_changed))
        self.async_on_remove(self._cancel_timer)

    @callback
    def _cancel_timer(self) -> None:
        if self._unsub_timer:
            self._unsub_timer()
            self._unsub_timer = None

    @callback
    def _gate_changed(self) -> None:
        self._cancel_timer()
        if self._gate.open_until is not None:
            self._unsub_timer = async_track_point_in_utc_time(
                self.hass, self._relock, self._gate.open_until
            )
        self.async_write_ha_state()

    @callback
    def _relock(self, _now: Any) -> None:
        self._unsub_timer = None
        self._gate.close()

    @property
    def available(self) -> bool:
        return True  # usable even while the NAS is unreachable

    @property
    def is_locked(self) -> bool:
        return not self._gate.is_open

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        until = self._gate.open_until if self._gate.is_open else None
        blocked = self._gate.blocked_until
        return {
            "Unlocked until": until.isoformat() if until else None,
            "Blocked until": blocked.isoformat() if blocked else None,
        }

    async def async_unlock(self, **kwargs: Any) -> None:
        self._gate.open(kwargs.get("code"))

    async def async_lock(self, **kwargs: Any) -> None:
        self._gate.close()
