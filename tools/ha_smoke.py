"""Run an offline integration lifecycle test against a real HA installation."""
import asyncio
import json
from pathlib import Path
import tempfile
import shutil
from unittest.mock import patch
import aiohttp
from aiohttp import web
import websockets
from homeassistant.core import HomeAssistant
from homeassistant.config_entries import ConfigEntryState
from homeassistant.bootstrap import async_from_config_dict
from homeassistant import loader

async def main():
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
        path=Path(temp)
        shutil.copytree(Path(__file__).resolve().parents[1]/"custom_components",path/"custom_components",ignore=shutil.ignore_patterns("__pycache__"))
        (path/"custom_components"/"__init__.py").touch()
        hass=HomeAssistant(temp)
        loader.async_setup(hass)
        hass.config.skip_pip = True
        with patch("ifaddr.get_adapters", return_value=[]):
            assert await async_from_config_dict({},hass) is not None
        await hass.async_start()
        async def handler(request):
            return web.json_response({"car":"1","alw":"0","err":"0","eto":123})
        app=web.Application()
        app.router.add_get("/status",handler)
        runner=web.AppRunner(app)
        await runner.setup()
        site=web.TCPSite(runner,"127.0.0.1",0)
        await site.start()
        host=f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        seen=asyncio.Event()
        async def backend(ws):
            async for message in ws:
                _,mid,action,payload=json.loads(message)
                response={}
                if action in ("BootNotification","Heartbeat"):
                    response["currentTime"]="2026-01-01T00:00:00Z"
                if action=="BootNotification":
                    response.update(status="Accepted",interval=1)
                await ws.send(json.dumps([3,mid,response]))
                if action=="StatusNotification":
                    seen.set()
        session = aiohttp.ClientSession()
        # Sandbox cannot enumerate network interfaces; use real loopback HTTP
        # with a test-owned session instead of HA zeroconf resolver.
        mock = patch("homeassistant.helpers.aiohttp_client.async_get_clientsession",return_value=session)
        mock.start()
        try:
            async with websockets.serve(backend,"127.0.0.1",0,subprotocols=["ocpp1.6"]) as server:
                url=f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/test"
                # Actual config flow creates the config entry, no mocked HA methods.
                result=await hass.config_entries.flow.async_init("goe_ocpp_bridge",context={"source":"user"})
                result=await hass.config_entries.flow.async_configure(result["flow_id"],{
                    "host":host,"api_version":"v1","backend_url":url,"charge_point_id":"test",
                    "connector_id":1,"poll_interval":5,"timeout":5,"meter_values_mode":"disabled",
                    "meter_values_energy_only":False,"meter_values_integer_wh":False,
                })
                assert result["type"]=="create_entry",result
                entry=result["result"]
                assert entry.state==ConfigEntryState.LOADED,entry.state
                await asyncio.wait_for(seen.wait(),12)
                await hass.async_block_till_done()
                print("Entities:",hass.states.async_entity_ids())
                states=hass.states.async_all()
                assert any(s.domain=="sensor" and s.state in ("12300","12300.0") for s in states),states
                assert entry.runtime_data.coordinator.data.connected
                switch, = hass.states.async_entity_ids("switch")
                assert hass.states.get(switch).state=="on"
                async def archive(**filters):
                    return await hass.services.async_call("goe_ocpp_bridge","get_archive",
                        filters,blocking=True,return_response=True)
                from homeassistant.components import frontend
                from custom_components.goe_ocpp_bridge import panel
                # Minimal HA bootstrap has no frontend bundle. Exercise real panel
                # registration with a stand-in for the HTTP static-path registrar.
                from unittest.mock import AsyncMock
                http = AsyncMock()
                with patch.object(hass.http,"async_register_static_paths", http.async_register_static_paths):
                    hass.config.components.add("frontend")
                    await panel.setup_panel(hass)
                    await panel.add_entry(hass,entry)
                    hass.config.components.remove("frontend")
                static = http.async_register_static_paths.call_args.args[0][0]
                assert Path(static.path).is_file()
                assert hass.data[frontend.DATA_PANELS][panel.PATH].require_admin
                assert (await archive(list_entries=True))["entries"][0]["id"]==entry.entry_id
                assert "BootNotification" in (await archive(overview=True))["actions"]
                first = await archive(action="BootNotification",limit=1)
                assert first["matching"] == 2 and first["next_before_id"], first
                older = await archive(before_id=first["next_before_id"])
                assert older["records"][0]["action"]=="BootNotification"
                assert not (await archive(transaction_id=99))["records"]
                flow=await hass.config_entries.flow.async_init("goe_ocpp_bridge",
                    context={"source":"reconfigure","entry_id":entry.entry_id})
                values={**entry.data, "backend_url":url.replace("ws:", "wss:"), "allow_remote_start":True,
                        "allow_remote_stop":True,"meter_values_mode":"transaction_only"}
                values.pop("test_mode",None)
                values.pop("basic_auth_password",None)
                # The test endpoint is plaintext loopback. Keep the actual WSS
                # configuration gate and substitute only the socket factory.
                with patch("custom_components.goe_ocpp_bridge.bridge.ocpp_bridge._connect_websocket",
                           side_effect=lambda cfg, ssl_context: websockets.connect(url,subprotocols=["ocpp1.6"])):
                    result=await hass.config_entries.flow.async_configure(flow["flow_id"],values)
                    assert result["reason"]=="reconfigure_successful",result
                    await hass.async_block_till_done()
                    for action, expected in [("turn_off",False),("turn_on",True)]:
                        await hass.services.async_call("switch",action,{"entity_id":switch},blocking=True)
                        await hass.async_block_till_done()
                        assert entry.state==ConfigEntryState.LOADED
                        assert entry.runtime_data.bridge.config.bridge.read_only is expected
                        assert entry.runtime_data.bridge.config.bridge.allow_remote_start is not expected
                        assert hass.states.get(switch).state==("on" if expected else "off")
                    print("PASS: archive, reconfigure and test/live/test switch")
                    from homeassistant.core import Context
                    from homeassistant.exceptions import Unauthorized
                    # The first user becomes the owner, so create one before the plain user.
                    admin = await hass.auth.async_create_user("Admin",group_ids=["system-admin"])
                    user = await hass.auth.async_create_user("User",group_ids=["system-users"])
                    try:
                        await hass.services.async_call("switch","turn_off",{"entity_id":switch},
                            blocking=True,context=Context(user_id=user.id))
                    except Unauthorized:
                        pass
                    else:
                        raise AssertionError("Non-admin changed test mode")
                    assert entry.runtime_data.bridge.config.bridge.read_only
                    # Malformed frames, archive errors and a full buffer must not block a reload.
                    store = entry.runtime_data.bridge.store
                    store.buffer.append({"action":"Heartbeat","data":[]})
                    for _ in range(3000):
                        store.record("RX","Heartbeat",{})
                    assert len(store.buffer) == 2000 and store.dropped
                    with patch.object(store.db,"write",side_effect=OSError("disk full")):
                        await hass.services.async_call("switch","turn_off",{"entity_id":switch},
                            blocking=True,context=Context(user_id=admin.id))
                        await hass.async_block_till_done()
                    assert entry.state==ConfigEntryState.LOADED,entry.state
                    assert not entry.runtime_data.bridge.config.bridge.read_only
                    await hass.services.async_call("switch","turn_on",{"entity_id":switch},blocking=True)
                    await hass.async_block_till_done()
                    print("PASS: admin-only switch and reload despite archive failure")
                attempts=[]
                def reject(conn,request):
                    attempts.append(request.headers.get("Authorization"))
                    return conn.respond(401,"")
                async with websockets.serve(backend,"127.0.0.1",0,process_request=reject) as locked:
                    from custom_components.goe_ocpp_bridge.bridge.ocpp_bridge import _auth_headers
                    target=[f"ws://127.0.0.1:{locked.sockets[0].getsockname()[1]}/"]
                    def reauth_flows():
                        return [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"]=="reauth"]
                    async def wait_for_reauth(count):
                        async with asyncio.timeout(10):
                            while len(attempts)<count or not reauth_flows():
                                await asyncio.sleep(.05)
                    with patch("custom_components.goe_ocpp_bridge.bridge.ocpp_bridge._connect_websocket",
                               side_effect=lambda cfg, ssl_context: websockets.connect(target[0],subprotocols=["ocpp1.6"],
                                                                                       additional_headers=_auth_headers(cfg))):
                        # Reauthentication must work in live mode with an open transaction.
                        await hass.services.async_call("switch","turn_off",{"entity_id":switch},blocking=True)
                        await hass.async_block_till_done()
                        await wait_for_reauth(1)
                        state=entry.runtime_data.bridge.store.state
                        state.active_transaction_id=7
                        await entry.runtime_data.bridge.store.save(state)
                        assert not entry.runtime_data.task.done()
                        assert entry.runtime_data.coordinator.data.charger
                        flow,=reauth_flows()
                        # A new user needs a password.
                        result=await hass.config_entries.flow.async_configure(flow["flow_id"],{"basic_auth_user":"u"})
                        assert result["errors"]=={"base":"invalid_config"},result
                        # Credentials that are still wrong prompt again.
                        result=await hass.config_entries.flow.async_configure(flow["flow_id"],
                            {"basic_auth_user":"u","basic_auth_password":"wrong"})
                        assert result["reason"]=="reauth_successful",result
                        await wait_for_reauth(2)
                        assert len(attempts)==2 and attempts[0] is None and attempts[1]
                        target[0]=url
                        flow,=reauth_flows()
                        result=await hass.config_entries.flow.async_configure(flow["flow_id"],
                            {"basic_auth_user":"u","basic_auth_password":"right"})
                        assert result["reason"]=="reauth_successful",result
                        async with asyncio.timeout(10):
                            while not (entry.state==ConfigEntryState.LOADED and entry.runtime_data.coordinator.data.connected):
                                await asyncio.sleep(.05)
                        assert not reauth_flows()
                        assert entry.data["basic_auth_password"]=="right"
                        assert not entry.runtime_data.bridge.config.bridge.read_only
                print("PASS: reauthentication after HTTP 401 in live mode with open transaction")
                task=entry.runtime_data.task
                assert await hass.config_entries.async_unload(entry.entry_id)
                assert task.done()
                assert not frontend.async_panel_exists(hass,panel.PATH)
                assert await hass.config_entries.async_setup(entry.entry_id)
                assert frontend.async_panel_exists(hass,panel.PATH)
                print("PASS: admin panel registration, unloading, reloading and overview")
                assert (await archive(before_id=first["next_before_id"]))["records"] == older["records"]
                print("PASS: archive action, filters, cursor and persistence across reload")
                assert await hass.config_entries.async_unload(entry.entry_id)
                print("PASS: actual HA config flow, setup, HTTP/OCPP, entities, unload, reload")
        finally:
            mock.stop()
            await session.close()
            await runner.cleanup()
            await hass.async_stop(force=True)

if __name__=="__main__":
    asyncio.run(main())
