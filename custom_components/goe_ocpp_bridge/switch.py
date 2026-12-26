"""Per-entry test mode. Changes restart only this bridge."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from .entity import BridgeEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([TestSwitch(entry, "test_mode")])


class TestSwitch(BridgeEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:flask-outline"

    def __init__(self, entry, key):
        super().__init__(entry, key)
        self.entry = entry

    @property
    def is_on(self):
        return self.entry.runtime_data.bridge.config.bridge.read_only

    async def async_turn_on(self, **kwargs):
        await self.change(True)

    async def async_turn_off(self, **kwargs):
        await self.change(False)

    async def _require_admin(self):
        """Match the reconfigure flow: users who are not admins cannot go live."""
        context = self._context
        if context is None or context.user_id is None:
            return  # Automations and internal calls carry no user.
        user = await self.hass.auth.async_get_user(context.user_id)
        if user is None or not user.is_admin:
            raise Unauthorized(context=context, entity_id=self.entity_id)

    async def change(self, test):
        await self._require_admin()
        entry = self.entry
        bridge = entry.runtime_data.bridge
        state = bridge.store.state
        if test == self.is_on:
            return
        if bridge.busy or bridge.blocked or state.active_transaction_id is not None or state.pending:
            raise HomeAssistantError("Finish or reconcile the OCPP transaction first")
        if not test and not entry.data["backend_url"].lower().startswith("wss://"):
            raise HomeAssistantError("Configure a secure wss:// backend before live operation")
        bridge.blocked = True
        manager = self.hass.config_entries
        manager.async_update_entry(entry, options={**entry.options, "test_mode":test})
        manager.async_schedule_reload(entry.entry_id)
