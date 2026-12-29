"""Rejected credentials stop reconnecting; other failures back off."""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest
import websockets
from bridge.config import AppConfig, BridgeConfig, GoeConfig, OcppConfig
from bridge.goe_v1 import parse_v1_status
from bridge.runtime import BridgeRuntime
from bridge.state import BridgeState


def make_runtime(url="wss://test", on_auth_failed=lambda: None, **bridge):
    store = AsyncMock()
    store.state = store.load.return_value = BridgeState()
    config = AppConfig(GoeConfig("localhost"), OcppConfig(url, "test", basic_auth_user="u", basic_auth_password="p"),
                       BridgeConfig(**bridge))
    return BridgeRuntime(config, None, store, lambda s: None, on_auth_failed)


@pytest.mark.parametrize("status,rejected", [(401, True), (403, True), (404, False), (503, False)])
async def test_only_rejected_credentials_stop_reconnecting(status, rejected):
    attempts, prompts, polls = [], [], []
    client = AsyncMock()
    snapshot = parse_v1_status({"car":1, "alw":0, "err":0, "eto":15})
    client.get_snapshot.side_effect = lambda: polls.append(len(attempts)) or snapshot
    def respond(connection, request):
        attempts.append(request.headers["Authorization"])
        return connection.respond(status, "")
    async with websockets.serve(AsyncMock(), "127.0.0.1", 0, process_request=respond) as server:
        runtime = make_runtime(f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/", lambda: prompts.append(1),
                               meter_interval_seconds=.02, reconnect_interval_seconds=.02)
        with patch("bridge.runtime.probe", AsyncMock(return_value=("v1", client, snapshot))):
            task = asyncio.create_task(runtime.run())
            await asyncio.sleep(.5)
            assert not task.done() and runtime.snapshot.charger is snapshot
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert len(prompts) == rejected
    assert (len(attempts) == 1) is rejected
    # The charger is still polled after the last connection attempt.
    assert polls.count(len(attempts)) > 1


async def delays(sessions):
    """Collect reconnect delays; each session is None (never registered) or its duration."""
    runtime = make_runtime()
    sessions = iter(sessions)
    waits, now = [], [1000.0]
    async def session(config, client, store, on_connected):
        try:
            duration = next(sessions)
        except StopIteration:
            raise asyncio.CancelledError from None
        if duration is not None:
            on_connected(True)
            now[0] += duration
        on_connected(False)
        raise ConnectionError
    async def sleep(seconds):
        waits.append(seconds)
    with (patch("bridge.runtime.run_bridge", session), patch("bridge.runtime.asyncio.sleep", sleep),
          patch("bridge.runtime.time.monotonic", lambda: now[0])):
        with pytest.raises(asyncio.CancelledError):
            await runtime._ocpp()
    return waits


async def test_delay_increases_up_to_the_limit():
    assert await delays([None]*7) == [10, 20, 40, 80, 160, 300, 300]


async def test_delay_starts_over_only_after_a_stable_session():
    assert await delays([None, None, 5, 3600, None]) == [10, 20, 40, 10, 20]
