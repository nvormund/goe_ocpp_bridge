"""HA-managed transaction journal and separate bounded diagnostic archive."""
import asyncio
import logging
import time
from .bridge.archive import Archive
from dataclasses import asdict
from datetime import datetime, timezone
from homeassistant.helpers.storage import Store
from .const import DOMAIN
from .bridge.state import BridgeState

LOGGER = logging.getLogger(__name__)
MAX_BUFFER = 2000


class HAStateStore:
    def __init__(self, hass, entry_id):
        key = f"{DOMAIN}.{entry_id}"
        self._store = Store(hass, 1, key, atomic_writes=True)
        self.archive = Store(hass, 1, key + ".archive")
        self.hass = hass
        self.db = Archive(hass.config.path(key + ".sqlite3"))
        self.lock = asyncio.Lock()
        self.buffer = []
        self.dropped = 0
        self.last_flush = time.monotonic()
        self.state = None
        self.last = None

    async def load(self):
        if self.state is None:
            self.last = await self._store.async_load() or {}
            self.state = BridgeState(**self.last)
            legacy = await self.archive.async_load()
            await self.hass.async_add_executor_job(self.db.initialize, legacy or [])
            if legacy is not None:
                await self.archive.async_remove()
        return self.state

    def record(self, direction, action, payload, pair=None):
        if len(self.buffer) >= MAX_BUFFER:
            self.dropped += 1
            return
        self.buffer.append(dict(time=datetime.now(timezone.utc).isoformat(), pair=pair,
                                direction=direction, action=action, data=payload))

    async def tick(self, now):
        if self.buffer or time.monotonic()-self.last_flush >= 60:
            await self.flush()

    async def read(self, **filters):
        from functools import partial
        async with self.lock:
            if self.buffer:
                await self._write()
            return await self.hass.async_add_executor_job(partial(self.db.query, **filters))

    async def save(self, state):
        data = asdict(state)
        if self.last != data:
            await self._store.async_save(data)
            self.last = data

    async def flush(self):
        """Write buffered records. Archive failures never block control or unload."""
        async with self.lock:
            try:
                await self._write()
            except Exception as exc:
                LOGGER.error("OCPP archive could not be written: %s", type(exc).__name__)

    async def _write(self):
        rows = list(self.buffer)
        await self.hass.async_add_executor_job(self.db.write, rows)
        del self.buffer[:len(rows)]
        self.last_flush = time.monotonic()
        if self.dropped:
            LOGGER.warning("OCPP archive buffer full; dropped %s records", self.dropped)
            self.dropped = 0

    async def remove(self):
        await self._store.async_remove()
        await self.archive.async_remove()
        await self.hass.async_add_executor_job(self.db.remove)
