"""HA-managed transaction journal and separate bounded diagnostic archive."""
from dataclasses import asdict
from datetime import datetime, timezone
from homeassistant.helpers.storage import Store
from .const import DOMAIN
from .bridge.state import BridgeState


class HAStateStore:
    def __init__(self, hass, entry_id):
        key = f"{DOMAIN}.{entry_id}"
        self._store = Store(hass, 1, key, atomic_writes=True)
        self.archive = Store(hass, 1, key + ".archive")
        self.records = []
        self.state = None
        self.last = None

    async def load(self):
        if self.state is None:
            self.last = await self._store.async_load() or {}
            self.state = BridgeState(**self.last)
            self.records = (await self.archive.async_load() or [])[-300:]
        return self.state

    def record(self, direction, action, payload):
        self.records.append(dict(time=datetime.now(timezone.utc).isoformat(),
                                 direction=direction, action=action, data=payload))
        self.records = self.records[-300:]
        self.archive.async_delay_save(lambda: list(self.records), 15)

    async def save(self, state):
        data = asdict(state)
        if self.last != data:
            await self._store.async_save(data)
            self.last = data

    async def flush(self):
        await self.archive.async_save(self.records)

    async def remove(self):
        await self._store.async_remove()
        await self.archive.async_remove()
