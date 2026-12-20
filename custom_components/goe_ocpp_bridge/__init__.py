"""Native, read-only go-e OCPP Bridge preview."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from .bridge.config import AppConfig, GoeConfig, OcppConfig, BridgeConfig
from .bridge.runtime import BridgeRuntime, RuntimeSnapshot
from .const import DOMAIN, DEFAULTS, PLATFORMS
from .storage import HAStateStore

LOGGER = logging.getLogger(__name__)

@dataclass
class EntryRuntime:
    coordinator: DataUpdateCoordinator
    task: asyncio.Task | None = None

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = {**DEFAULTS, **entry.data}
    config = AppConfig(
        GoeConfig(data["host"],data["api_version"],data["timeout"]),
        OcppConfig(data["backend_url"],data["charge_point_id"],data["connector_id"],data["basic_auth_user"],data["basic_auth_password"]),
        BridgeConfig(meter_interval_seconds=data["poll_interval"],meter_values_mode=data["meter_values_mode"],
                     meter_values_energy_only=data["meter_values_energy_only"],meter_values_integer_wh=data["meter_values_integer_wh"]),
    )
    coordinator = DataUpdateCoordinator(hass, LOGGER, name=DOMAIN, config_entry=entry)
    coordinator.async_set_updated_data(RuntimeSnapshot())
    runtime = BridgeRuntime(config, async_get_clientsession(hass), HAStateStore(hass,entry.entry_id), coordinator.async_set_updated_data)
    entry.runtime_data = EntryRuntime(coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.runtime_data.task = entry.async_create_background_task(hass,runtime.run(),f"{DOMAIN}-{entry.entry_id}")
    return True

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    task = entry.runtime_data.task
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    return True

async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await HAStateStore(hass, entry.entry_id).remove()
