"""SQLite snapshots and append-only receipts. No network work while holding the lock."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from .service import Problem, fresh, now


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with closing(self.connect()) as db:
            db.executescript("""
              PRAGMA journal_mode=WAL;
              CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY, snapshot TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS exchanges (
                session_id TEXT NOT NULL, generation INTEGER NOT NULL,
                order_id TEXT NOT NULL, request_id TEXT NOT NULL UNIQUE, receipt TEXT NOT NULL,
                PRIMARY KEY (session_id, generation, order_id));
              CREATE TABLE IF NOT EXISTS trace (
                request_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                generation INTEGER NOT NULL, event TEXT NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def create(self):
        state = fresh()
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO sessions VALUES (?,?)", (state["session_id"], encode(state)))
        return state

    @staticmethod
    def load(db, sid):
        row = db.execute("SELECT snapshot FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            raise Problem(404, "missing", "会话不存在，请新建演示。")
        return json.loads(row[0])

    def get(self, sid):
        with closing(self.connect()) as db:
            return self.load(db, sid)

    def change(
        self, sid, operation, func, *, expected=None, metrics=None, started=None, request_id=None
    ):
        started = started or perf_counter()
        rid = request_id or uuid4().hex
        error = None
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            state = self.load(db, sid)
            outcome = "ok"
            try:
                if expected is not None and state["revision"] != expected:
                    raise Problem(409, "concurrent", "会话在解析期间已更新，请核对后重试。")
                outcome = func(state, rid) or "ok"
            except Problem as exc:
                # A failed revalidation deliberately revokes the old offer.
                if exc.code != "changed":
                    state = self.load(db, sid)
                error = exc
                outcome = exc.code
            if outcome == "applied":
                db.execute(
                    "INSERT INTO exchanges VALUES (?,?,?,?,?)",
                    (
                        sid,
                        state["generation"],
                        state["order"]["order_id"],
                        rid,
                        encode(state["receipt"]),
                    ),
                )
            event = dict(
                request_id=rid,
                at=now(),
                operation=operation,
                outcome=outcome,
                version=state["version"],
                writes=int(outcome == "applied"),
                retry=outcome == "replay",
                elapsed_ms=round((perf_counter() - started) * 1000, 2),
                **(metrics or {}),
            )
            db.execute(
                "INSERT INTO trace VALUES (?,?,?,?)", (rid, sid, state["generation"], encode(event))
            )
            state["events"] = (state["events"] + [event])[-60:]
            state["revision"] += 1
            db.execute("UPDATE sessions SET snapshot=? WHERE id=?", (encode(state), sid))
        if error:
            if error.status == 409:
                error.state = state
            raise error
        return state
