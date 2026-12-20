"""Host-independent task manager with independent HTTP polling."""
import asyncio
import logging
from dataclasses import dataclass
from .models import ChargerSnapshot
from .probe import probe
from .ocpp_bridge import run_bridge
from .diagnostics import log_failure

LOGGER = logging.getLogger(__name__)

@dataclass(frozen=True)
class RuntimeSnapshot:
    charger: ChargerSnapshot | None = None
    api_version: str | None = None
    connected: bool = False

class BridgeRuntime:
    def __init__(self, config, session, store, publish):
        self.config = config
        self.session = session
        self.store = store
        self.publish = publish
        self.snapshot = RuntimeSnapshot()

    def _set(self, **changes):
        from dataclasses import replace
        self.snapshot = replace(self.snapshot, **changes)
        self.publish(self.snapshot)

    async def get_snapshot(self):
        if self.snapshot.charger is None:
            raise ConnectionError("Wallbox unavailable")
        return self.snapshot.charger

    async def _poll(self):
        client = None
        while True:
            try:
                if client is None:
                    version, client, snap = await probe(self.config.goe, self.session)
                else:
                    version = self.snapshot.api_version
                    snap = await client.get_snapshot()
                self._set(charger=snap, api_version=version)
            except asyncio.CancelledError:
                raise
            except Exception:
                if self.snapshot.charger is not None:
                    LOGGER.warning("Wallbox unavailable")
                self._set(charger=None)
                client = None
            await asyncio.sleep(self.config.bridge.meter_interval_seconds)

    async def _ocpp(self):
        while True:
            try:
                await run_bridge(self.config, self, self.store,
                                 lambda connected: self._set(connected=connected))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log_failure(LOGGER, "OCPP session ended; retrying", exc, level=logging.WARNING)
            await asyncio.sleep(self.config.bridge.reconnect_interval_seconds)

    async def run(self):
        # Both child tasks are joined on failure, reload or shutdown.
        tasks = [asyncio.create_task(self._poll(), name="goe-poll"),
                 asyncio.create_task(self._ocpp(), name="goe-ocpp")]
        try:
            await asyncio.gather(*tasks)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._set(charger=None, connected=False)
