import asyncio
import json
from unittest.mock import AsyncMock
import aiohttp
from aiohttp import web
import pytest
import websockets
from bridge.config import AppConfig, GoeConfig, OcppConfig, BridgeConfig
from bridge.runtime import BridgeRuntime
from bridge.state import BridgeState
from bridge.diagnostics import DiagnosticConnection
from bridge.goe_v1 import parse_v1_status
from bridge.ocpp_bridge import GoeOcppChargePoint


def live(url, host, version="v1"):
    return AppConfig(GoeConfig(host,version), OcppConfig(url,"test"),
        BridgeConfig(read_only=False, dry_run=False, allow_remote_start=True,
                     allow_remote_stop=True, meter_interval_seconds=.07,
                     meter_values_mode="transaction_only", reconnect_interval_seconds=.1))


@pytest.mark.parametrize("version", ["v1", "v2"])
async def test_session(version):
    writes = []
    data = {"car":3, "alw":0, "eto":1000, "err":0}
    async def status(request):
        return web.json_response(data)
    async def control(request):
        writes.append(dict(request.query))
        on = request.query.get("payload") == "alw=1" or request.query.get("frc") == "2"
        data.update(car=2 if on else 3, alw=int(on))
        return web.json_response(data)
    app = web.Application()
    app.router.add_get("/status" if version=="v1" else "/api/status",status)
    app.router.add_get("/mqtt" if version=="v1" else "/api/set",control)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner,"127.0.0.1",0)
    await site.start()
    host = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    complete = asyncio.Event()
    results = {}
    seen = []
    async def server(ws):
        async for message in ws:
            frame = json.loads(message)
            if frame[0] == 3:
                results[frame[1]] = frame[2]["status"]
                continue
            _,mid,action,payload = frame
            seen.append(action)
            reply = {}
            if action in ("BootNotification","Heartbeat"):
                reply["currentTime"]="2026-01-01T00:00:00Z"
            if action=="BootNotification":
                reply.update(status="Accepted",interval=10)
            if action=="StartTransaction":
                reply.update(transactionId=42,idTagInfo={"status":"Accepted"})
            await ws.send(json.dumps([3,mid,reply]))
            if action=="StatusNotification" and payload["connectorId"]==1 and "start" not in results:
                await ws.send(json.dumps([2,"wrong","RemoteStartTransaction",{"idTag":"test","connectorId":2}]))
                await ws.send(json.dumps([2,"start","RemoteStartTransaction",{"idTag":"test"}]))
            if action=="MeterValues" and "stop" not in results:
                assert payload["transactionId"]==42
                await ws.send(json.dumps([2,"other","RemoteStopTransaction",{"transactionId":41}]))
                await ws.send(json.dumps([2,"stop","RemoteStopTransaction",{"transactionId":42}]))
            if action=="StopTransaction":
                assert payload["transactionId"]==42
                complete.set()
    try:
        async with aiohttp.ClientSession() as session, websockets.serve(server,"127.0.0.1",0,subprotocols=["ocpp1.6"]) as backend:
            url=f"ws://127.0.0.1:{backend.sockets[0].getsockname()[1]}/test"
            store=AsyncMock()
            store.load.return_value=BridgeState()
            runtime=BridgeRuntime(live(url,host,version),session,store,lambda s: None)
            task=asyncio.create_task(runtime.run())
            try:
                await asyncio.wait_for(complete.wait(),4)
                await asyncio.sleep(.04)
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
            assert store.load.return_value.active_transaction_id is None
            assert results=={"wrong":"Rejected","start":"Accepted","other":"Rejected","stop":"Accepted"}
            assert seen.count("StartTransaction")==seen.count("StopTransaction")==1
            assert writes==([{"payload":"alw=1"},{"payload":"alw=0"}] if version=="v1" else [{"frc":"2"},{"frc":"1"}])
    finally:
        await runner.cleanup()


async def test_restart_and_retry():
    state=BridgeState(active_transaction_id=50,last_meter_wh=1200)
    runtime=BridgeRuntime(live("wss://test","localhost"),None,AsyncMock(),lambda s: None)
    cp=GoeOcppChargePoint(runtime.config,AsyncMock(),runtime,runtime.store,state)
    cp.call=AsyncMock(side_effect=[TimeoutError(),{}])
    await cp.reconcile(parse_v1_status({"car":2,"alw":1,"eto":12}))
    cp.call.assert_not_called()
    with pytest.raises(TimeoutError):
        await cp.reconcile(parse_v1_status({"car":1,"alw":0,"eto":13}))
    assert state.active_transaction_id==50
    await cp.reconcile(parse_v1_status({"car":1,"alw":0,"eto":15}))
    assert cp.call.call_args_list[0]==cp.call.call_args_list[1]
    assert state.active_transaction_id is None


async def test_archive():
    records=[]
    conn=DiagnosticConnection(AsyncMock(),lambda *args: records.append(args))
    await conn.send(json.dumps([2,"sensitive","StartTransaction",{"idTag":"sensitive","meterStart":12}]))
    assert "sensitive" not in str(records)
    assert records[0][2]["meterStart"]==12


@pytest.mark.parametrize("timeout", [True,False])
async def test_no_enable_without_authorization(timeout):
    runtime=BridgeRuntime(live("wss://test","localhost"),None,AsyncMock(),lambda s: None)
    runtime.control=AsyncMock()
    runtime._set(charger=parse_v1_status({"car":3,"alw":0,"err":0,"eto":12}))
    state=BridgeState()
    cp=GoeOcppChargePoint(runtime.config,AsyncMock(),runtime,runtime.store,state)
    if timeout:
        cp.call=AsyncMock(side_effect=TimeoutError())
        with pytest.raises(TimeoutError):
            await cp.remote_start("test")
        assert state.pending=="start_unconfirmed"
        cp.registered=True
        assert (await cp.on_remote_start_transaction("test")).status=="Rejected"
    else:
        from ocpp.v16.call_result import StartTransaction
        cp.call=AsyncMock(side_effect=[StartTransaction(transaction_id=7,id_tag_info={"status":"Invalid"}),{}])
        await cp.remote_start("test")
        assert cp.call.call_args.args[0].reason=="DeAuthorized"
        assert state.active_transaction_id is None
    runtime.control.assert_not_called()


def test_coarse_register_must_not_advance_session_or_stop():
    state = BridgeState(active_transaction_id=1, transaction_start_meter_wh=100000,
                        transaction_start_session_wh=0, last_meter_wh=100574)
    cp = GoeOcppChargePoint(live("wss://test", "localhost"), AsyncMock(), None, AsyncMock(), state)
    for total, session in [(1010,604), (1010,634), (1010,1026), (1020,1598)]:
        snapshot = parse_v1_status({"car":2,"alw":1,"eto":total,"dws":session*360})
        assert cp._effective_meter_wh(snapshot) == 100000+session
        state.last_meter_wh = cp._effective_meter_wh(snapshot)
