"""Per-entry rolling OCPP archive. All operations run off the HA event loop."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time

RETENTION = 7 * 86400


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
        for row in rows:
            key = row.get("pair")
            tx = row["data"].get("transactionId")
            if type(tx) is not int or not -(2**63) <= tx < 2**63:
                tx = None
            if key and row["action"].endswith((" result", " error")):
                if tx is None:
                    match = db.execute("SELECT tx FROM frames WHERE correlation=?", (key,)).fetchone()
                    tx = match[0] if match else None
                else:
                    db.execute("UPDATE frames SET tx=? WHERE correlation=?", (tx,key))
            db.execute("INSERT INTO frames(ts,action,tx,correlation,body) VALUES(?,?,?,?,?)",
                       (timestamp(row["time"]),row["action"].split()[0],tx,key,json.dumps(row)))

    def write(self, rows):
        with closing(sqlite3.connect(self.path)) as db, db:
            self._insert(db, rows)
            db.execute("DELETE FROM frames WHERE ts < ?", (time.time()-RETENTION,))

    def query(self, start=None, end=None, action=None, transaction_id=None,
              before_id=None, limit=100):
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
            count, oldest = db.execute("SELECT COUNT(*),MIN(ts)"+sql,params).fetchone()
            rows = db.execute("SELECT id,tx,body"+sql+" ORDER BY id DESC LIMIT ?",
                              [*params,limit]).fetchall()
        return {"retention_days":7, "matching":count,
                "oldest":datetime.fromtimestamp(oldest,timezone.utc).isoformat() if oldest is not None else None,
                "next_before_id":rows[-1][0] if count > len(rows) else None,
                "records":[dict(json.loads(body),id=i,transaction_id=tx) for i,tx,body in rows]}
