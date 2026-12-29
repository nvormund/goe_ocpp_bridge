"""Native go-e OCPP bridge."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers.event import async_track_time_interval
from .archive_service import register
from . import panel
import logging
from dataclasses import dataclass
from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers import config_validation as cv
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from .bridge.config import AppConfig, GoeConfig, OcppConfig, BridgeConfig
from .bridge.runtime import BridgeRuntime, RuntimeSnapshot
from .const import DOMAIN, DEFAULTS, PLATFORMS
from .storage import HAStateStore

LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

async def async_setup(hass, config):
    register(hass)
    await panel.setup_panel(hass)
    return True


@dataclass
class EntryRuntime:
    coordinator: DataUpdateCoordinator
    bridge: BridgeRuntime
    task: asyncio.Task | None = None

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = {**DEFAULTS, **entry.data, **entry.options}
    test = data["test_mode"]
    config = AppConfig(
        GoeConfig(data["host"],data["api_version"],data["timeout"]),
        OcppConfig(data["backend_url"],data["charge_point_id"],data["connector_id"],data["basic_auth_user"],data["basic_auth_password"]),
        BridgeConfig(read_only=test, dry_run=test,
                     allow_remote_start=not test and data["allow_remote_start"],
                     allow_remote_stop=not test and data["allow_remote_stop"],
                     meter_interval_seconds=data["poll_interval"],meter_values_mode=data["meter_values_mode"],
                     meter_values_energy_only=data["meter_values_energy_only"],meter_values_integer_wh=data["meter_values_integer_wh"]),
    )
    coordinator = DataUpdateCoordinator(hass, LOGGER, name=DOMAIN, config_entry=entry)
    coordinator.async_set_updated_data(RuntimeSnapshot())
    runtime = BridgeRuntime(config, async_get_clientsession(hass), HAStateStore(hass,entry.entry_id), coordinator.async_set_updated_data,
                            on_auth_failed=lambda: entry.async_start_reauth(hass))
    await runtime.store.load()
    async def shutdown(event):
        task = entry.runtime_data.task
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await runtime.store.flush()

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, shutdown))
    entry.async_on_unload(async_track_time_interval(hass, runtime.store.tick, timedelta(seconds=10)))
    entry.runtime_data = EntryRuntime(coordinator, runtime)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await panel.add_entry(hass, entry)
    entry.runtime_data.task = entry.async_create_background_task(hass,runtime.run(),f"{DOMAIN}-{entry.entry_id}")
    return True

async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    task = entry.runtime_data.task
    if task:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)
    await entry.runtime_data.bridge.store.flush()
    panel.remove_entry(hass, entry)
    return True

async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await HAStateStore(hass, entry.entry_id).remove()
