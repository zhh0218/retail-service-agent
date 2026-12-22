"""SQLite snapshots and append-only receipts. No network work while holding the lock."""

import json
import os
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
        self.tenant = os.environ.get("RETAIL_TENANT", "demo-store")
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
              CREATE TABLE IF NOT EXISTS shared_orders (
                tenant TEXT NOT NULL, customer TEXT NOT NULL, order_id TEXT NOT NULL,
                snapshot TEXT NOT NULL, PRIMARY KEY (tenant, customer, order_id));
              CREATE TABLE IF NOT EXISTS shared_receipts (
                tenant TEXT NOT NULL, customer TEXT NOT NULL, order_id TEXT NOT NULL,
                request_id TEXT NOT NULL UNIQUE REFERENCES exchanges(request_id),
                PRIMARY KEY (tenant, customer, order_id));
              CREATE TABLE IF NOT EXISTS trace (
                request_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                generation INTEGER NOT NULL, event TEXT NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def create(self, scope="sandbox"):
        state = fresh()
        state["scope"] = scope
        if scope == "shared":
            state["tenant"] = self.tenant
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO sessions VALUES (?,?)", (state["session_id"], encode(state)))
        return state

    def business_key(self, state):
        return (self.tenant, state["customer"]["user_id"], state["order"]["order_id"])

    def attach(self, db, state):
        row = db.execute(
            "SELECT snapshot FROM shared_orders WHERE tenant=? AND customer=? AND order_id=?",
            self.business_key(state),
        ).fetchone()
        if row:
            return {**json.loads(row[0]), "session_id": state["session_id"]}
        return state

    def load(self, db, sid):
        row = db.execute("SELECT snapshot FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            raise Problem(404, "missing", "会话不存在，请新建演示。")
        stored = json.loads(row[0])
        state = {**fresh(sid), **stored}
        if state["scope"] == "shared":
            if state.get("tenant") != self.tenant:
                raise Problem(403, "tenant", "当前会话不属于此商户。")
            if state["verified"]:
                state = self.attach(db, state)
        return state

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
                if operation == "verify" and state["scope"] == "shared":
                    state = self.attach(db, state)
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
                if state["scope"] == "shared":
                    db.execute(
                        "INSERT INTO shared_receipts VALUES (?,?,?,?)",
                        (*self.business_key(state), rid),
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
            if operation in ("message", "preview", "plan_start") and not error and state["review"]:
                event["review"] = state["review"]
            db.execute(
                "INSERT INTO trace VALUES (?,?,?,?)", (rid, sid, state["generation"], encode(event))
            )
            state["events"] = (state["events"] + [event])[-60:]
            if not error or error.code == "changed":
                state["revision"] += 1
            if state["scope"] == "shared" and state["verified"]:
                db.execute(
                    """INSERT INTO shared_orders VALUES (?,?,?,?)
                           ON CONFLICT (tenant,customer,order_id) DO UPDATE SET snapshot=excluded.snapshot""",
                    (*self.business_key(state), encode(state)),
                )
                # A session is only a binding. Never let stale per-session copies shadow the order.
                binding = dict(
                    scope="shared",
                    verified=True,
                    session_id=sid,
                    tenant=self.tenant,
                    customer=state["customer"],
                    order={"order_id": state["order"]["order_id"]},
                )
            else:
                binding = state
            db.execute("UPDATE sessions SET snapshot=? WHERE id=?", (encode(binding), sid))
        if error:
            if error.status == 409:
                error.state = state
            raise error
        return state
