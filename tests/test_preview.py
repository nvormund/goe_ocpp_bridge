import asyncio
import json
from unittest.mock import AsyncMock
import pytest
import websockets
from bridge.config import AppConfig, GoeConfig, OcppConfig, BridgeConfig
from bridge.goe_v1 import parse_v1_status
from bridge.goe_v2 import parse_v2_status
from bridge.ocpp_bridge import run_bridge, _wait_session_tasks
from bridge.state import BridgeState
from bridge.goe_client import number_or_none

@pytest.mark.parametrize("car,expected", [("1","Available"),("3","Preparing"),("4","Finishing")])
def test_v1_status(car,expected):
    assert parse_v1_status({"car":car,"alw":"0","err":"0"}).status.value == expected

def test_v1_meter():
    result=parse_v1_status({"car":"2","alw":"1","eto":123,"dws":36000,"nrg":[230,230,230,0,0,0,0,0,0,0,0,0]})
    assert result.meter.energy_wh == 12300
    assert result.meter.session_energy_wh == 100
    assert result.meter.current_a == 0
    assert result.meter.power_w == 0

def test_v2_zero():
    result=parse_v2_status({"eto":0,"wh":500,"pwr":0,"amp":16,"nrg":[230,230,230,0,0,0,0,0,0,0,0,180]})
    assert result.meter.energy_wh == result.meter.power_w == result.meter.current_a == 0

def test_no_pwm_as_measured_current():
    assert parse_v2_status({"amp":16}).meter.current_a is None

@pytest.mark.parametrize("value",["nan","inf","-inf",None,"bad"])
def test_invalid_number(value):
    assert number_or_none(value) is None

def test_safety():
    with pytest.raises(ValueError):
        BridgeConfig(read_only=False)
    with pytest.raises(ValueError):
        BridgeConfig(allow_remote_start=True)

@pytest.mark.asyncio
@pytest.mark.parametrize("mode",["disabled","always"])
async def test_real_wire(mode):
    seen={}
    reports=[]
    finished=asyncio.Event()
    client=AsyncMock()
    client.get_snapshot.return_value=parse_v1_status({"car":"2","alw":"1","eto":"20"})
    store=AsyncMock()
    store.load.return_value=BridgeState()
    async def server(ws):
        async for message in ws:
            frame=json.loads(message)
            if frame[0]==3:
                seen[frame[1]]=frame[2]
                if "remote-start" in seen and "remote-stop" in seen and (mode=="disabled" or "MeterValues" in seen):
                    finished.set()
                continue
            _,mid,action,payload=frame
            seen[action]=payload
            result={}
            if action in ("BootNotification","Heartbeat"):
                result["currentTime"]="2026-01-01T00:00:00Z"
            if action=="BootNotification":
                result.update(status="Accepted",interval=1)
            await ws.send(json.dumps([3,mid,result]))
            if action=="StatusNotification" and payload["connectorId"]==1 and "sent_remote" not in seen:
                seen["sent_remote"]=True
                await ws.send(json.dumps([2,"remote-start","RemoteStartTransaction",{"idTag":"PRIVATE"}]))
                await ws.send(json.dumps([2,"remote-stop","RemoteStopTransaction",{"transactionId":1}]))
            if "remote-start" in seen and "remote-stop" in seen and (mode=="disabled" or "MeterValues" in seen):
                finished.set()
    async with websockets.serve(server,"127.0.0.1",0,subprotocols=["ocpp1.6"]) as backend:
        url=f"ws://127.0.0.1:{backend.sockets[0].getsockname()[1]}/test"
        cfg=AppConfig(GoeConfig("localhost"),OcppConfig(url,"test"),BridgeConfig(meter_interval_seconds=.07,meter_values_mode=mode))
        task=asyncio.create_task(run_bridge(cfg,client,store,reports.append))
        try:
            await asyncio.wait_for(finished.wait(),3)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    assert seen["remote-start"]==seen["remote-stop"]=={"status":"Rejected"}
    assert "BootNotification" in seen and "Heartbeat" in seen
    assert ("MeterValues" in seen)==(mode=="always")
    assert reports==[True,False]
    client.start_charging.assert_not_called()
    client.stop_charging.assert_not_called()

@pytest.mark.asyncio
async def test_tasks_cancelled():
    event=asyncio.Event()
    async def wait():
        try:
            await asyncio.sleep(30)
        finally:
            event.set()
    task=asyncio.create_task(wait())
    await asyncio.sleep(0)
    await _wait_session_tasks(asyncio.create_task(asyncio.sleep(0)),task)
    assert event.is_set() and task.cancelled()
