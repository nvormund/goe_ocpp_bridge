"""UI setup; no OCPP connection or actuation during configuration."""
from urllib.parse import urlsplit
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from .const import DOMAIN, DEFAULTS
from .bridge.config import GoeConfig
from .bridge.goe_client import normalize_host
from .bridge.probe import probe

def validate_urls(host, backend, username, password):
    h = urlsplit(normalize_host(host))
    b = urlsplit(backend.strip())
    if (h.scheme not in ("http", "https") or not h.hostname or
            h.username or h.password or h.path not in ("", "/") or h.query or h.fragment):
        raise ValueError("Invalid host")
    if (b.scheme not in ("ws", "wss") or not b.hostname or b.username or b.password or b.fragment):
        raise ValueError("Invalid backend URL")
    # Accessing port also validates that a supplied port is well-formed.
    _ = h.port, b.port
    if (username or password) and (b.scheme != "wss" or not username):
        raise ValueError("Basic authentication requires wss and a username")
    return normalize_host(host), backend.strip()

def schema(values):
    return vol.Schema({
        vol.Required("host", default=values.get("host", "")): str,
        vol.Required("api_version", default=values["api_version"]): vol.In(["auto","v1","v2"]),
        vol.Required("backend_url", default=values.get("backend_url", "wss://")): str,
        vol.Required("charge_point_id", default=values.get("charge_point_id", "")): vol.All(str, vol.Length(min=1, max=128)),
        vol.Required("connector_id", default=values["connector_id"]): vol.All(vol.Coerce(int), vol.Range(min=1,max=255)),
        vol.Optional("basic_auth_user", default=values["basic_auth_user"]): str,
        vol.Optional("basic_auth_password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        vol.Required("poll_interval", default=values["poll_interval"]): vol.All(vol.Coerce(int), vol.Range(min=5,max=3600)),
        vol.Required("timeout", default=values["timeout"]): vol.All(vol.Coerce(int), vol.Range(min=1,max=60)),
        vol.Required("meter_values_mode", default=values["meter_values_mode"]): vol.In(["disabled","always","transaction_only"]),
        vol.Required("meter_values_energy_only", default=values["meter_values_energy_only"]): bool,
        vol.Required("meter_values_integer_wh", default=values["meter_values_integer_wh"]): bool,
        vol.Required("allow_remote_start", default=values["allow_remote_start"]): bool,
        vol.Required("allow_remote_stop", default=values["allow_remote_stop"]): bool,
    })

class GoeOcppConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        values = {**DEFAULTS, **(user_input or {})}
        if user_input is not None:
            try:
                host, backend = validate_urls(values["host"],values["backend_url"],values["basic_auth_user"],values["basic_auth_password"])
                values["host"], values["backend_url"] = host, backend
                values["charge_point_id"] = values["charge_point_id"].strip()
                if not values["charge_point_id"]:
                    raise ValueError("Empty charge point ID")
            except ValueError:
                errors["base"] = "invalid_config"
            else:
                try:
                    await probe(GoeConfig(host,values["api_version"],values["timeout"]),async_get_clientsession(self.hass))
                except ConnectionError:
                    errors["base"] = "cannot_connect"
                else:
                    for entry in self._async_current_entries():
                        if entry.data.get("host") == host or (
                            entry.data.get("backend_url"),entry.data.get("charge_point_id")
                        ) == (backend,values["charge_point_id"]):
                            return self.async_abort(reason="already_configured")
                    await self.async_set_unique_id(host)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title="go-e OCPP Bridge (" + values["charge_point_id"] + ")",data=values)
        return self.async_show_form(step_id="user",data_schema=schema(values),errors=errors)

    async def async_step_reauth(self, entry_data):
        """The backend rejected the stored credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        # Only the credentials change, so test mode and an open transaction are kept.
        entry = self._get_reauth_entry()
        old_user = entry.data.get("basic_auth_user", "")
        errors = {}
        user = old_user
        if user_input is not None:
            user = user_input.get("basic_auth_user", "")
            password = user_input.get("basic_auth_password", "") if user else ""
            try:
                if user and not password:
                    if user != old_user:
                        raise ValueError("Reenter password for new user")
                    password = entry.data.get("basic_auth_password", "")
                validate_urls(entry.data["host"], entry.data["backend_url"], user, password)
            except ValueError:
                errors["base"] = "invalid_config"
            else:
                return self.async_update_reload_and_abort(entry, data_updates={
                    "basic_auth_user": user, "basic_auth_password": password})
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({
            vol.Optional("basic_auth_user", description={"suggested_value": user}): str,
            vol.Optional("basic_auth_password"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        }), description_placeholders={"charge_point_id": entry.data["charge_point_id"]}, errors=errors)

    async def async_step_reconfigure(self, user_input=None):
        entry = self._get_reconfigure_entry()
        runtime = getattr(entry, "runtime_data", None)
        if runtime is None:
            return self.async_abort(reason="busy")
        bridge = runtime.bridge
        state = bridge.store.state
        if state.pending == "start_unconfirmed":
            if bridge.busy or bridge.blocked:
                return self.async_abort(reason="busy")
            if user_input and user_input.get("confirmed_closed"):
                bridge.blocked = True
                try:
                    state.pending = None
                    await bridge.store.save(state)
                except BaseException:
                    state.pending = "start_unconfirmed"
                    bridge.blocked = False
                    raise
                return self.async_update_reload_and_abort(entry,options={"test_mode":True})
            return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema({
                vol.Required("confirmed_closed",default=False):bool}))
        values = {**DEFAULTS, **entry.data, **(user_input or {})}
        errors = {}
        if user_input is not None:
            try:
                if not values["basic_auth_user"]:
                    values["basic_auth_password"] = ""
                elif not user_input.get("basic_auth_password"):
                    if any(values[k] != entry.data.get(k) for k in ("backend_url","basic_auth_user")):
                        raise ValueError("Reenter password for new endpoint")
                    values["basic_auth_password"] = entry.data.get("basic_auth_password","")
                host, backend = validate_urls(values["host"],values["backend_url"],
                                              values["basic_auth_user"],values["basic_auth_password"])
                values["host"], values["backend_url"] = host, backend
                cp = values["charge_point_id"] = values["charge_point_id"].strip()
                if not cp:
                    raise ValueError("Empty ID")
                for other in self._async_current_entries():
                    if other.entry_id != entry.entry_id and (
                        other.data.get("host") == host or
                        (other.data.get("backend_url"), other.data.get("charge_point_id")) == (backend, cp)):
                        return self.async_abort(reason="already_configured")
                await probe(GoeConfig(host,values["api_version"],values["timeout"]),
                            async_get_clientsession(self.hass))
            except ValueError:
                errors["base"] = "invalid_config"
            except ConnectionError:
                errors["base"] = "cannot_connect"
            else:
                if getattr(entry, "runtime_data", None) is not runtime:
                    return self.async_abort(reason="busy")
                bridge = entry.runtime_data.bridge
                state = bridge.store.state
                if bridge.busy or bridge.blocked or state.active_transaction_id is not None or state.pending:
                    return self.async_abort(reason="busy")
                bridge.blocked = True
                values["test_mode"] = True
                return self.async_update_reload_and_abort(entry, data=values,
                    options={"test_mode":True}, unique_id=host, title=f"go-e OCPP Bridge ({cp})")
        return self.async_show_form(step_id="reconfigure", data_schema=schema(values),errors=errors)
