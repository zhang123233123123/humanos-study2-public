"""Isolated, additive Study 2 tables; short transactions never include model/network IO."""

from contextlib import contextmanager
import json
import sqlite3
from ..application.study2.contracts import encode, now, uid


class StudyRepository:
    def __init__(self, path):
        self.path = path
        with self.transaction() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS study2_records(id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner TEXT NOT NULL, body TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS study2_kind_owner ON study2_records(kind,owner);
                CREATE TABLE IF NOT EXISTS study2_events(seq INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS study2_requests(actor TEXT NOT NULL, key TEXT NOT NULL, fingerprint TEXT NOT NULL, response TEXT NOT NULL, PRIMARY KEY(actor,key));
                CREATE TABLE IF NOT EXISTS study2_feishu_events(id TEXT PRIMARY KEY, received_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS study2_bindings(owner TEXT PRIMARY KEY, code_hash TEXT UNIQUE, expires_at TEXT, open_id TEXT UNIQUE, app_id TEXT, tenant_key TEXT, body TEXT NOT NULL);
            """
            )

    @contextmanager
    def transaction(self, *, read_only=False):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            if read_only:
                db.execute("PRAGMA query_only = ON")
                db.execute("BEGIN")
            else:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get(self, db, rid):
        row = db.execute(
            "SELECT body FROM study2_records WHERE id=?", (rid,)
        ).fetchone()
        if not row:
            raise KeyError(rid)
        return json.loads(row[0])

    def maybe(self, db, rid):
        try:
            return self.get(db, rid)
        except KeyError:
            return None

    def save(self, db, record):
        db.execute(
            "INSERT INTO study2_records VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
            (record["id"], record["kind"], record["owner"], encode(record)),
        )

    def list(self, db, kind, owner=None):
        sql = "SELECT body FROM study2_records WHERE kind=?"
        args = [kind]
        if owner is not None:
            sql += " AND owner=?"
            args.append(owner)
        return [json.loads(r[0]) for r in db.execute(sql, args)]

    def add(self, db, kind, owner, **body):
        r = {"id": uid(kind), "kind": kind, "owner": owner, "created_at": now(), **body}
        self.save(db, r)
        return r

    def event(self, db, owner, event, **facts):
        db.execute(
            "INSERT INTO study2_events(owner,body) VALUES(?,?)",
            (
                owner,
                encode(
                    {
                        "id": uid("evt"),
                        "event": event,
                        "server_received_at": now(),
                        **facts,
                    }
                ),
            ),
        )
