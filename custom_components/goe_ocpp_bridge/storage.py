"""HA-managed storage; preview never imports or creates active transactions."""
from homeassistant.helpers.storage import Store
from .const import DOMAIN
from .bridge.state import BridgeState

class HAStateStore:
    def __init__(self, hass, entry_id):
        self._store = Store(hass, 1, f"{DOMAIN}.{entry_id}")
        self._state = BridgeState()
        self._last_saved = None

    async def load(self):
        data = await self._store.async_load() or {}
        self._last_saved = data
        self._state = BridgeState(last_status=data.get("last_status"),last_meter_wh=data.get("last_meter_wh"))
        return self._state

    async def save(self, state):
        data = {"last_status":state.last_status,"last_meter_wh":state.last_meter_wh}
        if data != self._last_saved:
            await self._store.async_save(data)
            self._last_saved = data

    async def remove(self):
        await self._store.async_remove()
