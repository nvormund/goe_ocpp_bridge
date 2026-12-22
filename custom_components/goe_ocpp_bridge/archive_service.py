"""Authenticated, read-only archive access."""
import voluptuous as vol
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.service import async_register_admin_service
from .const import DOMAIN


def register(hass):
    async def query(call):
        filters = dict(call.data)
        entry_id = filters.pop("entry_id", None)
        if filters.pop("list_entries", False):
            return {"entries": [{"id":e.entry_id, "title":e.title}
                                for e in hass.config_entries.async_entries(DOMAIN)
                                if e.state.value == "loaded"]}
        entries = [e for e in hass.config_entries.async_entries(DOMAIN)
                   if (entry_id is None or e.entry_id == entry_id) and e.state.value == "loaded"]
        if len(entries) != 1:
            raise ServiceValidationError("Select exactly one loaded go-e OCPP Bridge entry")
        try:
            return await entries[0].runtime_data.bridge.store.read(**filters)
        except (ValueError, OverflowError) as exc:
            raise ServiceValidationError("Use ISO 8601 timestamps with Z or UTC offset and valid IDs") from exc

    async_register_admin_service(hass, DOMAIN, "get_archive", query, schema=vol.Schema({
        vol.Optional("list_entries"):bool,
        vol.Optional("overview"):bool,
        vol.Optional("entry_id"):str,
        vol.Optional("start"):str,
        vol.Optional("end"):str,
        vol.Optional("action"):str,
        vol.Optional("transaction_id"):vol.Coerce(int),
        vol.Optional("before_id"):vol.All(vol.Coerce(int),vol.Range(min=1)),
        vol.Optional("limit",default=100):vol.All(vol.Coerce(int),vol.Range(min=1,max=500)),
    }), supports_response=SupportsResponse.ONLY)
