"""Regression tests for the security fixes in 0.4.1."""
import asyncio
import json
import logging
from datetime import datetime, timezone
from http import HTTPStatus
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
import websockets
from aiohttp import web
from bridge.archive import Archive
from bridge.config import AppConfig, BridgeConfig, GoeConfig, OcppConfig
from bridge.diagnostics import DiagnosticConnection, _numeric
from bridge.goe_v1 import parse_v1_status
from bridge.goe_v2 import parse_v2_status
from bridge.ocpp_bridge import GoeOcppChargePoint, _connect_websocket
from bridge.runtime import BridgeRuntime
from bridge.state import BridgeState


def live(url="wss://test", host="localhost", version="v1", **ocpp):
    return AppConfig(GoeConfig(host, version), OcppConfig(url, "test", **ocpp),
        BridgeConfig(read_only=False, dry_run=False, allow_remote_start=True, allow_remote_stop=True,
                     meter_interval_seconds=.05, reconnect_interval_seconds=.05))


def active(**changes):
    return BridgeState(**{"active_transaction_id":5, "transaction_start_meter_wh":1000,
                          "transaction_start_session_wh":0, "last_meter_wh":1500, **changes})


def charge_point(state, snapshot, off):
    store = AsyncMock()
    store.state = state
    runtime = BridgeRuntime(live(), None, store, lambda s: None)
    runtime._set(charger=snapshot, api_version="v1")
    runtime.control = AsyncMock(side_effect=off if isinstance(off, Exception) else None, return_value=off)
    cp = GoeOcppChargePoint(runtime.config, AsyncMock(), runtime, store, state)
    cp.call = AsyncMock(return_value={})
    return cp, runtime


V1_ON, V1_OFF = ({"car":1, "alw":alw, "err":0, "eto":15, "dws":180000} for alw in (1, 0))
V2_ON = {"car":1, "alw":True, "frc":2, "err":0, "eto":1500, "wh":500}
V2_OFF = {**V2_ON, "alw":False, "frc":1}


@pytest.mark.parametrize("state,reason", [(active(), "EVDisconnected"),
                                          (active(pending="stop_requested"), "Remote")])
@pytest.mark.parametrize("on,off", [
    (parse_v1_status(V1_ON), parse_v1_status(V1_OFF)),
    (parse_v2_status(V2_ON), parse_v2_status(V2_OFF)),
    # Forced on, but temporarily not allowed: energy could flow again later.
    (parse_v2_status({**V2_ON, "alw":False}), parse_v2_status(V2_OFF)),
])
async def test_unplug_withdraws_permission_before_stop(state, reason, on, off):
    state = BridgeState(**vars(state))
    cp, runtime = charge_point(state, on, off)
    cp.call.side_effect = lambda *a: runtime.control.assert_awaited_once_with(False) or {}
    await cp.reconcile(on)
    assert cp.call.call_args.args[0].reason == reason
    assert cp.call.call_args.args[0].meter_stop == 1500
    assert state.active_transaction_id is None


async def test_transaction_stays_open_until_charger_is_off():
    state = active()
    on = parse_v1_status(V1_ON)
    cp, runtime = charge_point(state, on, ConnectionError())
    await cp.reconcile(on)
    cp.call.assert_not_called()
    assert (state.active_transaction_id, state.pending, state.stop_meter) == (5, "EVDisconnected", 1500)
    # The next vehicle has already charged; the frozen record must not change.
    runtime.control = AsyncMock(return_value=parse_v1_status({**V1_OFF, "car":2}))
    later = parse_v1_status({**V1_ON, "car":2, "eto":99})
    runtime._set(charger=later)
    await cp.reconcile(later)
    assert cp.call.call_args.args[0].meter_stop == 1500
    assert cp.call.call_args.args[0].reason == "EVDisconnected"


@pytest.mark.parametrize("version", ["v1", "v2"])
@pytest.mark.parametrize("car,pending,frozen", [
    (1, None, "EVDisconnected"), (2, "stop_requested", None), (2, "enable_unconfirmed", None)])
async def test_polling_retries_stop_while_backend_is_offline(version, car, pending, frozen):
    on = {"v1":V1_ON, "v2":V2_ON}[version]
    data = {**on, "car":car}
    writes = []
    async def status(request):
        return web.json_response(data)
    async def control(request):
        writes.append(dict(request.query))
        if len(writes) == 1:
            return web.Response(status=500)
        data.update(alw=0, frc=1)
        return web.json_response(data)
    app = web.Application()
    app.router.add_get("/status" if version == "v1" else "/api/status", status)
    app.router.add_get("/mqtt" if version == "v1" else "/api/set", control)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    host = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    store = AsyncMock()
    store.state = store.load.return_value = active(pending=pending)
    async with aiohttp.ClientSession() as session:
        runtime = BridgeRuntime(live("ws://127.0.0.1:1/offline", host, version), session, store, lambda s: None)
        task = asyncio.create_task(runtime.run())
        try:
            await asyncio.sleep(.6)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await runner.cleanup()
    assert writes == [{"payload":"alw=0"} if version == "v1" else {"frc":"1"}] * 2
    assert store.state.active_transaction_id == 5
    assert store.state.pending == (frozen or pending)


@pytest.mark.parametrize("config,state,busy", [
    (live(), active(), False), (live(), active(pending="enable_unconfirmed"), True), (live(), BridgeState(), False),
    (AppConfig(GoeConfig("x"), OcppConfig("wss://x", "x"), BridgeConfig()), active(pending="stop_requested"), False)])
async def test_polling_leaves_other_sessions_alone(config, state, busy):
    store = AsyncMock()
    store.state = state
    runtime = BridgeRuntime(config, None, store, lambda s: None)
    runtime.busy = busy
    runtime._control = AsyncMock()
    await runtime._enforce_stop(parse_v1_status({**V1_ON, "car":2}))
    runtime._control.assert_not_called()


async def test_redirect_does_not_leak_credentials():
    seen = []
    async def handler(ws):
        await ws.wait_closed()
    async with websockets.serve(handler, "127.0.0.1", 0, subprotocols=["ocpp1.6"],
                                process_request=lambda c, r: seen.append(r)) as other:
        def redirect(conn, request):
            response = conn.respond(HTTPStatus.FOUND, "")
            response.headers["Location"] = f"ws://localhost:{other.sockets[0].getsockname()[1]}/"
            return response
        async with websockets.serve(handler, "127.0.0.1", 0, process_request=redirect) as backend:
            url = f"ws://127.0.0.1:{backend.sockets[0].getsockname()[1]}/"
            with pytest.raises(websockets.exceptions.InvalidStatus):
                async with _connect_websocket(live(url, basic_auth_user="u", basic_auth_password="p")):
                    pass
    assert not seen


async def record(frames):
    rows = []
    wire = DiagnosticConnection(AsyncMock(), lambda d, a, p, pair: rows.append(
        dict(time=datetime.now(timezone.utc).isoformat(), direction=d, action=a, data=p, pair=pair)))
    for frame in frames:
        wire.connection.recv.return_value = frame
        await wire.recv()
    return rows


@pytest.mark.parametrize("frame", ['[2,"x","Heartbeat",[]]', '[2,"x","Heartbeat",null]', '[3,"x","text"]',
    '[2,"x","MeterValues",{"meterValue":"x"}]', '[2,"x","MeterValues",{"meterValue":[{"sampledValue":"x"}]}]',
    '[2,"x","Heartbeat",{"connectorId":1' + "0"*30 + '}]', '[2,"x","Heartbeat",{"connectorId":NaN}]'])
async def test_malformed_frame_does_not_block_archive(tmp_path, frame):
    db = Archive(tmp_path/"frames.db")
    db.initialize([])
    db.write(await record([frame, '[2,"y","Heartbeat",{}]']))
    result = db.query()
    assert result["matching"] == 2
    json.dumps(result, allow_nan=False)
    assert max((v for r in result["records"] for v in r["data"].values() if isinstance(v, int)), default=0) < 2**63
    db.query(overview=True)


def test_bad_rows_are_skipped_and_old_numbers_made_safe(tmp_path):
    db = Archive(tmp_path/"frames.db")
    db.initialize([])
    good = {"time":datetime.now(timezone.utc).isoformat(), "action":"Heartbeat", "data":{"value":10**30}}
    db.write([None, {**good, "data":[]}, {**good, "time":"bad"}, good])
    assert [r["data"] for r in db.query()["records"]] == [{"value":"<int: omitted>"}]


def test_numeric_range():
    assert _numeric(2**63-1) == 2**63-1
    assert isinstance(_numeric(2**63), str) and isinstance(_numeric(float("inf")), str)


async def test_limits(tmp_path, caplog):
    db = Archive(tmp_path/"frames.db")
    db.initialize([])
    with patch("bridge.archive.MAX_BYTES", 200_000):
        for _ in range(10):
            db.write(await record(f'[2,"{i}","Heartbeat",{{}}]' for i in range(500)))
        assert db.path.stat().st_size < 500_000
        ids = [r["id"] for r in db.query(limit=5000)["records"]]
        assert ids[0] == 5000 and ids == list(range(5000, 5000-len(ids), -1))
    huge = {"meterValue":[{"sampledValue":[{"value":"1"*40, "unit":"Wh"}]*16}]*16}
    assert (await record([json.dumps([2, "x", "MeterValues", huge])]))[0]["data"] == {"_payload_omitted":"too large"}
    with caplog.at_level(logging.WARNING):
        caplog.clear()
        await record(['[3,"x",{}]']*500)
    assert len(caplog.records) == 21
