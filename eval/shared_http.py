"""Black-box concurrency test. Two Uvicorn processes, two devices, one business order."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from eval.acceptance_http import request, start


def session(base, scope="shared"):
    sid = request(base + "/api/sessions", {"scope": scope})["session_id"]
    path = "/api/sessions/" + sid
    request(
        base + path + "/verify", {"first_name": "Ivan", "last_name": "Hernandez", "zip": "92133"}
    )
    return path


def run():
    with TemporaryDirectory() as directory:
        with start(directory) as a, start(directory) as b:
            assert a != b
            x, y = session(a), session(b)
            assert x != y
            original = request(
                a + x + "/message", {"text": "咖啡机9bar，笔记本最便宜的i7，用礼品卡"}
            )
            assert request(b + y)["preview"] == original["preview"]
            revised = request(b + y + "/message", {"text": "电脑先不换了"})
            assert revised["preview"]["total_cents"] == 4205
            assert (
                request(
                    a + x + "/confirm", {"version": original["version"], "confirmed": True}, 409
                )["code"]
                == "stale"
            )
            payload = {"version": revised["version"], "confirmed": True}
            barrier = Barrier(12)

            def confirm(i):
                barrier.wait(timeout=15)
                return request((a + x if i % 2 else b + y) + "/confirm", payload)["receipt"]

            with ThreadPoolExecutor(12) as pool:
                receipts = list(pool.map(confirm, range(12)))
            assert all(r == receipts[0] for r in receipts)
            assert request(b + y + "/reset", {}, 409)["code"] == "shared"
            assert request(b + session(b, "sandbox"))["writes"] == 0
        with closing(sqlite3.connect(Path(directory) / "demo.db")) as db:
            for table in ("shared_orders", "shared_receipts", "exchanges"):
                assert db.execute("SELECT count(*) FROM " + table).fetchone() == (1,)
            events = [json.loads(row[0]) for row in db.execute("SELECT event FROM trace")]
            assert sum(e["writes"] for e in events) == 1 and sum(e["retry"] for e in events) == 11
        # Reuse the database and allocate a fresh port for the restarted worker.
        with start(directory) as new:
            for path in (x, y, session(new)):
                assert request(new + path)["receipt"] == receipts[0]
            assert request(new + y + "/confirm", payload)["receipt"] == receipts[0]
        print(
            "PASS: two processes, cross-session invalidation, 12 requests / 1 application / 11 replays; receipt after restart on a third device."
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    run()
