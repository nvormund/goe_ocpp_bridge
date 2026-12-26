"""Host-independent task manager with independent HTTP polling."""
import asyncio
import logging
from dataclasses import dataclass
from .models import ChargerSnapshot
from .probe import probe
from .ocpp_bridge import run_bridge
from .diagnostics import log_failure
from .state import BridgeState
from .transaction import disconnected, freeze_stop, must_disable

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
        self.lock = asyncio.Lock()
        self.blocked = False
        self.busy = False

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
                async with self.lock:
                    if client is None:
                        version, client, snap = await probe(self.config.goe, self.session)
                    else:
                        version = self.snapshot.api_version
                        snap = await client.get_snapshot()
                    self._set(charger=snap, api_version=version)
                    await self._enforce_stop(snap)
            except asyncio.CancelledError:
                raise
            except Exception:
                if self.snapshot.charger is not None:
                    LOGGER.warning("Wallbox unavailable")
                self._set(charger=None)
                client = None
            await asyncio.sleep(self.config.bridge.meter_interval_seconds)

    async def _enforce_stop(self, snap):
        """End charging without waiting for the backend. The caller holds the lock."""
        state = getattr(self.store, "state", None)
        if (self.config.bridge.read_only or not isinstance(state, BridgeState)
                or state.active_transaction_id is None
                or (self.busy and state.pending == "enable_unconfirmed")):
            return
        try:
            # Fix the record before another vehicle can add energy to it.
            if disconnected(snap) and freeze_stop(
                    state, snap, "Remote" if state.pending else "EVDisconnected"):
                await self.store.save(state)
            if must_disable(state, snap):
                await self._control(False)
        except Exception as exc:
            log_failure(LOGGER, "Charger could not be disabled; retrying", exc)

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

    async def control(self, start):
        if self.config.bridge.read_only:
            raise PermissionError("Test mode")
        async with self.lock:
            return await self._control(start)

    async def _control(self, start):
        from dataclasses import replace
        version = self.snapshot.api_version
        if version is None:
            raise ConnectionError("No API selected")
        _, client, snap = await probe(replace(self.config.goe, api_version=version), self.session)
        if start and not can_start(snap):
            raise ValueError("Wallbox no longer ready")
        await (client.start_charging() if start else client.stop_charging())
        for _ in range(4):
            snap = await client.get_snapshot()
            self._set(charger=snap)
            if str(snap.raw.get("alw")).lower() in (("true","1") if start else ("false","0")):
                return snap
            await asyncio.sleep(.5)
        raise ConnectionError("Wallbox did not confirm command")


def can_start(snap):
    return (snap.status.value in ("Preparing", "Finishing")
            and str(snap.raw.get("car")) in ("2","3","4")
            and str(snap.raw.get("err")) == "0"
            and str(snap.raw.get("alw")).lower() in ("false","0")
            and snap.meter.energy_wh is not None and snap.meter.energy_wh >= 0)
