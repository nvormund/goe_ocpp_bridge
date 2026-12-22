"""Chromium test of the actual JS module with a simulated HA WebSocket."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser=pw.chromium.launch()
    page=browser.new_page(viewport={"width":1280,"height":920},timezone_id="Europe/Berlin")
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.set_content('<style>body{margin:0}</style><goe-ocpp-archive></goe-ocpp-archive>')
    page.add_script_tag(path=str(Path(__file__).resolve().parents[1]/"custom_components/goe_ocpp_bridge/archive.js"))
    page.evaluate("""() => {
      const el=document.querySelector('goe-ocpp-archive');
      const now=Date.parse('2026-12-22T21:15:00+01:00');
      window.requests=[];
      const rows=Array.from({length:320},(_,i)=>({id:320-i,time:new Date(now-i*15000).toISOString(),
        direction:i%2?'TX':'RX',transaction_id:210,action:'MeterValues'+(i%2?'':' result'),
        data:i%2?{meterValue:[{sampledValue:[{value:'3490',unit:'W'},{value:'15566000',unit:'Wh'}]}]}:{}}));
      el.hass={callWS:async req=>{
        if(req.service!=='get_archive'||!req.return_response)throw Error('wrong action');
        const d=req.service_data;requests.push(d);
        if(d.list_entries)return {response:{entries:[{id:'one',title:'go-e OCPP Bridge · Parkplatz'}]}};
        if(d.overview)return {response:{actions:['Heartbeat','MeterValues'],transactions:[210,209],
          points:Array.from({length:120},(_,i)=>({t:now-(119-i)*30000,power:i<5?i*.88:3.49+.035*Math.sin(i),energy:15564+i*.029}))}};
        let match=rows.filter(r=>(!d.before_id||r.id<d.before_id)&&(!d.action||r.action.startsWith(d.action))&&(!d.transaction_id||d.transaction_id===210));
        return {response:{matching:match.length,records:match.slice(0,d.limit),next_before_id:match.length>d.limit?match[d.limit-1].id:null}};
      }};
    }""")
    page.locator("summary").first.wait_for()
    assert page.locator("details").count()==50
    page.locator("#tx").select_option("210")
    page.locator("#action").select_option("MeterValues")
    page.locator("#start").fill("2026-12-22T19:00")
    page.locator("#start").press("Tab")
    assert page.evaluate("requests.some(d=>d.start==='2026-12-22T18:00:00.000Z'&&d.transaction_id===210&&d.action==='MeterValues')")
    page.locator("summary").first.click()
    assert page.locator("pre").first.is_visible()
    page.locator("#refresh").click()
    assert page.locator("pre").first.is_visible()
    page.locator("summary").first.click()
    for width in [1280,390]:
        page.set_viewport_size({"width":width,"height":900})
        page.screenshot(path=f"panel-{width}.png")
        assert page.evaluate("document.querySelector('goe-ocpp-archive').scrollWidth<=innerWidth")
    page.locator("#next").click()
    assert "Seite 2" in page.locator("#page").inner_text()
    page.locator("#prev").click()
    for ext in ["json","csv"]:
        with page.expect_download() as download:
            page.locator("#"+ext).click()
        data=download.value.path().read_text()
        assert len(json.loads(data))==320 if ext=="json" else len(data.splitlines())==321
    page.locator("#tx").select_option("209")
    assert page.locator("#json").is_disabled()
    page.locator("#reset").click()
    assert page.locator("details").count()==50
    assert not errors,errors
    browser.close()
    print("PASS: desktop/mobile, filters, refresh, details, pagination, CSV and JSON")
