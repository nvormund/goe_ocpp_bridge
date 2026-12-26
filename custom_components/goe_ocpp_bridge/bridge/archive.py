"""Per-entry rolling OCPP archive. All operations run off the HA event loop."""
from contextlib import closing
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import sqlite3
import time

LOGGER = logging.getLogger(__name__)
RETENTION = 7 * 86400
MAX_BYTES = 512 * 1024 * 1024


def _parse_int(text):
    # Older versions could store integers that Home Assistant cannot serialize.
    value = int(text)
    return value if -(2**63) <= value < 2**63 else "<int: omitted>"


def _load(body):
    return json.loads(body, parse_int=_parse_int)


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Include a UTC offset or Z")
    return dt.timestamp()


class Archive:
    def __init__(self, path):
        self.path = Path(path)

    def remove(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)

    def initialize(self, legacy):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS frames(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
                    action TEXT NOT NULL, tx INTEGER, correlation TEXT, body TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS by_time ON frames(ts);
                CREATE INDEX IF NOT EXISTS by_tx ON frames(tx);
                CREATE INDEX IF NOT EXISTS by_pair ON frames(correlation);
                CREATE INDEX IF NOT EXISTS by_action ON frames(action);
            """)
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                self._insert(db, legacy)
                db.execute("PRAGMA user_version=1")
            db.execute("DELETE FROM frames WHERE ts < ?", (time.time()-RETENTION,))

    @staticmethod
    def _insert(db, rows):
        skipped = 0
        for row in rows:
            # A malformed row must not block the valid rows around it.
            try:
                key = row.get("pair")
                tx = row["data"].get("transactionId")
                ts, action, body = timestamp(row["time"]), row["action"], json.dumps(row)
                name = action.split()[0]
            except (AttributeError, IndexError, KeyError, OverflowError, TypeError, ValueError):
                skipped += 1
                continue
            if type(tx) is not int or not -(2**63) <= tx < 2**63:
                tx = None
            if key and action.endswith((" result", " error")):
                if tx is None:
                    match = db.execute("SELECT tx FROM frames WHERE correlation=?", (key,)).fetchone()
                    tx = match[0] if match else None
                else:
                    db.execute("UPDATE frames SET tx=? WHERE correlation=?", (tx,key))
            db.execute("INSERT INTO frames(ts,action,tx,correlation,body) VALUES(?,?,?,?,?)",
                       (ts,name,tx,key,body))
        if skipped:
            LOGGER.warning("Skipped %s malformed archive records", skipped)

    @staticmethod
    def _limit_size(db):
        """Drop the oldest records once live data exceeds MAX_BYTES."""
        def pragma(name):
            return db.execute(f"PRAGMA {name}").fetchone()[0]

        while (pragma("page_count") - pragma("freelist_count")) * pragma("page_size") > MAX_BYTES:
            count = db.execute("SELECT COUNT(*) FROM frames").fetchone()[0]
            if not count:
                return
            db.execute("DELETE FROM frames WHERE id IN (SELECT id FROM frames ORDER BY id LIMIT ?)",
                       (count // 10 + 1,))

    def write(self, rows):
        with closing(sqlite3.connect(self.path)) as db, db:
            self._insert(db, rows)
            db.execute("DELETE FROM frames WHERE ts < ?", (time.time()-RETENTION,))
            self._limit_size(db)

    def query(self, start=None, end=None, action=None, transaction_id=None,
              before_id=None, limit=100, overview=False):
        lower = max(time.time()-RETENTION, timestamp(start) if start else 0)
        where = ["ts >= ?"]
        params = [lower]
        for clause, value in (("ts < ?",timestamp(end) if end else None),
                              ("action = ?",action),("tx = ?",transaction_id),
                              ("id < ?",before_id)):
            if value is not None:
                where.append(clause)
                params.append(value)
        sql = " FROM frames WHERE " + " AND ".join(where)
        with closing(sqlite3.connect(self.path)) as db:
            if overview:
                return self._overview(db, sql, params)
            count, oldest = db.execute("SELECT COUNT(*),MIN(ts)"+sql,params).fetchone()
            rows = db.execute("SELECT id,tx,body"+sql+" ORDER BY id DESC LIMIT ?",
                              [*params,limit]).fetchall()
        return {"retention_days":7, "matching":count,
                "oldest":datetime.fromtimestamp(oldest,timezone.utc).isoformat() if oldest is not None else None,
                "next_before_id":rows[-1][0] if count > len(rows) else None,
                "records":[dict(_load(body),id=i,transaction_id=tx) for i,tx,body in rows]}

    @staticmethod
    def _overview(db, sql, params):
        """Show all selectors, but restrict curves to the selected time and transaction."""
        cutoff = time.time() - RETENTION
        actions = [r[0] for r in db.execute(
            "SELECT DISTINCT action FROM frames WHERE ts>=? ORDER BY action", (cutoff,))]
        transactions = [r[0] for r in db.execute(
            "SELECT tx FROM frames WHERE tx IS NOT NULL AND ts>=? GROUP BY tx ORDER BY MAX(id) DESC",
            (cutoff,))]
        points = []
        for ts, body in db.execute("SELECT ts,body"+sql+" AND action='MeterValues' ORDER BY id",params):
            frame = _load(body)
            for meter in frame["data"].get("meterValue", []):
                if not isinstance(meter, dict):
                    continue
                try:
                    when = timestamp(meter["timestamp"])
                except (KeyError, ValueError, TypeError, OverflowError):
                    when = ts
                values = {}
                for sample in meter.get("sampledValue", []):
                    if not isinstance(sample, dict):
                        continue
                    try:
                        value = float(sample["value"])
                    except (KeyError, ValueError, TypeError, OverflowError):
                        continue
                    if not math.isfinite(value):
                        continue
                    key = sample.get("measurand")
                    if key == "Power.Active.Import" and sample.get("unit") == "W":
                        values["power"] = value / 1000
                    elif key == "Energy.Active.Import.Register" and sample.get("unit") == "Wh":
                        values["energy"] = value / 1000
                if values:
                    points.append({"t": round(when*1000), **values})
        points.sort(key=lambda p:p["t"])
        n = len(points)
        if n > 1200:
            points = [points[round(i*(n-1)/1199)] for i in range(1200)]
        return {"actions":actions,"transactions":transactions,"samples":n,"points":points}
