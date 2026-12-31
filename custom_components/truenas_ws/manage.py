"""Actions that change TrueNAS settings: tasks, shares, datasets and users.

Nothing here deletes anything: there is no action to delete a task, a share,
a dataset, a pool or a user. Those stay in the TrueNAS web interface.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import TrueNASError
from .const import ATTR_CONFIG_ENTRY_ID, CONF_POOL_KEYS, DOMAIN, POOL_JOB_TIMEOUT
from .coordinator import TrueNASCoordinator, prop

_LOGGER = logging.getLogger(__name__)

SERVICE_TASK_UPDATE = "task_update"
SERVICE_SHARE_UPDATE = "share_update"
SERVICE_DATASET_LOCK = "dataset_lock"
SERVICE_DATASET_UNLOCK = "dataset_unlock"
SERVICE_DATASET_UPDATE = "dataset_update"
SERVICE_USER_CREATE = "user_create"
SERVICE_USER_UPDATE = "user_update"

# task type -> (coordinator data attribute, name keys, update method)
TASK_TYPES: dict[str, tuple[str, tuple[str, ...], str]] = {
    "replication": ("replications", ("name",), "replication.update"),
    "snapshot_task": ("snapshot_tasks", ("dataset",), "pool.snapshottask.update"),
    "cloudsync": ("cloudsyncs", ("description",), "cloudsync.update"),
}
CRON_FIELD = vol.All(vol.Coerce(str), vol.Match(r"^[0-9*/,\-a-z]+$"))
SCHEDULE = vol.Schema(
    {
        vol.Optional("minute"): CRON_FIELD,
        vol.Optional("hour"): CRON_FIELD,
        vol.Optional("dom"): CRON_FIELD,
        vol.Optional("month"): CRON_FIELD,
        vol.Optional("dow"): CRON_FIELD,
    }
)

_ENTRY = vol.Optional(ATTR_CONFIG_ENTRY_ID)

TASK_SCHEMA = vol.Schema(
    {
        vol.Required("type"): vol.In(list(TASK_TYPES)),
        vol.Required("name"): cv.string,
        vol.Optional("enabled"): cv.boolean,
        vol.Optional("schedule"): SCHEDULE,
        _ENTRY: cv.string,
    }
)
SHARE_SCHEMA = vol.Schema(
    {
        vol.Required("protocol"): vol.In(["smb", "nfs"]),
        vol.Required("name"): cv.string,
        vol.Optional("enabled"): cv.boolean,
        vol.Optional("readonly"): cv.boolean,
        vol.Optional("comment"): cv.string,
        _ENTRY: cv.string,
    }
)
DATASET_LOCK_SCHEMA = vol.Schema(
    {
        vol.Required("name"): cv.string,
        vol.Optional("force_unmount", default=False): cv.boolean,
        _ENTRY: cv.string,
    }
)
DATASET_UNLOCK_SCHEMA = vol.Schema({vol.Required("name"): cv.string, _ENTRY: cv.string})
DATASET_UPDATE_SCHEMA = vol.Schema(
    {
        vol.Required("name"): cv.string,
        vol.Optional("quota"): vol.All(vol.Coerce(int), vol.Range(min=0)),
        vol.Optional("refquota"): vol.All(vol.Coerce(int), vol.Range(min=0)),
        vol.Optional("comments"): cv.string,
        _ENTRY: cv.string,
    }
)
USERNAME = vol.All(cv.string, vol.Match(r"^[a-z_][a-z0-9_.-]{0,31}$"))
USER_CREATE_SCHEMA = vol.Schema(
    {
        vol.Required("username"): USERNAME,
        vol.Required("full_name"): cv.string,
        vol.Required("password"): vol.All(cv.string, vol.Length(min=8)),
        vol.Optional("groups", default=[]): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("smb", default=True): cv.boolean,
        _ENTRY: cv.string,
    }
)
USER_UPDATE_SCHEMA = vol.Schema(
    {
        vol.Required("username"): USERNAME,
        vol.Optional("full_name"): cv.string,
        vol.Optional("password"): vol.All(cv.string, vol.Length(min=8)),
        vol.Optional("groups"): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional("locked"): cv.boolean,
        vol.Optional("smb"): cv.boolean,
        _ENTRY: cv.string,
    }
)


def _changes(data: dict[str, Any], keys: dict[str, str]) -> dict[str, Any]:
    """Fields of the call that were given, renamed to their TrueNAS names."""
    return {api: data[key] for key, api in keys.items() if key in data}


async def _call(coordinator: TrueNASCoordinator, method: str, params: list) -> Any:
    try:
        return await coordinator.client.call_job(
            method, params, timeout=POOL_JOB_TIMEOUT
        )
    except (TrueNASError, TimeoutError) as err:
        raise HomeAssistantError(f"{method} failed: {err}") from err


def _find(
    items: dict[str, dict[str, Any]], name: str, keys: tuple[str, ...], what: str
) -> int:
    matches = [
        int(item_id)
        for item_id, item in items.items()
        if item_id == name or any(item.get(k) == name for k in keys)
    ]
    if not matches:
        raise ServiceValidationError(f"No {what} named '{name}' on the NAS")
    if len(matches) > 1:
        raise ServiceValidationError(
            f"Several {what}s are named '{name}': use the id instead"
        )
    return matches[0]


def register(
    hass: HomeAssistant, get_coordinator: Callable[[HomeAssistant, ServiceCall], Any]
) -> None:
    """Register the settings actions."""

    async def task_update(call: ServiceCall) -> ServiceResponse:
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        attr, keys, method = TASK_TYPES[call.data["type"]]
        task_id = _find(
            getattr(coordinator.data, attr), call.data["name"], keys, "task"
        )
        changes: dict[str, Any] = _changes(call.data, {"enabled": "enabled"})
        if "schedule" in call.data:
            current = getattr(coordinator.data, attr)[str(task_id)].get("schedule")
            changes["schedule"] = {**(current or {}), **call.data["schedule"]}
        if not changes:
            raise ServiceValidationError("Nothing to change: give enabled or schedule")
        result = await _call(coordinator, method, [task_id, changes])
        await coordinator.async_request_refresh()
        return {
            "id": task_id,
            "enabled": (result or {}).get("enabled"),
            "schedule": (result or {}).get("schedule"),
        }

    async def share_update(call: ServiceCall) -> ServiceResponse:
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        protocol = call.data["protocol"]
        name = call.data["name"]
        try:
            shares = await coordinator.client.call(f"sharing.{protocol}.query")
        except TrueNASError as err:
            raise HomeAssistantError(
                f"Cannot read the {protocol} shares: {err}"
            ) from err
        items = {str(s["id"]): s for s in shares or [] if "id" in s}
        share_id = _find(items, name, ("name", "path"), f"{protocol.upper()} share")
        readonly_key = "ro" if protocol == "nfs" else "readonly"
        changes = _changes(
            call.data,
            {"enabled": "enabled", "readonly": readonly_key, "comment": "comment"},
        )
        if not changes:
            raise ServiceValidationError(
                "Nothing to change: give enabled, readonly or comment"
            )
        result = await _call(
            coordinator, f"sharing.{protocol}.update", [share_id, changes]
        )
        await coordinator.async_request_refresh()
        return {
            "id": share_id,
            "enabled": (result or {}).get("enabled"),
            "readonly": (result or {}).get(readonly_key),
        }

    async def _dataset(coordinator: TrueNASCoordinator, name: str) -> dict[str, Any]:
        try:
            found = await coordinator.client.call(
                "pool.dataset.query", [[["id", "=", name]], {"extra": {"flat": True}}]
            )
        except TrueNASError as err:
            raise HomeAssistantError(f"Cannot read dataset '{name}': {err}") from err
        if not found:
            raise ServiceValidationError(f"No dataset named '{name}' on the NAS")
        return found[0]

    async def dataset_lock(call: ServiceCall) -> ServiceResponse:
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        ds = await _dataset(coordinator, call.data["name"])
        if not ds.get("encrypted") or ds.get("encryption_root") != ds["id"]:
            raise ServiceValidationError(
                f"'{ds['id']}' is not an encryption root: lock "
                f"'{ds.get('encryption_root') or 'an encrypted dataset'}' instead"
            )
        if str(prop(ds.get("key_format"))).upper() != "PASSPHRASE":
            # TrueNAS only locks passphrase datasets; a key-encrypted one is
            # locked by exporting its pool.
            raise ServiceValidationError(
                f"'{ds['id']}' uses a key, not a passphrase: TrueNAS cannot lock "
                "it on its own (export the pool instead)"
            )
        await _call(
            coordinator,
            "pool.dataset.lock",
            [ds["id"], {"force_umount": call.data["force_unmount"]}],
        )
        await coordinator.async_request_refresh()
        return {"locked": True}

    async def dataset_unlock(call: ServiceCall) -> ServiceResponse:
        """Unlock a key-encrypted dataset with the key Home Assistant kept."""
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        ds = await _dataset(coordinator, call.data["name"])
        root = ds.get("encryption_root") or ds["id"]
        if not ds.get("locked"):
            return {"unlocked": True, "already_unlocked": True}
        pool = root.split("/", 1)[0]
        saved = (coordinator.config_entry.data.get(CONF_POOL_KEYS) or {}).get(
            pool
        ) or {}
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(saved.get(root) or "")):
            raise ServiceValidationError(
                f"Home Assistant has no usable saved key for '{root}': unlock it in TrueNAS "
                "(the key is saved when its pool is exported with pool_export)"
            )
        result = await _call(
            coordinator,
            "pool.dataset.unlock",
            [
                root,
                {
                    "key_file": False,
                    "recursive": True,
                    "datasets": [{"name": root, "key": saved[root]}],
                },
            ],
        )
        failed = (result or {}).get("failed") or {}
        await coordinator.async_request_refresh()
        if failed:
            raise HomeAssistantError(
                f"TrueNAS refused the saved key of '{root}': "
                f"{(failed.get(root) or {}).get('error', 'unknown error')}"
            )
        return {"unlocked": True, "already_unlocked": False}

    async def dataset_update(call: ServiceCall) -> ServiceResponse:
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        ds = await _dataset(coordinator, call.data["name"])
        changes = _changes(
            call.data,
            {"quota": "quota", "refquota": "refquota", "comments": "comments"},
        )
        if not changes:
            raise ServiceValidationError(
                "Nothing to change: give quota, refquota or comments"
            )
        result = await _call(coordinator, "pool.dataset.update", [ds["id"], changes])
        await coordinator.async_request_refresh()
        return {
            "id": ds["id"],
            "quota": prop((result or {}).get("quota")),
            "refquota": prop((result or {}).get("refquota")),
        }

    async def _group_ids(
        coordinator: TrueNASCoordinator, names: list[str]
    ) -> list[int]:
        if not names:
            return []
        try:
            groups = await coordinator.client.call(
                "group.query", [[["group", "in", names]]]
            )
        except TrueNASError as err:
            raise HomeAssistantError(f"Cannot read the groups: {err}") from err
        by_name = {g["group"]: g["id"] for g in groups or []}
        missing = [n for n in names if n not in by_name]
        if missing:
            raise ServiceValidationError(f"Unknown group(s): {', '.join(missing)}")
        return [by_name[n] for n in names]

    async def _user(coordinator: TrueNASCoordinator, username: str) -> dict[str, Any]:
        try:
            found = await coordinator.client.call(
                "user.query", [[["username", "=", username]]]
            )
        except TrueNASError as err:
            raise HomeAssistantError(f"Cannot read user '{username}': {err}") from err
        if not found:
            raise ServiceValidationError(f"No user named '{username}' on the NAS")
        return found[0]

    async def user_create(call: ServiceCall) -> ServiceResponse:
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        payload = {
            "username": call.data["username"],
            "full_name": call.data["full_name"],
            "password": call.data["password"],
            "group_create": True,
            "groups": await _group_ids(coordinator, call.data["groups"]),
            "smb": call.data["smb"],
        }
        result = await _call(coordinator, "user.create", [payload])
        user_id = result if isinstance(result, int) else (result or {}).get("id")
        return {"id": user_id, "username": call.data["username"]}

    async def user_update(call: ServiceCall) -> ServiceResponse:
        coordinator: TrueNASCoordinator = get_coordinator(hass, call)
        user = await _user(coordinator, call.data["username"])
        if user.get("builtin") or user.get("uid") == 0:
            raise ServiceValidationError(
                f"'{user['username']}' is a built-in account: change it in TrueNAS"
            )
        changes = _changes(
            call.data,
            {
                "full_name": "full_name",
                "password": "password",
                "locked": "locked",
                "smb": "smb",
            },
        )
        if "groups" in call.data:
            changes["groups"] = await _group_ids(coordinator, call.data["groups"])
        if not changes:
            raise ServiceValidationError("Nothing to change")
        await _call(coordinator, "user.update", [user["id"], changes])
        return {"id": user["id"], "username": user["username"]}

    def gated(handler: Callable) -> Callable:
        async def run(call: ServiceCall) -> ServiceResponse:
            get_coordinator(hass, call).settings_gate.check()
            return await handler(call)

        return run

    for service, handler, schema in (
        (SERVICE_TASK_UPDATE, task_update, TASK_SCHEMA),
        (SERVICE_SHARE_UPDATE, share_update, SHARE_SCHEMA),
        (SERVICE_DATASET_LOCK, dataset_lock, DATASET_LOCK_SCHEMA),
        (SERVICE_DATASET_UNLOCK, dataset_unlock, DATASET_UNLOCK_SCHEMA),
        (SERVICE_DATASET_UPDATE, dataset_update, DATASET_UPDATE_SCHEMA),
        (SERVICE_USER_CREATE, user_create, USER_CREATE_SCHEMA),
        (SERVICE_USER_UPDATE, user_update, USER_UPDATE_SCHEMA),
    ):
        hass.services.async_register(
            DOMAIN,
            service,
            gated(handler),
            schema,
            supports_response=SupportsResponse.OPTIONAL,
        )
