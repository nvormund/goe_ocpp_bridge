"""Minimal diagnostic snapshot; no raw telemetry, identifiers or credentials."""
async def async_get_config_entry_diagnostics(hass, entry):
    data = entry.runtime_data.coordinator.data
    return {"read_only_preview": True, "api_version":data.api_version,"ocpp_connected":data.connected,
            "charger_connected":data.charger is not None,
            "meter_values_mode":entry.data.get("meter_values_mode","disabled")}
