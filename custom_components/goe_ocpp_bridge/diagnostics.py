"""Redacted OCPP history for the authenticated diagnostics download."""
async def async_get_config_entry_diagnostics(hass, entry):
    data = entry.runtime_data.coordinator.data
    bridge = entry.runtime_data.bridge
    page = await bridge.store.read(limit=300)
    records = page.pop("records")
    cfg = bridge.config.bridge
    return {"test_mode":cfg.read_only, "api_version":data.api_version,
            "ocpp_connected":data.connected, "charger_connected":data.charger is not None,
            "meter_values_mode":cfg.meter_values_mode,
            "allow_remote_start":cfg.allow_remote_start, "allow_remote_stop":cfg.allow_remote_stop,
            "transaction_id":bridge.store.state.active_transaction_id,
            "pending":bridge.store.state.pending, "archive_info":page, "archive":records[::-1]}
