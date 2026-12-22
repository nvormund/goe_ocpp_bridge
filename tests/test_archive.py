from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
import json
import sqlite3

import pytest
from bridge.archive import Archive, RETENTION
from bridge.diagnostics import DiagnosticConnection


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def row(ts):
    return {"time":iso(ts), "direction":"TX", "action":"Heartbeat", "data":{}}


def test_migration_and_expiry(tmp_path):
    db = Archive(tmp_path/"frames.db")
    now = 1800000000
    legacy = [row(now-RETENTION-1), row(now-RETENTION), row(now)]
    with patch("bridge.archive.time.time",return_value=now):
        db.initialize(legacy)
        db.initialize(legacy)
        assert db.query()["matching"] == 2
        assert db.query(start=iso(now-RETENTION),end=iso(now))["matching"] == 1
        with pytest.raises(ValueError):
            db.query(start="2026-01-01")
    with patch("bridge.archive.time.time",return_value=now+1):
        assert db.query()["matching"] == 1
        db.write([])
        with sqlite3.connect(db.path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == 1
    db.remove()
    assert not db.path.exists()


def test_full_week_and_cursor(tmp_path):
    db = Archive(tmp_path/"week.db")
    now = 1800000000
    with patch("bridge.archive.time.time",return_value=now):
        db.initialize([])
        db.write([row(now-i) for i in range(0,RETENTION,6)])
        first = db.query(limit=500)
        assert first["matching"] == 100800
        db.write([row(now)])
        older = db.query(before_id=first["next_before_id"])
        assert older["matching"] == 100300
        assert older["records"][0]["id"] == first["records"][-1]["id"]-1


async def test_filter_transaction_and_redaction(tmp_path):
    db = Archive(tmp_path/"pairs.db")
    db.initialize([])
    def save(direction, action, data, pair):
        db.write([{**row(datetime.now(timezone.utc).timestamp()), "action":action,
                   "direction":direction, "data":data, "pair":pair}])
    wire = DiagnosticConnection(AsyncMock(),save)
    for action, request, response in [
        ("StartTransaction",{"idTag":"PRIVATE"},{"transactionId":0}),
        ("MeterValues",{"transactionId":0},{}),
        ("StopTransaction",{"transactionId":0},{}),
        ("MeterValues",{"transactionId":1},{})]:
        await wire.send(json.dumps([2,"PRIVATE",action,request]))
        wire.connection.recv.return_value=json.dumps([3,"PRIVATE",response])
        await wire.recv()
    assert db.query(transaction_id=0)["matching"] == 6
    assert db.query(action="MeterValues",transaction_id=1)["matching"] == 2
    assert "PRIVATE" not in str(db.query())


def test_chart_filter_and_units(tmp_path):
    db = Archive(tmp_path/"curves.db")
    db.initialize([])
    now = datetime.now(timezone.utc).timestamp()
    def sample(tx,ts):
        return {**row(ts),"action":"MeterValues","data":{"transactionId":tx,
            "meterValue":[{"timestamp":iso(ts),"sampledValue":[
                {"measurand":"Power.Active.Import","value":"3490","unit":"W"},
                {"measurand":"Energy.Active.Import.Register","value":"15566162","unit":"Wh"}]}]}}
    db.write([sample(0,now-30),sample(1,now-20),sample(2,now-10)])
    result=db.query(overview=True,transaction_id=0)
    assert result["transactions"] == [2,1,0] and result["actions"] == ["MeterValues"]
    assert result["points"]==[dict(t=round((now-30)*1000),power=3.49,energy=15566.162)]
    assert db.query(overview=True,start=iso(now-15))["samples"]==1
    db.write([sample(2,now+i) for i in range(1300)])
    result=db.query(overview=True)
    assert result["samples"]==1303 and len(result["points"])==1200
